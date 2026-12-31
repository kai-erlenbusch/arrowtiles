"""The builder's v0.2 output (SPEC.md §7), checked against the plain-Python writer in `v02_writer.py`."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pytest
from pmtiles.tile import zxy_to_tileid
from v02_writer import Archive, from_v01

from arrowtiles import ArrowTilesReader, build_gaia, build_generic, validate_file
from arrowtiles.__main__ import main
from arrowtiles._pieces import LANE_STEP
from arrowtiles._zstd import zstd_decompress
from arrowtiles.builder import GAIA_AREA, ArrowTilesBuilder

ROWS = 4_000
KINDS = [f"k{i}" for i in range(5)]
MANY = [f"m{i}" for i in range(400)]  # more than 256, so codes are UInt16
# Rows crowd into one corner, so some branches go deep. Every 7th row lies on a tile border, or so
# close below it that rounding moves it across. `v` has every kind of missing value.
QUERY = f"""
    SELECT CAST(i AS UBIGINT) AS id,
           CASE i % 7 WHEN 0 THEN (hash(i) % 9) / 8.0 WHEN 1 THEN (1 + hash(i) % 8) / 8.0 - 1e-7
                ELSE power((hash(i) % 99991) / 99991.0, 3) END AS x,
           CASE i % 14 WHEN 0 THEN (hash(i, 2) % 5) / 4.0 ELSE power((hash(i, 3) % 99991) / 99991.0, 2) END AS y,
           CAST(3 + (hash(i, 4) % 2000) / 100.0 AS FLOAT) AS mag,
           CASE i % 11 WHEN 0 THEN NULL WHEN 1 THEN 'nan'::DOUBLE WHEN 2 THEN 'inf'::DOUBLE WHEN 3 THEN '-inf'::DOUBLE
                ELSE (hash(i, 5) % 1000) / 7.0 - 60 END AS v,
           CAST(hash(i, 6) % 9000 AS INTEGER) - 4500 AS whole,
           CAST(hash(i, 7) % 100000000 AS BIGINT) * 90000000000 AS big,
           CASE WHEN i % 13 = 0 THEN NULL ELSE 'k' || (hash(i, 8) % 5) END AS kind,
           'm' || (hash(i, 9) % 400) AS many,
           i % 3 = 0 AS flag
    FROM range({ROWS}) t(i)
