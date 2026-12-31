"""ArrowTiles v0.2 (SPEC.md §7): reader and validator, on archives written by `v02_writer`."""

from __future__ import annotations

import copy
import math
import random
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pmtiles.tile import tileid_to_zxy, zxy_to_tileid

from arrowtiles import ArrowTilesReader, build_generic, splitmix64_py, validate_file
from arrowtiles._pieces import IPC_EOS, LANE_STEP, grid_position
from v02_writer import Archive, from_v01, without_map, zstd_frame

CELLS = 8
FLUX = {"column": "mag", "pow10": -0.4}
GRIDS = [
    {"sums": [{"name": "temp", "column": "temp"}]},
    {
        "split": {"column": "mag", "step": 2},
        "sums": [
            {"name": "flux", "weight": FLUX},
            {"name": "flux*colour", "column": "colour", "weight": FLUX},
        ],
    },
]


@pytest.fixture(scope="module")
def v01_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Points in one dense clump and a thin background, so that branches end at different zoom levels."""
    folder = tmp_path_factory.mktemp("v02")
    rng = random.Random(7)
    rows = []
    for i in range(3000):
        dense = i % 3 != 0
        x = rng.gauss(0.3, 0.02) if dense else rng.random()
        y = rng.gauss(0.6, 0.02) if dense else rng.random()
        rows.append(
            {
                "x": min(max(x, 0.0), 1.0),
                "y": min(max(y, 0.0), 1.0),
                "mag": None if i % 211 == 0 else rng.uniform(-1.5, 21.0),
                "temp": None if i % 5 == 0 else rng.uniform(3000, 9000),
                "colour": None if i % 7 == 0 else rng.uniform(-0.5, 4.0),
                "model": None if i % 13 == 0 else rng.choice(["a", "b", "b", "c"]),
            }
        )
    rows += [{**rows[1], "x": x, "y": y, "temp": 1.0 + x + 2 * y} for x in (0.0, 0.5, 1.0) for y in (0.0, 0.5, 1.0)]
    pq.write_table(pa.Table.from_pylist(rows), folder / "pts.parquet")
    out = folder / "pts.arrowtiles"
    build_generic(
        input_parquet=folder / "pts.parquet",
        output_path=out,
        x_col="x",
        y_col="y",
        max_capacity=60,
        max_tile_rows=90,
        max_zoom=4,
        format_version="0.1",
        show_progress=False,
    )
    assert validate_file(out).ok
    return out


@pytest.fixture(scope="module")
def full(v01_path: Path) -> Archive:
    return from_v01(v01_path, cells=CELLS, grids=GRIDS, groups=["model"])


@pytest.fixture(scope="module")
def v02_path(full: Archive, v01_path: Path) -> Path:
    return full.write(v01_path.with_name("pts_v02.arrowtiles"))


def test_same_rows_as_v01(v01_path: Path, v02_path: Path) -> None:
    result = validate_file(v02_path)
    assert result.ok, result.errors
    assert result.spec_version == "0.2" and result.warnings == []
    with ArrowTilesReader(v01_path) as old, ArrowTilesReader(v02_path) as new:
        assert new.has_map and new.list_tiles() == old.list_tiles()
        assert result.tile_count == len(new.list_tiles()) and result.total_rows == old.metadata()["total_rows"]
        assert set(new.schema().names) == set(old.schema().names) - {"z"}
        for zxy, table in old.iter_tiles(decode_coords=True, decode_categories=True):
            again = new.read_tile(*zxy, decode_categories=True)
            assert again.select(sorted(again.schema.names)).equals(table.select(sorted(again.schema.names)))
        assert new.read_tile(9, 0, 0) is None
        with pytest.raises(ValueError, match="has a map"):
            new.read_block(0)
        with pytest.raises(ValueError, match="Unknown column"):
            new.read_tile(0, 0, 0, columns=["nope"])


def _record_reads(reader: ArrowTilesReader) -> list[tuple[int, int]]:
    reads: list[tuple[int, int]] = []
    inner = reader._index._source
    data = reader.header()["tile_data_offset"]

    def source(offset: int, length: int) -> bytes:
        if offset >= data:
            reads.append((offset, length))
        return inner(offset, length)

    reader._index._source = source
    return reads


def test_reads_only_what_is_asked_for(v01_path: Path, v02_path: Path) -> None:
    with ArrowTilesReader(v02_path) as reader:
        reads = _record_reads(reader)
        tiles = reader.list_tiles()
        assert len(tiles) > 20 and reads == []
        table = reader.read_tile(0, 0, 0, columns=["x_u16", "y_u16", "mag"])
        assert len(reads) == 2  # place and mag
        assert table.schema.names == ["x_u16", "y_u16", "mag", "x_decoded", "y_decoded"]
    with ArrowTilesReader(v01_path) as reader:
        reads = _record_reads(reader)
        assert reader.list_tiles() == tiles and reads == []
        assert reader.read_tile(0, 0, 0, columns=["mag"]).schema.names == ["mag"]


def test_a_place_never_leaves_its_own_tile() -> None:
    rng = random.Random(1)
    for _ in range(3000):
        z, level, half = rng.randint(0, 20), rng.randint(0, 20), rng.randint(1, 8)
        tile = rng.randrange(2**z)
        u16 = rng.choice([0, 1, 32767, 32768, 65534, 65535, rng.randrange(65536)])
        got = grid_position(z, tile, u16, level, 2**half)
        shift = level + half - z
        assert (got >> shift if shift >= 0 else got) == (tile if shift >= 0 else tile >> -shift)
        if shift >= 0 and u16 < 65535:
            assert got == (tile * 65535 + u16) * 2**shift // 65535
        # Float64, as a JavaScript viewer computes it
        if shift >= 0:
            assert got == tile * 2**shift + min(2**shift - 1, math.floor(float(u16) * 2.0**shift / 65535.0))


def test_hidden_rows_in_part_loaded_views(v02_path: Path) -> None:
    """The viewer's rule of SPEC.md §7.5, against the rows themselves."""
    half = CELLS.bit_length() - 1
    with ArrowTilesReader(v02_path) as reader:
        rows = {t: reader.read_tile(*t).to_pylist() for t in reader.list_tiles()}
        area = {t: reader.read_area(*t, grid=1).to_pylist() for t in rows if reader.read_area(*t, grid=1)}
    leaves = {t for t in rows if t not in area}
    assert len({t[0] for t in leaves}) > 1, "branches must end at different zoom levels"

    def quarters(t: tuple[int, int, int]) -> list[tuple[int, int, int]]:
        return [(t[0] + 1, 2 * t[1] + i, 2 * t[2] + j) for i in (0, 1) for j in (0, 1)]

    def children(t: tuple[int, int, int]) -> list[tuple[int, int, int]]:
        return [c for c in quarters(t) if c in rows]

    rng, ended_early, checked = random.Random(3), 0, 0
    for _trial in range(25):
        loaded, todo, chance = set(), [(0, 0, 0)], rng.uniform(0.2, 0.9)
        while todo:
            t = todo.pop()
            loaded.add(t)
            todo += [c for c in children(t) if rng.random() < chance]
        deepest = rng.randint(0, 6)

        regions = []  # (tile whose grid is used, area it is used for)

        def cover(t: tuple[int, int, int], best: tuple[int, int, int]) -> None:
            if t not in area or t[0] > deepest:
                regions.append((best, t))  # keep the coarser cells
            elif t[0] == deepest:
                regions.append((t, t))
            else:  # all four child areas: one without a tile can still hold hidden rows of `t`
                for c in quarters(t):
                    cover(c, t)

        for t in loaded:
            for c in children(t):
                if c not in loaded:
                    cover(c, t)

        def inside(row_tile: tuple[int, int, int], row: dict, level: int, region: tuple[int, int, int]) -> bool:
            gx = grid_position(row_tile[0], row_tile[1], row["x_u16"], level, CELLS)
            gy = grid_position(row_tile[0], row_tile[2], row["y_u16"], level, CELLS)
            shift = level + half - region[0]
            return (gx >> shift, gy >> shift) == region[1:]

        total_n, total_flux = 0, 0.0
        for (z, x, y), region in regions:
            shift = z + half - region[0]
            assert shift >= 0
            for cell in area[z, x, y]:
                gx, gy = x * CELLS + cell["cell"] % CELLS, y * CELLS + cell["cell"] // CELLS
                if (gx >> shift, gy >> shift) == region[1:]:
                    total_n += cell["n"]
                    total_flux += cell["flux.sum"]
            gone = [r for t in loaded for r in rows[t] if inside(t, r, z, region)]
            total_n -= len(gone)
            total_flux -= sum(10 ** (-0.4 * r["mag"]) for r in gone if r["mag"] is not None)
            ended_early += region not in area and region in rows
        hidden = [r for t in rows if t not in loaded for r in rows[t]]
        assert total_n == len(hidden)
        flux = sum(10 ** (-0.4 * r["mag"]) for r in hidden if r["mag"] is not None)
        assert total_flux == pytest.approx(flux, rel=1e-4, abs=1e-4)
        checked += bool(hidden)
    assert checked > 10 and ended_early > 10


