"""Region-by-region builds: same result as strict priority order, whatever the region size."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path

import duckdb
import pytest

from arrowtiles import ArrowTilesReader, build_gaia, build_generic, validate_file
from arrowtiles.builder import ArrowTilesBuilder

ROWS = 60_000
QUERY = f"""
    SELECT CAST(i AS UBIGINT) AS id,
           (hash(i) % 100003) / 100003.0 AS x,
           power((hash(i + 7) % 99991) / 99991.0, 4) AS y,
           CASE WHEN i % 50 = 0 THEN NULL ELSE CAST(hash(i, 1) % 900 AS INTEGER) END AS score
    FROM range({ROWS}) t(i)
"""


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build(tmp_path: Path, name: str, **kw) -> tuple[Path, dict]:
    out = tmp_path / f"{name}.arrowtiles"
    with ArrowTilesBuilder(temp_dir=tmp_path / name, threads=4, show_progress=False) as b:
        opts = dict(sort_col="score", max_capacity=400, max_zoom=8, id_col="id")
        info = b.build(QUERY, out, x_col="x", y_col="y", **{**opts, **kw})
    return out, info


def _expected_tiles(rows, even: bool, cap: int, leaf_cap: int, grid: int, nominal: int) -> dict:
    """The rule, written plainly: in priority order, each row takes the first free place."""
    used: dict = defaultdict(set)
    tiles: dict = defaultdict(list)
    for rid, x, y, score in sorted(rows, key=lambda r: (r[3] is None, r[3] or 0, r[0])):
        for z in range(21):
            n = 1 << z
            ix, iy = min(int(x * 2**20), 2**20 - 1) >> (20 - z), min(int(y * 2**20), 2**20 - 1) >> (20 - z)
            tile = (z, ix, iy)
            if even and z <= 6 and z < nominal:
                cell = (min(int((x * n - ix) * grid), grid - 1), min(int((y * n - iy) * grid), grid - 1))
                if cell in used[tile]:
                    continue
                used[tile].add(cell)
            elif len(tiles[tile]) >= (cap if z < nominal else leaf_cap):
                continue
            tiles[tile].append(rid)
            break
    return {t: r for t, r in tiles.items() if r}


@pytest.mark.parametrize("sampling", ["proportional", "even_coverage"])
@pytest.mark.parametrize("nominal", [3, 8])
def test_matches_strict_priority_order(tmp_path: Path, sampling: str, nominal: int) -> None:
    out, _ = _build(
        tmp_path, "a", sampling=sampling, max_zoom=nominal, max_tile_rows=5000, _region_zoom=2
    )
    expected = _expected_tiles(
        duckdb.sql(QUERY).fetchall(), sampling == "even_coverage", 400, 5000, 20, nominal
    )
    with ArrowTilesReader(out) as r:
        got = {t: tbl["row_id"].to_pylist() for t, tbl in r.iter_tiles()}
    assert got == expected
    assert validate_file(out, expected_input_rows=ROWS).ok


@pytest.mark.parametrize("sampling", ["proportional", "even_coverage"])
def test_region_size_and_memory_do_not_change_the_file(tmp_path: Path, sampling: str) -> None:
    shas = set()
    for i, (zoom, budget) in enumerate([(0, None), (1, None), (4, None), (0, 1_500_000), (2, 600_000)]):
        out, _ = _build(
            tmp_path, f"r{i}", sampling=sampling, _region_zoom=zoom, _memory_budget=budget,
            allow_oversize_leaves=False,
        )
        shas.add(_sha(out))
    assert len(shas) == 1


def _write_with_repeats(path: Path) -> None:
    # Ids 1000..1099 repeat 0..99 exactly; 1100..1199 share a position with 0..99 but differ
    duckdb.sql(
        f"""
        COPY (
            SELECT (hash(i % 1000) % 9973) / 9973.0 AS x, (hash(i % 1000, 5) % 9973) / 9973.0 AS y,
                   CASE WHEN i % 1000 < 50 THEN NULL ELSE (i % 1000)::FLOAT END AS v
            FROM range(1100) t(i)
            UNION ALL
            SELECT (hash(i) % 9973) / 9973.0, (hash(i, 5) % 9973) / 9973.0, -1.0 - i
            FROM range(100) t(i)
        ) TO '{path.as_posix()}' (FORMAT PARQUET)
        """
    )


@pytest.mark.parametrize("region_target", [2_000_000, 100])
def test_repeated_rows(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, region_target: int
) -> None:
    monkeypatch.setattr("arrowtiles.builder.REGION_TARGET_ROWS", region_target)
    src = tmp_path / "in.parquet"
    _write_with_repeats(src)

    def build(mode: str | None) -> tuple[Path, dict]:
        out = tmp_path / f"{mode}.arrowtiles"
        extra = {} if mode is None else {"repeated_rows": mode}
        return out, build_generic(src, out, "x", "y", max_capacity=50, show_progress=False, **extra)

    out, info = build(None)
    assert (info["total_rows"], info["repeated_rows"]) == (1200, 100)
    assert "100 repeated row(s)" in capsys.readouterr().out

    out, info = build("keep")
    assert (info["total_rows"], info["repeated_rows"]) == (1200, 0)

    with pytest.raises(RuntimeError, match="100 repeated row"):
        build("error")

    out, info = build("drop")
    assert (info["total_rows"], info["repeated_rows"], info["dropped_rows"]) == (1100, 100, 100)
    assert validate_file(out, expected_input_rows=1200).ok
    with ArrowTilesReader(out) as r:
        ids = sorted(i for _, t in r.iter_tiles() for i in t["row_id"].to_pylist())
        nulls = sum(t["v"].null_count for _, t in r.iter_tiles())
        assert r.metadata()["stats"]["v"]["null_count"] == nulls == 50
    assert ids == list(range(1000)) + list(range(1100, 1200))  # The first of each is kept


def _row_ids(path: Path) -> list[int]:
    with ArrowTilesReader(path) as r:
        return sorted(i for _, t in r.iter_tiles() for i in t["row_id"].to_pylist())


# Rows 2n and 2n + 1 share their position and `kind`. They differ in one thing that the tiles do not
# hold, or that the engine cannot compare.
LOOKALIKES = {
    "sort column": ("i AS score", {"columns": ["kind"], "sort_col": "score"}),
    "column left out": ("i AS other", {"columns": ["kind"]}),
    "NULL or not": ("CASE WHEN i % 2 = 0 THEN 1 END AS other", {"columns": ["kind"]}),
    "nested column": ("[i, 0] AS other", {"columns": ["kind"]}),
    "long text": ("'message ' || i AS words", {"max_categories": 10}),
    "rounded number": ("i // 2 + (i % 2) * 1e-9 AS v", {}),
    "stored map": ("map {'k': i} AS v", {}),
}


@pytest.mark.parametrize("region_target", [2_000_000, 100])
@pytest.mark.parametrize("case", LOOKALIKES)
def test_rows_that_differ_outside_the_tiles_are_not_repeats(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, region_target: int
) -> None:
    monkeypatch.setattr("arrowtiles.builder.REGION_TARGET_ROWS", region_target)
    column, options = LOOKALIKES[case]
    src = tmp_path / "in.parquet"
    duckdb.sql(
        f"""
        COPY (
            SELECT (hash(i // 2) % 9973)::DOUBLE AS x, (hash(i // 2, 5) % 9973)::DOUBLE AS y,
                   'a' AS kind, {column}
            FROM range(2000) t(i)
        ) TO '{src.as_posix()}' (FORMAT PARQUET)
        """
    )
    shas = set()
    for mode in ("keep", "warn", "error", "drop"):
        out = tmp_path / f"{mode}.arrowtiles"
        info = build_generic(
            src, out, "x", "y", max_capacity=50, repeated_rows=mode, show_progress=False, **options
        )
        assert (info["total_rows"], info["repeated_rows"]) == (2000, 0)
        shas.add(_sha(out))
    # "drop" sets look-alike rows aside at first. They must still end up where they belong.
    assert len(shas) == 1


@pytest.mark.parametrize("id_col", [None, "id"])
def test_repeats_among_lookalikes(tmp_path: Path, id_col: str | None) -> None:
    # Five rows at each of 100 positions, equal in the tiles. In the source: a, b, b, a, NULL
    src = tmp_path / "in.parquet"
    ids = "" if id_col is None else ", i + 7000 AS id"
    duckdb.sql(
        f"""
        COPY (
            SELECT (i // 5)::DOUBLE AS x, (i // 5)::DOUBLE AS y, 'k' AS kind,
                   ['a', 'b', 'b', 'a', NULL][i % 5 + 1] AS other{ids}
            FROM range(500) t(i)
        ) TO '{src.as_posix()}' (FORMAT PARQUET)
        """
    )
    out = tmp_path / "out.arrowtiles"
    info = build_generic(
        src, out, "x", "y", columns=["kind"], id_col=id_col, max_capacity=50,
        repeated_rows="drop", show_progress=False,
    )
    assert (info["total_rows"], info["repeated_rows"]) == (300, 200)
    first = 0 if id_col is None else 7000
    assert _row_ids(out) == [first + i for i in range(500) if i % 5 in (0, 1, 4)]
    assert validate_file(out, expected_input_rows=500).ok


def test_gaia_repeats_are_compared_in_the_source(tmp_path: Path) -> None:
    # Star n appears three times: twice the same, and once under another source_id
    src = tmp_path / "stars.parquet"
    duckdb.sql(
        f"""
        COPY (
            SELECT (i // 3) * 0.7 AS ra, (i // 3) * 0.1 - 30 AS dec, 12.5::FLOAT AS phot_g_mean_mag,
                   0.8::FLOAT AS bp_rp, 1.25 AS parallax, i // 3 * 10 + (i % 3) // 2 AS source_id
            FROM range(1500) t(i)
        ) TO '{src.as_posix()}' (FORMAT PARQUET)
        """
    )
    out = tmp_path / "out.arrowtiles"
    info = build_gaia(src, out, repeated_rows="drop", show_progress=False)
    assert (info["total_rows"], info["repeated_rows"]) == (1000, 500)
    assert _row_ids(out) == [i for i in range(1500) if i % 3 != 1]


def test_build_leaves_other_files_alone(tmp_path: Path) -> None:
    temp = tmp_path / "work"
    mine = [
        temp / "partitions" / "z_0.parquet",
        temp / "partitions" / "notes.txt",
        temp / "arrowtiles_partitions" / "notes.txt",
    ]
    for f in mine:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("mine")
    with ArrowTilesBuilder(temp_dir=temp, threads=2, show_progress=False) as b:
        b.build(QUERY, tmp_path / "o.arrowtiles", x_col="x", y_col="y", id_col="id")
    assert all(f.read_text() == "mine" for f in mine)
    assert [f.name for f in (temp / "arrowtiles_partitions").iterdir()] == ["notes.txt"]