"""
LIGHT = {"column": "mag", "pow10": -0.4}
AREA: dict[str, Any] = {
    "cells": 8,
    "grids": [
        {"sums": [{"name": "v", "column": "v"}, {"name": "whole", "column": "whole"}]},
        {
            "split": {"column": "mag", "step": 2},
            "sums": [
                {"name": "light", "weight": LIGHT},
                {"name": "light*v", "column": "v", "weight": LIGHT},
                {"name": "light*whole", "column": "whole", "weight": LIGHT},
                {"name": "whole by big", "column": "whole", "weight": {"column": "big"}},
            ],
        },
        {"split": {"column": "v", "step": 0.5}},
    ],
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build(tmp_path: Path, name: str, query: str = QUERY, threads: int = 4, **kw: Any) -> tuple[Path, dict]:
    out = tmp_path / f"{name}.arrowtiles"
    opts: dict[str, Any] = dict(
        sort_col="mag",
        max_capacity=100,
        max_zoom=8,
        id_col="id",
        categorical_columns={"kind": KINDS, "many": MANY},
        downcast_float32_cols={"v"},
        format_version="0.2",
        area=AREA,
    )
    with ArrowTilesBuilder(temp_dir=tmp_path / f"{name}_work", threads=threads, show_progress=False) as b:
        return out, b.build(query, out, x_col="x", y_col="y", **{**opts, **kw})


def _same_as_reference(path: Path, want: Archive) -> None:
    """Every lane, piece and row equal. Only sums may differ, by the rounding of a Float32."""
    result = validate_file(path)
    assert result.ok and not result.warnings, (result.errors, result.warnings)
    with ArrowTilesReader(path) as r:
        meta = r.metadata()
        assert r.header()["max_zoom"] == want.max_zoom
        lanes = [(lane["name"], lane["kind"]) for lane in meta["lanes"]]
        assert lanes == [(lane["name"], lane["kind"]) for lane in want.lanes]
        for key in want.metadata:
            if key != "lanes":
                assert meta[key] == want.metadata[key], key
        assert meta.keys() == want.metadata.keys() | {"lanes"}
        by_lane = {lane.index: lane for lane in r._lanes}
        pieces = {p[0] for p in r._index.entries()}
        assert pieces == set(want.pieces)
        for piece_id, expected in want.pieces.items():
            lane = by_lane[piece_id // LANE_STEP]
            got = r._decode_piece(lane, r._index.get(piece_id))
            assert isinstance(expected, pa.RecordBatch)
            assert [(f.name, f.type, f.nullable) for f in got.schema] == [
                (f.name, f.type, f.nullable) for f in expected.schema
            ], lane.name
            for name in got.schema.names:
                a, b = got[name].to_pylist(), expected[name].to_pylist()
                if lane.kind == "area" and name in ("sum", "weight"):
                    assert a == pytest.approx(b, rel=1e-6, abs=1e-4), (lane.name, name)
                else:
                    assert repr(a) == repr(b), (lane.name, name)


@pytest.mark.parametrize("sampling", ["proportional", "even_coverage"])
def test_matches_the_reference_writer(tmp_path: Path, sampling: str) -> None:
    out, info = _build(tmp_path, "new", sampling=sampling, _region_zoom=2)
    old, _ = _build(tmp_path, "old", sampling=sampling, _region_zoom=2, format_version="0.1", area=None)
    want = from_v01(old, cells=8, grids=[{**g, "sums": g.get("sums", [])} for g in AREA["grids"]], groups=["kind", "many"])
    assert info["total_rows"] == ROWS and info["actual_max_zoom"] >= 4
    _same_as_reference(out, want)


def test_always_the_same_file(tmp_path: Path) -> None:
    shas = {}
    for i, kw in enumerate(
        [
            dict(_region_zoom=0),
            dict(_region_zoom=3),
            dict(_region_zoom=0, _memory_budget=300_000),
            dict(_region_zoom=1, _memory_budget=100_000, threads=2),
            dict(threads=16),
            dict(query=f"SELECT * FROM ({QUERY}) ORDER BY hash(id)"),
            dict(query=f"SELECT * FROM ({QUERY}) ORDER BY id DESC", _region_zoom=2),
        ]
    ):
        out, _ = _build(tmp_path, f"b{i}", **kw)
        shas[str(kw)] = _sha(out)
    assert len(set(shas.values())) == 1, shas


def test_resume(tmp_path: Path) -> None:
    whole, _ = _build(tmp_path, "whole")
    _build(tmp_path, "parts", _pass1_only=True)
    out, info = _build(tmp_path, "parts", resume=True)
    assert info["resumed_pass1"] and _sha(out) == _sha(whole)


def test_sums_do_not_depend_on_the_order_of_wildly_different_numbers(tmp_path: Path) -> None:
    """1e16 + 1 - 1e16 is 0 or 1 depending on the order. The stored sums must not depend on it."""
    query = """SELECT CAST(i AS UBIGINT) AS id, (hash(i) % 997) / 997.0 AS x, (hash(i, 1) % 997) / 997.0 AS y,
                      CASE i % 3 WHEN 0 THEN 1e16 WHEN 1 THEN 1.0 ELSE -1e16 END AS v FROM range(3000) t(i)"""
    area = {"cells": 2, "grids": [{"sums": [{"name": "v", "column": "v"}]}]}
    shas = set()
    for i, (order, zoom, threads) in enumerate([("id", 0, 2), ("id DESC", 2, 8), ("hash(id)", 1, 4), ("v", 3, 16)]):
        out, _ = _build(
            tmp_path, f"o{i}", f"SELECT * FROM ({query}) ORDER BY {order}", threads, _region_zoom=zoom, area=area,
            sort_col=None, categorical_columns=None, downcast_float32_cols=None,
        )
        shas.add(_sha(out))
    assert len(shas) == 1


def test_no_missing_values_and_huge_or_tiny_sums(tmp_path: Path) -> None:
    """`n` and `weight` are left out where the grid already says it. Float64 where Float32 has no room."""
    query = """SELECT CAST(i AS UBIGINT) AS id, (hash(i) % 997) / 997.0 AS x, (hash(i, 1) % 997) / 997.0 AS y,
                      CAST(i % 90 AS FLOAT) AS v, (i % 7) * 1e37 AS huge, CAST(110 AS FLOAT) AS faint FROM range(3000) t(i)"""
    light = {"column": "v", "pow10": -0.4}
    area = {
        "cells": 4,
        "grids": [
            {
                "sums": [
                    {"name": "plain", "column": "v"},
                    {"name": "light", "weight": light},
                    {"name": "light*v", "column": "v", "weight": light},
                    {"name": "faint*v", "column": "v", "weight": {"column": "faint", "pow10": -0.4}},
                    {"name": "huge", "column": "huge"},
                ]
            }
        ],
    }
    opts = dict(area=area, sort_col=None, categorical_columns=None, downcast_float32_cols=None)
    out, _ = _build(tmp_path, "full", query, **opts)
    assert validate_file(out).ok
    with ArrowTilesReader(out) as r:
        lanes = {lane.name: lane.schema for lane in r._lanes}
    small, large = pa.float32(), pa.float64()
    got = {name[7:]: [(f.name, f.type) for f in schema] for name, schema in lanes.items() if name.startswith("area.0.")}
    assert got == {
        "plain": [("sum", small)],
        "light": [("sum", small)],
        "light*v": [("sum", small)],
        "faint*v": [("sum", large), ("weight", large)],
        "huge": [("sum", large)],
    }


def test_one_tile_has_nothing_hidden(tmp_path: Path) -> None:
    out, info = _build(tmp_path, "one", f"SELECT * FROM ({QUERY}) LIMIT 80")
    result = validate_file(out)
    assert result.ok and result.tile_count == 1, result.errors
    with ArrowTilesReader(out) as r:
        assert r.read_area(0, 0, 0) is None
        assert r.metadata()["stats"]["kind"]["counts"] and info["actual_max_zoom"] == 0


def test_dropped_repeats_are_not_counted(tmp_path: Path) -> None:
    src = tmp_path / "in.parquet"
    duckdb.sql(
        f"""COPY (SELECT x, y, mag, v, kind FROM ({QUERY}) UNION ALL
                  SELECT x, y, mag, v, kind FROM ({QUERY}) WHERE id < 500) TO '{src.as_posix()}' (FORMAT PARQUET)"""
    )
    out = tmp_path / "out.arrowtiles"
    info = build_generic(
        src, out, "x", "y", max_capacity=100, repeated_rows="drop", show_progress=False, format_version="0.2",
        area={"cells": 4, "grids": [{"sums": [{"name": "mag", "column": "mag"}]}]},
    )
    assert info["repeated_rows"] == 500 and info["total_rows"] == ROWS
    result = validate_file(out)
    assert result.ok, result.errors
    want = duckdb.sql(f"SELECT kind, count(*) FROM ({QUERY}) WHERE kind IS NOT NULL GROUP BY 1 ORDER BY 1").fetchall()
    with ArrowTilesReader(out) as r:
        stat = r.metadata()["stats"]["kind"]
        assert list(zip(stat["categories"], stat["counts"])) == want
        top = r.read_area(0, 0, 0)
        assert top is not None and sum(top["n"].to_pylist()) == ROWS
        whole = duckdb.sql(f"SELECT sum(mag::DOUBLE) FROM ({QUERY})").fetchall()[0][0]
        assert math.fsum(top["mag.sum"].to_pylist()) == pytest.approx(whole, rel=1e-6)


def _undo_packing(data: bytes, width: int, packing: str) -> bytes:
    """SPEC.md §7.2, one value at a time."""
    n, wrap, last, out = len(data) // width, 2 ** (8 * width), 0, b""
    for i in range(n):
        value = sum(data[b * n + i] << (8 * b) for b in range(width))
        if packing == "delta-shuffle":
            step = value // 2 if value % 2 == 0 else wrap - (value + 1) // 2
            last = value = (last + step) % wrap
        out += value.to_bytes(width, "little")
    return out


@pytest.mark.parametrize("sort_dir", ["ASC", "DESC"])
def test_packing_follows_the_spec(tmp_path: Path, sort_dir: str) -> None:
    """Undone by hand, every column has the same bytes as in a v0.1 file, which packs nothing."""
    out, _ = _build(tmp_path, "new", sort_dir=sort_dir)
    old, _ = _build(tmp_path, "old", sort_dir=sort_dir, format_version="0.1", area=None)
    with ArrowTilesReader(out) as new, ArrowTilesReader(old) as plain:
        lanes = {lane["name"]: lane.get("packing") for lane in new.metadata()["lanes"]}
        columns = {name: how for name, how in lanes.items() if "." not in name}
        assert columns == {
            "place": None, "row_id": "shuffle", "mag": "delta-shuffle", "v": "shuffle", "whole": "shuffle",
            "big": "shuffle", "kind": None, "many": "shuffle", "flag": None,
        }  # fmt: skip
        assert {how for name, how in lanes.items() if name.startswith("groups.")} == {"delta-shuffle"}
        assert {how for name, how in lanes.items() if name.startswith("area.") and name.count(".") == 1} == {"delta-shuffle"}
        assert {how for name, how in lanes.items() if name.startswith("area.") and name.count(".") > 1} == {"shuffle"}
        checked = 0
        for tile in [(0, 0, 0), new.list_tiles()[-1]]:
            want = plain.read_tile(*tile, decode_coords=False, decode_categories=False)
            assert want is not None
            for name, how in columns.items():
                if how is None:
                    continue
                lane = next(lane for lane in new._lanes if lane.name == name)
                raw = new._index.get(lane.piece_id(zxy_to_tileid(*tile)))
                assert raw is not None
                stored = pa.ipc.open_stream(lane.schema_bytes + zstd_decompress(raw)).read_all()[name].chunk(0)
                expected = want[name].combine_chunks()
                expected = expected.chunk(0) if isinstance(expected, pa.ChunkedArray) else expected
                width = stored.type.bit_width // 8
                size = len(stored) * width
                got = _undo_packing(stored.buffers()[1].to_pybytes()[:size], width, how)
                at = expected.offset * width
                assert got == expected.buffers()[1].to_pybytes()[at : at + size], (tile, name)
                checked += 1
        assert checked == 12


def test_unknown_packing_is_refused(tmp_path: Path) -> None:
    old, _ = _build(tmp_path, "old", format_version="0.1", area=None)
    archive = from_v01(old, cells=8, grids=[], groups=[])
    archive.lanes[1]["packing"] = "zip"
    path = archive.write(tmp_path / "zip.arrowtiles")
    with pytest.raises(ValueError, match="packing 'zip' is unknown"):
        ArrowTilesReader(path)
    result = validate_file(path)
    assert not result.ok and any("packing 'zip' is unknown" in e for e in result.errors)


def test_too_many_groups_for_one_piece(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The counts per tile of `many` are left out, whatever the order of the tiles. Everything else stays."""
    full, _ = _build(tmp_path, "full")
    with ArrowTilesReader(full) as r:
        want, rows = r.metadata(), r.read_groups("many").num_rows
        assert r.read_groups("kind").num_rows < rows - 1
    capsys.readouterr()
    shas = set()
    for i, kw in enumerate([dict(_region_zoom=0), dict(_region_zoom=3, threads=16)]):
        out, _ = _build(tmp_path, f"b{i}", _max_group_rows=rows - 1, **kw)
        assert "for 'many'" in capsys.readouterr().out and validate_file(out).ok
        shas.add(_sha(out))
    assert len(shas) == 1
    with ArrowTilesReader(out) as r:
        meta = r.metadata()
    assert list(meta["groups"]) == ["kind"] and meta["stats"] == want["stats"] and meta["area"] == want["area"]
    out, _ = _build(tmp_path, "just", _max_group_rows=rows)
    assert _sha(out) == _sha(full) and "Warning" not in capsys.readouterr().out