def test_group_counts(v02_path: Path) -> None:
    with ArrowTilesReader(v02_path) as reader:
        groups = reader.read_groups("model").to_pylist()
        some = random.Random(5).sample(reader.list_tiles(), 9)
        ids = {zxy_to_tileid(*t) for t in some}
        found: dict[int | None, int] = {}
        for row in groups:
            if row["tile"] in ids:
                found[row["code"]] = found.get(row["code"], 0) + row["n"]
        codes = [c for t in some for c in reader.read_tile(*t, columns=["model"])["model"].to_pylist()]
        assert found == {c: codes.count(c) for c in set(codes)} and None in found
        stat = reader.metadata()["stats"]["model"]
        assert sum(stat["counts"]) + stat["null_count"] == reader.metadata()["total_rows"]


def _plain_table(n: int = 1000) -> tuple[pa.Table, dict]:
    schema = pa.schema([pa.field("row_id", pa.uint64(), False), pa.field("topic", pa.uint8()), pa.field("size", pa.float32())])
    topic = [None if i % 50 == 0 else int(i > 600) for i in range(n)]
    table = pa.table([list(range(n)), topic, [float(i) for i in range(n)]], schema=schema)
    stats = {
        "topic": {"type": "categorical", "categories": ["p", "q"], "null_count": topic.count(None)},
        "size": {"type": "numeric", "min": 0.0, "max": float(n - 1), "null_count": 0},
    }
    return table, stats


