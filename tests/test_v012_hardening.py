"""Regression tests for ArrowTiles v0.1.2: tile checksums, column order and earlier checks."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

import arrowtiles
from arrowtiles import ArrowTilesReader, build_gaia, build_generic, validate_file


@pytest.fixture
def table(tmp_path: Path) -> Path:
    src = tmp_path / "in.parquet"
    duckdb.sql(
        f"""
        COPY (
            SELECT 'kind ' || (i % 7) AS kind, (hash(i) % 9973)::DOUBLE AS x, i * 0.5 AS v,
                   (hash(i, 5) % 9973)::DOUBLE AS y
            FROM range(5000) t(i)
        ) TO '{src.as_posix()}' (FORMAT PARQUET)
        """
    )
    return src


def test_place_columns_come_first(tmp_path: Path, table: Path) -> None:
    out = tmp_path / "out.arrowtiles"
    for options in ({}, {"id_col": "id"}):
        src = table
        if options:  # An id column that is not the first one
            src = tmp_path / "with_id.parquet"
            query = f"SELECT *, row_number() OVER () AS id FROM '{table.as_posix()}'"
            duckdb.sql(f"COPY ({query}) TO '{src.as_posix()}' (FORMAT PARQUET)")
        build_generic(src, out, "x", "y", max_capacity=200, show_progress=False, **options)
        with ArrowTilesReader(out) as r:
            assert r.metadata()["version"] == "0.2"
            assert r.schema().names == ["x_u16", "y_u16", "row_id", "kind", "v"]

        build_generic(src, out, "x", "y", max_capacity=200, format_version="0.1", show_progress=False, **options)
        with ArrowTilesReader(out) as r:
            assert r.schema().names == ["row_id", "x_u16", "y_u16", "z", "kind", "v"]
            for (z, _, _), tile in r.iter_tiles():
                assert set(tile["z"].to_pylist()) == {z}

    stars = tmp_path / "stars.parquet"
    duckdb.sql(
        f"COPY (SELECT i * 0.1 AS ra, i * 0.01 AS dec, 9.5::FLOAT AS magnitude FROM range(50) t(i)) "
        f"TO '{stars.as_posix()}' (FORMAT PARQUET)"
    )
    build_gaia(stars, out, show_progress=False)
    with ArrowTilesReader(out) as r:
        assert r.schema().names[:4] == ["x_u16", "y_u16", "row_id", "phot_g_mean_mag"]
    build_gaia(stars, out, format_version="0.1", show_progress=False)
    with ArrowTilesReader(out) as r:
        assert r.schema().names[:5] == ["row_id", "x_u16", "y_u16", "z", "phot_g_mean_mag"]


def test_damaged_tiles_are_noticed(tmp_path: Path, table: Path) -> None:
    for fmt in ("0.2", "0.1"):
        out = tmp_path / f"out_{fmt}.arrowtiles"
        build_generic(table, out, "x", "y", max_capacity=200, format_version=fmt, show_progress=False)
        good = out.read_bytes()
        with ArrowTilesReader(out) as r:
            start, size = r.header()["tile_data_offset"], r.header()["tile_data_length"]
            tiles = r.list_tiles()
            meta = r.metadata()
        bad = tmp_path / f"bad_{fmt}.arrowtiles"
        for step in range(40):
            at = start + (size - 1) * step // 39
            # Invert all 8 bits so the corruption never lands solely on an unused Zstd sequence-mode bit.
            bad.write_bytes(good[:at] + bytes([good[at] ^ 0xFF]) + good[at + 1 :])
            with ArrowTilesReader(bad) as r, pytest.raises(Exception):
                for tile in tiles:
                    r.read_tile(*tile)
                for grid_idx in range(len((meta.get("area") or {}).get("grids", []))):
                    for tile in tiles:
                        r.read_area(*tile, grid=grid_idx)
                for group_col in meta.get("groups") or {}:
                    r.read_groups(group_col)
            assert not validate_file(bad).ok, f"validator missed the damaged byte at {at} ({fmt})"


def test_grid_that_cannot_fit_is_refused_early(tmp_path: Path, table: Path) -> None:
    out = tmp_path / "out.arrowtiles"
    options = dict(max_capacity=1000, max_tile_rows=1000, show_progress=False)
    with pytest.raises(ValueError, match="max_tile_rows to at least 1,024"):
        build_generic(table, out, "x", "y", grid_size=32, sampling="even_coverage", **options)
    assert not out.exists()
    build_generic(table, out, "x", "y", grid_size=31, sampling="even_coverage", **options)
    build_generic(table, out, "x", "y", grid_size=32, sampling="proportional", **options)


def test_resume_ignores_files_of_another_version(
    tmp_path: Path, table: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out.arrowtiles"
    options = dict(temp_dir=tmp_path / "work", show_progress=False)
    build_generic(table, out, "x", "y", _pass1_only=True, **options)
    monkeypatch.setattr(arrowtiles, "__version__", "0.0.0")
    assert not build_generic(table, out, "x", "y", resume=True, **options)["resumed_pass1"]
    build_generic(table, out, "x", "y", _pass1_only=True, **options)
    assert build_generic(table, out, "x", "y", resume=True, **options)["resumed_pass1"]