def test_columns_may_have_the_names_of_lanes(tmp_path: Path) -> None:
    src = tmp_path / "in.parquet"
    duckdb.sql(
        f"""COPY (SELECT x, y, mag AS place, kind AS "groups.a b", v AS "area.0", kind AS "a b" FROM ({QUERY}))
            TO '{src.as_posix()}' (FORMAT PARQUET)"""
    )
    out = tmp_path / "out.arrowtiles"
    build_generic(
        src, out, "x", "y", max_capacity=200, show_progress=False, format_version="0.2",
        area={"grids": [{"sums": [{"name": "place", "column": "place"}]}]},
    )
    result = validate_file(out)
    assert result.ok, result.errors


def test_wide_tables(tmp_path: Path) -> None:
    """300 columns work. Too many are refused at once, before the statistics, which take long here."""
    wide = ", ".join(f"CAST(i % {n + 2} AS FLOAT) AS c{n}" for n in range(300))
    out, _ = _build(
        tmp_path,
        "wide",
        f"""SELECT CAST(i AS UBIGINT) AS id, (hash(i) % 997) / 997.0 AS x, (hash(i, 1) % 997) / 997.0 AS y, {wide}
            FROM range(1500) t(i)""",
        stats={f"c{n}": {"type": "numeric", "min": 0.0, "max": n + 1.0, "null_count": 0} for n in range(300)},
        _prevalidated_counts=(1500, 0), area=None, sort_col=None, categorical_columns=None, downcast_float32_cols=None,
    )
    result = validate_file(out)
    assert result.ok and result.total_rows == 1500, result.errors
    with ArrowTilesReader(out) as r:
        assert len(r.metadata()["lanes"]) == 302
        tile = r.read_tile(0, 0, 0)
        assert tile is not None and tile["c7"].to_pylist() == [i % 9 for i in tile["row_id"].to_pylist()]

    many = "SELECT 1::UBIGINT AS id, 0.5 AS x, 0.5 AS y, " + ", ".join(f"{n} AS c{n}" for n in range(2047))
    with pytest.raises(ValueError, match="2,049 lanes"):
        _build(tmp_path, "many", many, area=None, sort_col=None, categorical_columns=None, downcast_float32_cols=None)
    src = tmp_path / "in.parquet"
    duckdb.sql(f"COPY ({many}) TO '{src.as_posix()}' (FORMAT PARQUET)")
    with pytest.raises(ValueError, match="2,050 lanes"):  # `id` is a column like the others here
        build_generic(src, tmp_path / "many.arrowtiles", "x", "y", format_version="0.2", show_progress=False)