def test_table_without_a_map(tmp_path: Path) -> None:
    table, stats = _plain_table()
    path = without_map(table, stats, block_rows=300, sort_by="topic").write(tmp_path / "plain.arrowtiles")
    result = validate_file(path, expected_input_rows=1000)
    assert result.ok, result.errors
    with ArrowTilesReader(path) as reader:
        assert not reader.has_map and reader.block_count() == 4
        assert [reader.read_block(b).num_rows for b in range(4)] == [300, 300, 300, 100]
        assert reader.read_block(4) is None
        first = set(reader.read_block(0, columns=["row_id"])["row_id"].to_pylist())
        assert first == set(sorted(range(1000), key=lambda i: splitmix64_py(i, 42))[:300])
        assert set(reader.read_block(0, decode_categories=True)["topic"].to_pylist()) == {"p", "q", None}
        for call in (reader.list_tiles, lambda: reader.read_tile(0, 0, 0), lambda: next(reader.iter_tiles())):
            with pytest.raises(ValueError, match="has no map"):
                call()


def _swap_blocks(a: Archive) -> None:
    for lane in range(len(a.lanes)):
        a.pieces[lane * LANE_STEP], a.pieces[lane * LANE_STEP + 1] = a.pieces[lane * LANE_STEP + 1], a.pieces[lane * LANE_STEP]


def test_broken_tables_without_a_map(tmp_path: Path) -> None:
    table, stats = _plain_table()
    for change, message in (
        (_swap_blocks, "rank before rows of the block in front"),
        (lambda a: a.metadata.update(block_rows=250), "has 300 rows, expected 250"),
        (lambda a: a.metadata.pop("block_rows"), "'block_rows'"),
        (lambda a: a.metadata.update(bounds={}), "metadata.bounds must not be present"),
        (lambda a: a.metadata.update(area={"cells": 8, "grids": []}), "only allowed on a map"),
        (lambda a: a.metadata.update(priority={"kind": "column", "column": "size", "order": "asc"}), "needs priority"),
    ):
        archive = without_map(table, copy.deepcopy(stats), block_rows=300)
        change(archive)
        result = validate_file(archive.write(tmp_path / "bad.arrowtiles"))
        assert any(message in e for e in result.errors), (message, result.errors)