def test_presets_and_command_line(tmp_path: Path) -> None:
    stars = tmp_path / "stars.parquet"
    duckdb.sql(
        f"""COPY (SELECT x * 360 AS ra, y * 180 - 90 AS dec, mag AS phot_g_mean_mag, v / 50 AS bp_rp,
                         CASE WHEN id % 3 = 0 THEN NULL ELSE 4000 + whole / 10 END AS teff_gspphot FROM ({QUERY}))
            TO '{stars.as_posix()}' (FORMAT PARQUET)"""
    )
    out = tmp_path / "stars.arrowtiles"
    args = ["build", "--input", str(stars), "--output", str(out), "--tile-capacity", "300", "--format", "0.2"]
    assert main([*args, "--preset", "gaia"]) == 0 and validate_file(out).ok

    def described() -> Any:
        with ArrowTilesReader(out) as r:
            area = r.metadata().get("area")
        return None if area is None else json.loads(json.dumps(area), object_hook=lambda d: {k: v for k, v in d.items() if k != "lane"})

    assert described() == GAIA_AREA
    build_gaia(stars, out, max_capacity=300, format_version="0.2", area="none", show_progress=False)
    assert described() is None and validate_file(out).ok

    table = ["build", "--input", str(stars), "--output", str(out), "--x-col", "ra", "--y-col", "dec", "--tile-capacity", "300"]
    assert main([*table, "--format", "0.2", "--area", "none"]) == 0 and described() is None and validate_file(out).ok
    every = [{"name": c, "column": c} for c in ("phot_g_mean_mag", "bp_rp", "teff_gspphot")]
    assert main([*table, "--format", "0.2"]) == 0 and validate_file(out).ok
    assert described() == {"cells": 32, "grids": [{"sums": every}]}
    default = _sha(out)
    assert main([*table, "--format", "0.2", "--area", "auto"]) == 0 and _sha(out) == default
    # `lane` is ignored, so what `inspect` prints can be used again
    mine = {"cells": 4, "grids": [{"lane": 7, "sums": [{"name": "b", "column": "bp_rp", "lane": 9}]}]}
    assert main([*table, "--format", "0.2", "--area", json.dumps(mine)]) == 0 and validate_file(out).ok
    assert described() == {"cells": 4, "grids": [{"sums": [{"name": "b", "column": "bp_rp"}]}]}
    # Default format is now 0.2 (for both CLI without `--format` and Python `build_generic` / `build_gaia`),
    # while explicit `--format 0.1` / `format_version="0.1"` writes v0.1 unchanged:
    assert main(table) == 0 and validate_file(out).ok and _sha(out) == default
    with ArrowTilesReader(out) as r:
        assert r.metadata()["version"] == "0.2" and "lanes" in r.metadata()
    build_generic(stars, out, x_col="ra", y_col="dec", max_capacity=300, show_progress=False)
    assert _sha(out) == default
    build_gaia(stars, out, max_capacity=300, show_progress=False)
    assert described() == GAIA_AREA and validate_file(out).ok
    assert main([*table, "--format", "0.1"]) == 0 and validate_file(out).ok
    with ArrowTilesReader(out) as r:
        assert r.metadata()["version"] == "0.1" and "lanes" not in r.metadata()