def _edit(a: Archive, lane: str, column: str, change, tile_id: int = 0) -> None:
    """Replace one column of one piece."""
    key = a.index(lane) * LANE_STEP + tile_id
    batch = a.pieces[key]
    i = batch.schema.get_field_index(column)
    values = change(batch.column(i).to_pylist())
    a.pieces[key] = batch.set_column(i, batch.schema.field(i), pa.array(values, batch.schema.field(i).type))


def _plus_one(v: list) -> list:
    return [v[0] + 1, *v[1:]]


def _no_checksum(a: Archive) -> None:
    raw = bytearray(zstd_frame(a.pieces[0].serialize().to_pybytes() + IPC_EOS)[:-4])
    raw[4] &= ~0x04
    a.pieces[0] = bytes(raw)


def _extra_area_piece(a: Archive) -> None:
    lane = a.index("area.0") * LANE_STEP
    leaf = max(k for k in a.pieces if k < LANE_STEP)
    a.pieces[lane + leaf] = a.pieces[lane]


def _source_places(a: Archive) -> None:
    """Count one row in the cell next to its own, as a writer does that uses unrounded places."""

    def move(cells: list[int]) -> list[int]:
        free = next(c for c in range(CELLS * CELLS) if c not in cells)
        return sorted([free, *cells[1:]])

    key = next(k for k, b in a.pieces.items() if k >= a.index("area.0") * LANE_STEP and len(b) < CELLS * CELLS - 1)
    _edit(a, "area.0", "cell", move, key % LANE_STEP)


def _unknown_pieces(a: Archive, runs: dict[int, int]) -> None:
    """Add a lane of an unknown kind. `runs`: first id in the lane -> number of ids its entry covers."""
    a.lanes.append({"name": "later", "kind": "by_row"})
    for first, run in runs.items():
        key = (len(a.lanes) - 1) * LANE_STEP + first
        a.pieces[key], a.runs[key] = zstd_frame(b"piece %d" % first), run


BROKEN = {
    "arrow_schema": (lambda a: a.metadata.update(arrow_schema="AAAA"), "arrow_schema must not be present"),
    "no lanes feature": (lambda a: a.metadata.update(required_features=[]), "must contain 'lanes'"),
    "unknown feature": (lambda a: a.metadata.update(required_features=["lanes", "octree"]), "octree"),
    "no tiling": (lambda a: a.metadata.pop("tiling"), "'tiling'"),
    "unknown tiling": (lambda a: a.metadata.update(tiling="octree-3d"), "octree-3d"),
    "lane name twice": (lambda a: a.lanes[1].update(name="place"), "unique"),
    "required column in an unknown lane": (lambda a: a.lanes[1].update(kind="extra"), "'row_id' is in no lane"),
    "no lane kind": (lambda a: a.lanes[1].pop("kind"), "kind must be a non-empty string"),
    "area in an unknown lane": (lambda a: a.lanes[a.index("area.0")].update(kind="extra"), "is not a lane of kind 'area'"),
    "unknown lane without a name": (lambda a: a.lanes.append({"kind": "extra"}), "unique non-empty string"),
    "unknown lane with a name twice": (lambda a: a.lanes.append({"name": "mag", "kind": "extra"}), "unique non-empty string"),
    "unknown lane runs into itself": (lambda a: _unknown_pieces(a, {0: 10, 5: 1}), "not in ascending order"),
    "unknown lane leaves its numbers": (lambda a: _unknown_pieces(a, {LANE_STEP - 2: 3}), "leaves lane"),
    "column twice": (lambda a: a.lane("again", "columns", pa.schema([("mag", pa.float32())])) and None, "more than one lane"),
    "missing piece": (lambda a: a.pieces.pop(a.index("mag") * LANE_STEP), "same tiles"),
    "piece above all lanes": (lambda a: a.pieces.update({900 * LANE_STEP: a.pieces[0]}), "is in lane 900"),
    "short piece": (
        lambda a: a.pieces.update({a.index("mag") * LANE_STEP: a.pieces[a.index("mag") * LANE_STEP].slice(1)}),
        "different numbers of rows",
    ),
    "no checksum": (_no_checksum, "no Zstd content checksum"),
    "no end marker": (
        lambda a: a.pieces.update({0: zstd_frame(a.pieces[0].serialize().to_pybytes())}),
        "EOS marker",
    ),
    "wrong max zoom": (lambda a: setattr(a, "max_zoom", 20), "header max_zoom"),
    "row id twice": (lambda a: _edit(a, "row_id", "row_id", lambda v: [v[1], *v[1:]]), "uniqueness"),
    "wrong total": (lambda a: a.metadata.update(total_rows=5), "total_rows"),
    "wrong nulls": (lambda a: a.metadata["stats"]["temp"].update(null_count=0), "nulls"),
    "wrong stats counts": (
        lambda a: a.metadata["stats"]["model"]["counts"].reverse(),
        "counts do not match",
    ),
    "wrong group count": (lambda a: _edit(a, "groups.model", "n", _plus_one), "groups['model'] does not match"),
    "cells not a power of 2": (lambda a: a.metadata["area"].update(cells=12), "power of 2"),
    "sum of a category": (
        lambda a: a.metadata["area"]["grids"][0]["sums"][0].update(column="model"),
        "not a stored numeric column",
    ),
    "lane used for nothing": (lambda a: a.metadata.pop("groups"), "is not used by"),
    "wrong count": (lambda a: _edit(a, "area.0", "n", _plus_one), "wrong count, place or order"),
    "wrong cell": (_source_places, "wrong count, place or order"),
    "wrong range": (lambda a: a.metadata["area"]["grids"][1]["split"].update(step=1), "wrong count, place or order"),
    "step too small": (lambda a: a.metadata["area"]["grids"][1]["split"].update(step=0.0005), "does not fit in an Int16"),
    "wrong sum": (lambda a: _edit(a, "area.0.temp", "sum", _plus_one), "'temp' is wrong"),
    "wrong count of values": (lambda a: _edit(a, "area.0.temp", "n", _plus_one), "'temp' is wrong"),
    "wrong weight": (
        lambda a: _edit(a, "area.1.flux*colour", "weight", lambda v: [w * 1.001 for w in v]),
        "'flux*colour' is wrong",
    ),
    "area on a tile that hides nothing": (_extra_area_piece, "exactly the"),
    "null required_features": (lambda a: a.metadata.update(required_features=None), "expected list of strings"),
    "non-list categories": (lambda a: a.metadata["stats"]["model"].update(categories=123), "categories"),
    "bool total_rows": (lambda a: a.metadata.update(total_rows=True), "total_rows must be an integer"),
}


@pytest.mark.parametrize("name", BROKEN)
def test_broken_file_is_reported(name: str, full: Archive, tmp_path: Path) -> None:
    change, message = BROKEN[name]
    archive = Archive(copy.deepcopy(full.metadata), full.max_zoom)
    archive.lanes, archive.pieces = copy.deepcopy(full.lanes), dict(full.pieces)
    change(archive)
    result = validate_file(archive.write(tmp_path / "bad.arrowtiles"))
    assert not result.ok and any(message in e for e in result.errors), result.errors