def test_counts_and_sums_by_default(tmp_path: Path) -> None:
    """Up to 8 number columns, the colour column first. A column that cannot be added up does not stop the build."""
    table, out = tmp_path / "wide.parquet", tmp_path / "wide.arrowtiles"
    more = ", ".join(f"id % {i + 2} AS n{i:02}" for i in range(20))
    duckdb.sql(
        f"""COPY (SELECT x, y, kind, id % 2 = 0 AS yes, DATE '2026-01-01' + (id % 9)::INTEGER AS day, NULL::DOUBLE AS nothing,
                         CASE WHEN id % 5 = 0 THEN 'inf'::DOUBLE ELSE v END AS endless, 1e306 * mag AS huge,
                         (mag * 7)::DECIMAL(9, 2) AS price, {more} FROM ({QUERY}))
            TO '{table.as_posix()}' (FORMAT PARQUET)"""
    )

    def sums(**kw: Any) -> list[str]:
        build_generic(table, out, x_col="x", y_col="y", max_capacity=300, format_version="0.2", show_progress=False, **kw)
        assert validate_file(out).ok
        with ArrowTilesReader(out) as r:
            grid = r.metadata()["area"]["grids"][0]
            assert r.read_area(0, 0, 0) is not None and "split" not in grid
            return [s["column"] for s in grid["sums"]]

    assert sums() == ["nothing", "endless", *(f"n{i:02}" for i in range(6))]
    assert sums(custom_config='{"colorField": "n19"}')[:3] == ["n19", "nothing", "endless"]
    assert sums(custom_config='{"colorField": "kind"}')[0] == "nothing"
    assert sums(columns=["kind", "yes"]) == []  # no number column: the row count alone
    with ArrowTilesReader(out) as r:
        assert sum(r.read_area(0, 0, 0)["n"].to_pylist()) == ROWS