def test_missing_values_need_their_own_count_and_weight(full: Archive, tmp_path: Path) -> None:
    """Without them, averages would divide by rows that have no value."""
    for lane_name, column in (("area.0.temp", "n"), ("area.1.flux*colour", "weight")):
        archive = Archive(copy.deepcopy(full.metadata), full.max_zoom)
        archive.lanes, archive.pieces = copy.deepcopy(full.lanes), dict(full.pieces)
        lane = archive.index(lane_name)
        for key in [k for k in archive.pieces if k // LANE_STEP == lane]:
            archive.pieces[key] = archive.pieces[key].drop_columns([column])
            schema = archive.pieces[key].schema
        helper = Archive({}, 0)
        helper.lane(lane_name, "area", schema)
        archive.lanes[lane] = helper.lanes[0]
        result = validate_file(archive.write(tmp_path / "bad.arrowtiles"))
        assert any(f"missing {column}" in e for e in result.errors), result.errors


def test_version_gates(full: Archive, v01_path: Path, tmp_path: Path) -> None:
    def refuse(message: str, **changes) -> None:
        archive = Archive({**full.metadata, **changes}, full.max_zoom)
        archive.lanes, archive.pieces = full.lanes, full.pieces
        path = archive.write(tmp_path / "gate.arrowtiles")
        assert not validate_file(path).ok
        with pytest.raises(ValueError, match=message):
            ArrowTilesReader(path)

    refuse("minor version", version="0.3")
    refuse("'lanes'", version="0.1")
    refuse("must list 'lanes'", required_features=[])
    refuse("expected list of strings", required_features=None)
    refuse("tiling", tiling=None)
    refuse("octree", required_features=["lanes", "octree"])


def test_corrupt_schemas_and_summary_lane_guards(full: Archive, tmp_path: Path) -> None:
    """Untrusted schemas/values return ok=False without crashing, and reader rejects invalid summary lane refs."""
    # 1. Nullable row_id must fail cleanly without DuckDB ConversionException
    bad_rid = Archive(copy.deepcopy(full.metadata), full.max_zoom)
    bad_rid.lanes, bad_rid.pieces = copy.deepcopy(full.lanes), dict(full.pieces)
    helper = Archive({}, 0)
    helper.lane("row_id", "columns", pa.schema([pa.field("row_id", pa.uint64(), nullable=True)]))
    bad_rid.lanes[bad_rid.index("row_id")] = helper.lanes[0]
    res_rid = validate_file(bad_rid.write(tmp_path / "nullable_rid.arrowtiles"))
    assert not res_rid.ok and any("non-nullable" in e for e in res_rid.errors)

    # 2. String-typed categorical column + duplicate 'sum' field + huge split payload value
    bad_cat = Archive(copy.deepcopy(full.metadata), full.max_zoom)
    bad_cat.lanes, bad_cat.pieces = copy.deepcopy(full.lanes), dict(full.pieces)
    cat_idx = bad_cat.index("model")
    helper = Archive({}, 0)
    helper.lane("model", "columns", pa.schema([("model", pa.string())]))
    bad_cat.lanes[cat_idx] = helper.lanes[0]
    for k in [k for k in bad_cat.pieces if k // LANE_STEP == cat_idx]:
        bad_cat.pieces[k] = pa.record_batch({"model": pa.repeat(pa.scalar("a", pa.string()), bad_cat.pieces[k].num_rows)})
    res_cat = validate_file(bad_cat.write(tmp_path / "str_cat.arrowtiles"))
    assert not res_cat.ok and any("must have type uint8" in e for e in res_cat.errors)

    bad_dup = Archive(copy.deepcopy(full.metadata), full.max_zoom)
    bad_dup.lanes, bad_dup.pieces = copy.deepcopy(full.lanes), dict(full.pieces)
    helper = Archive({}, 0)
    helper.lane("area.0.temp", "area", pa.schema([("sum", pa.float32()), ("sum", pa.float32())]))
    bad_dup.lanes[bad_dup.index("area.0.temp")] = helper.lanes[0]
    res_dup = validate_file(bad_dup.write(tmp_path / "dup_sum.arrowtiles"))
    assert not res_dup.ok and any("must have columns" in e for e in res_dup.errors)

    bad_oob = Archive(copy.deepcopy(full.metadata), full.max_zoom)
    bad_oob.lanes, bad_oob.pieces = copy.deepcopy(full.lanes), dict(full.pieces)
    _edit(bad_oob, "mag", "mag", lambda vals: [1e38, *vals[1:]])
    bad_oob.metadata["area"]["grids"][1]["split"]["step"] = 1e20  # stats ok, now shrink step below 1e38/32768
    bad_oob.metadata["stats"]["mag"].update(min=0.0, max=20.0)
    bad_oob.metadata["area"]["grids"][1]["split"]["step"] = 2.0
    res_oob = validate_file(bad_oob.write(tmp_path / "oob_split.arrowtiles"))
    assert not res_oob.ok and any("Int16 range" in e for e in res_oob.errors)

    # 3. ArrowTilesReader.read_area / read_groups reject negative indices and wrong lane kinds
    bad_ref = Archive(copy.deepcopy(full.metadata), full.max_zoom)
    bad_ref.lanes, bad_ref.pieces = copy.deepcopy(full.lanes), dict(full.pieces)
    bad_ref.metadata["area"]["grids"][0]["lane"] = -1
    bad_ref.metadata["groups"]["model"]["lane"] = 0  # points to 'place' ('columns'), not 'groups'
    ref_path = bad_ref.write(tmp_path / "bad_ref.arrowtiles")
    with ArrowTilesReader(ref_path) as r:
        with pytest.raises(ValueError, match="Invalid area grid index"):
            r.read_area(0, 0, 0, grid=-1)
        with pytest.raises(ValueError, match="valid 'area' lane"):
            r.read_area(0, 0, 0, grid=0)
        with pytest.raises(ValueError, match="valid 'groups' lane"):
            r.read_groups("model")


def _with_unknown_lanes(full: Archive, at: int) -> Archive:
    """Put two lanes of a later format before lane `at`. The lanes after them move up by two."""

    def moved(lane: int) -> int:
        return lane + 2 if lane >= at else lane

    def renumber(obj):
        if isinstance(obj, dict):
            return {k: moved(v) if k == "lane" else renumber(v) for k, v in obj.items()}
        return [renumber(v) for v in obj] if isinstance(obj, list) else obj

    archive = Archive(copy.deepcopy(full.metadata), full.max_zoom)
    archive.metadata.update({key: renumber(archive.metadata[key]) for key in ("area", "groups")})
    archive.lanes = copy.deepcopy(full.lanes)
    archive.lanes[at:at] = [
        {"name": "links", "kind": "by_row", "schema": 7, "packing": {"new": "one"}},
        {"name": "bare", "kind": "extra"},
    ]
    archive.pieces = {moved(k // LANE_STEP) * LANE_STEP + k % LANE_STEP: v for k, v in full.pieces.items()}
    # Numbered by row, not by tile: one entry covers two billion rows, and one piece has three Zstd frames.
    links = at * LANE_STEP
    archive.pieces |= {links: zstd_frame(b"a") * 3, links + 2 * 10**9: zstd_frame(b"b")}
    archive.runs = {links: 2 * 10**9, links + 2 * 10**9: LANE_STEP - 2 * 10**9}
    archive.pieces[(at + 1) * LANE_STEP + 77] = b"not even Zstd"
    return archive


@pytest.mark.parametrize("place", ["first", "middle", "last"])
def test_unknown_lanes_are_skipped(place: str, full: Archive, v02_path: Path, tmp_path: Path) -> None:
    """Later additions such as links must not stop this version from drawing the rows (SPEC.md §7.2, §7.7)."""
    at = {"first": 0, "middle": full.index("area.0"), "last": len(full.lanes)}[place]
    path = _with_unknown_lanes(full, at).write(tmp_path / "later.arrowtiles")
    result, plain = validate_file(path), validate_file(v02_path)
    assert result.ok, result.errors
    assert len(result.warnings) == 2 and all("does not know" in w for w in result.warnings)
    assert "'links'" in result.warnings[0] and "'by_row'" in result.warnings[0]
    for field in ("tile_count", "total_rows", "actual_max_zoom", "max_compressed_tile_bytes", "max_compressed_tile_coord"):
        assert getattr(result, field) == getattr(plain, field)
    with ArrowTilesReader(path) as new, ArrowTilesReader(v02_path) as old:
        assert new.schema().equals(old.schema()) and new.list_tiles() == old.list_tiles()
        for t in old.list_tiles():
            assert new.read_tile(*t).equals(old.read_tile(*t))
            for grid in range(2):
                assert new.read_area(*t, grid=grid) == old.read_area(*t, grid=grid)
        assert new.read_groups("model").equals(old.read_groups("model"))
        with pytest.raises(ValueError, match="unknown kind 'by_row'"):
            new._lanes[at].decode(b"")


def test_step_too_small_is_found_without_reading_rows(full: Archive, tmp_path: Path) -> None:
    """Very large archives skip the row checks, so the stats must show it. 21 / 0.0005 is above 32,767."""
    for step, fits in ((0.001, True), (0.0005, False), (1e-320, False)):
        archive = Archive(copy.deepcopy(full.metadata), full.max_zoom)
        archive.lanes, archive.pieces = full.lanes, full.pieces
        archive.metadata["area"]["grids"][1]["split"]["step"] = step
        result = validate_file(archive.write(tmp_path / "step.arrowtiles"), max_exact_rowid_check=100)
        assert any("not recomputed" in w for w in result.warnings)
        assert result.ok is fits
        assert fits or all("does not fit in an Int16" in e for e in result.errors)


def test_identical_pieces_stored_once(full: Archive, tmp_path: Path) -> None:
    """The Rust `pmtiles` crate stores equal pieces once: entries point back in the file or cover several ids."""
    archive = Archive(copy.deepcopy(full.metadata), full.max_zoom)
    archive.lanes, archive.pieces = copy.deepcopy(full.lanes), dict(full.pieces)
    mag = archive.index("mag")
    tiles = [k % LANE_STEP for k in full.pieces if k // LANE_STEP == mag]
    same = pa.schema([("same", pa.float32())])
    copied = pa.schema([("copied", pa.float32())])
    same_lane, copied_lane = archive.lane("same", "columns", same), archive.lane("copied", "columns", copied)
    for t in tiles:
        values = full.pieces[mag * LANE_STEP + t].column(0)
        archive.put(same_lane, t, pa.record_batch([pa.array([1.0] * len(values), pa.float32())], schema=same))
        archive.put(copied_lane, t, pa.record_batch([values], schema=copied))
    plain = archive.write(tmp_path / "plain.arrowtiles")
    shared = archive.write(tmp_path / "shared.arrowtiles", share=True)
    assert shared.stat().st_size < plain.stat().st_size
    assert validate_file(plain).ok and validate_file(shared).ok
    with ArrowTilesReader(plain) as a, ArrowTilesReader(shared) as b:
        header = b.header()
        assert header["tile_contents_count"] < header["tile_entries_count"] < header["addressed_tiles_count"]
        assert a.list_tiles() == b.list_tiles()
        for t in a.list_tiles():
            assert a.read_tile(*t).equals(b.read_tile(*t))
            for grid in range(2):
                assert a.read_area(*t, grid=grid) == b.read_area(*t, grid=grid)
        assert a.read_groups("model").equals(b.read_groups("model"))


def test_partial_and_large_scans(v02_path: Path) -> None:
    some = validate_file(v02_path, max_tiles_to_scan=3)
    assert some.ok and any("partial scan" in w for w in some.warnings)
    large = validate_file(v02_path, max_exact_rowid_check=100)
    assert large.ok and any("not recomputed" in w for w in large.warnings)


def test_many_pieces_use_leaf_directories(full: Archive, v02_path: Path, tmp_path: Path) -> None:
    """A large directory is split into leaves. Lookups and listing must follow them."""
    archive = Archive(copy.deepcopy(full.metadata), full.max_zoom)
    archive.lanes, archive.pieces = copy.deepcopy(full.lanes), dict(full.pieces)
    mag = archive.index("mag")
    tiles = [k % LANE_STEP for k in full.pieces if k // LANE_STEP == mag]
    for i in range(20):
        schema = pa.schema([(f"copy_{i}", pa.float32())])
        lane = archive.lane(f"copy_{i}", "columns", schema)
        for t in tiles:
            archive.put(lane, t, pa.record_batch([full.pieces[mag * LANE_STEP + t].column(0)], schema=schema))
    archive.max_root = 500
    path = archive.write(tmp_path / "wide.arrowtiles")
    assert validate_file(path).ok
    with ArrowTilesReader(path) as reader, ArrowTilesReader(v02_path) as small:
        assert reader.header()["leaf_directory_length"] > 0
        assert reader.list_tiles() == small.list_tiles()
        for t in reader.list_tiles():
            got = reader.read_tile(*t, columns=["mag", "copy_19"], decode_coords=False)
            assert got["mag"].equals(got["copy_19"])
    assert tileid_to_zxy(max(tiles))[0] == full.max_zoom