@pytest.mark.parametrize(
    ("area", "message"),
    [
        ({"grids": []}, "non-empty list"),
        ({"cells": 12, "grids": [{}]}, "power of 2"),
        ({"grids": [{"sum": []}]}, "unknown key"),
        ({"grids": [{"sums": [{"name": "a"}]}]}, "needs a 'column'"),
        ({"grids": [{"sums": [{"name": "a", "column": "nope"}]}]}, "not a stored numeric column"),
        ({"grids": [{"sums": [{"name": "a", "column": "kind"}]}]}, "not a stored numeric column"),
        ({"grids": [{"sums": [{"name": "a", "column": "flag"}]}]}, "not a stored numeric column"),
        ({"grids": [{"sums": [{"name": "a", "column": "v"}, {"name": "a", "column": "v"}]}]}, "unique 'name'"),
        ({"grids": [{"split": {"column": "mag", "step": 0}}]}, "above 0"),
        ({"grids": [{"split": {"column": "big", "step": 1}}]}, "does not fit in an Int16"),
        ({"grids": [{"split": {"column": "mag", "step": 0.1 + 0.2}}]}, "at most 15 digits"),
        ({"grids": [{"sums": [{"name": "a", "weight": {"column": "mag", "pow10": 20}}]}]}, "too large"),
        ("auto", "only for build_generic"),
    ],
)
def test_bad_area(tmp_path: Path, area: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _build(tmp_path, "bad", area=area)
    assert not list(tmp_path.glob("*.arrowtiles*"))


def test_wrong_stats_are_noticed_by_the_engine(tmp_path: Path) -> None:
    """The early checks rely on `stats`. The engine checks the stored values again."""
    stats = {"big": {"type": "numeric", "min": 0, "max": 1, "null_count": 0}}
    with pytest.raises(RuntimeError, match="does not fit in an Int16"):
        _build(
            tmp_path, "bad", stats=stats, categorical_columns=None, _prevalidated_counts=(ROWS, 0),
            area={"grids": [{"split": {"column": "big", "step": 1}}]},
        )
    assert not list(tmp_path.glob("*.arrowtiles*"))


def test_options_of_the_two_formats(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="format_version"):
        _build(tmp_path, "bad", format_version="0.3")
    with pytest.raises(ValueError, match="needs format_version '0.2'"):
        _build(tmp_path, "bad", format_version="0.1")
    with pytest.raises(ValueError, match="reserved.*groups"):
        _build(tmp_path, "bad", custom_metadata='{"groups": 1}')
    # v0.1 leaves these names to the user
    out, _ = _build(tmp_path, "old", format_version="0.1", area=None, custom_metadata='{"groups": 1, "lanes": 2}')
    with ArrowTilesReader(out) as r:
        meta = r.metadata()
    assert (meta["groups"], meta["lanes"], "arrow_schema" in meta) == (1, 2, True)
