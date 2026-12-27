"""Test helper: write draft v0.2 archives (SPEC.md §7) in plain Python.

Slow and simple on purpose, and independent of the SQL the validator uses, so that each checks the other.
"""

from __future__ import annotations

import base64
import gzip
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

import pyarrow as pa
from pmtiles.tile import (
    Compression,
    Entry,
    TileType,
    serialize_directory,
    serialize_header,
    tileid_to_zxy,
    zxy_to_tileid,
)

from arrowtiles import ArrowTilesReader, splitmix64_py
from arrowtiles._pieces import IPC_EOS, LANE_STEP, grid_position

ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


def zstd_frame(data: bytes) -> bytes:
    """One Zstd frame of raw blocks with a content checksum (no compressor with checksums before Python 3.14)."""
    out = bytearray(ZSTD_MAGIC + b"\xa4" + len(data).to_bytes(4, "little"))
    chunks = [data[i : i + 65536] for i in range(0, len(data), 65536)] or [b""]
    for i, chunk in enumerate(chunks):
        out += ((len(chunk) << 3) | (i == len(chunks) - 1)).to_bytes(3, "little") + chunk
    return bytes(out + (xxh64(data) & 0xFFFFFFFF).to_bytes(4, "little"))


def xxh64(data: bytes) -> int:
    """XXH64 with seed 0, as Zstd uses for its checksum."""
    p1, p2, p3, p4, p5 = (
        0x9E3779B185EBCA87,
        0xC2B2AE3D27D4EB4F,
        0x165667B19E3779F9,
        0x85EBCA77C2B2AE63,
        0x27D4EB2F165667C5,
    )
    mask = 2**64 - 1

    def rotl(v: int, n: int) -> int:
        return ((v << n) | (v >> (64 - n))) & mask

    def step(acc: int, lane: int) -> int:
        return rotl((acc + lane * p2) & mask, 31) * p1 & mask

    n, i = len(data), 0
    if n >= 32:
        acc = [(p1 + p2) & mask, p2, 0, -p1 & mask]
        while i + 32 <= n:
            for k in range(4):
                acc[k] = step(acc[k], int.from_bytes(data[i + 8 * k : i + 8 * k + 8], "little"))
            i += 32
        h = (rotl(acc[0], 1) + rotl(acc[1], 7) + rotl(acc[2], 12) + rotl(acc[3], 18)) & mask
        for a in acc:
            h = ((h ^ step(0, a)) * p1 + p4) & mask
    else:
        h = p5
    h = (h + n) & mask
    while i + 8 <= n:
        h = (rotl(h ^ step(0, int.from_bytes(data[i : i + 8], "little")), 27) * p1 + p4) & mask
        i += 8
    if i + 4 <= n:
        h = (rotl(h ^ (int.from_bytes(data[i : i + 4], "little") * p1 & mask), 23) * p2 + p3) & mask
        i += 4
    while i < n:
        h = rotl(h ^ (data[i] * p5 & mask), 11) * p1 & mask
        i += 1
    h = (h ^ (h >> 33)) * p2 & mask
    h = (h ^ (h >> 29)) * p3 & mask
    return h ^ (h >> 32)


class Archive:
    """Lanes and pieces in memory. Tests change them before `write`."""

    def __init__(self, metadata: dict[str, Any], max_zoom: int) -> None:
        self.metadata = metadata
        self.max_zoom = max_zoom
        self.lanes: list[dict[str, Any]] = []
        self.pieces: dict[int, pa.RecordBatch | bytes] = {}
        self.runs: dict[int, int] = {}  # directory entries that cover more than one id
        self.max_root = 16384 - 127

    def lane(self, name: str, kind: str, schema: pa.Schema) -> int:
        encoded = base64.b64encode(schema.serialize().to_pybytes()).decode()
        self.lanes.append({"name": name, "kind": kind, "schema": encoded})
        return len(self.lanes) - 1

    def put(self, lane: int, tile_id: int, batch: pa.RecordBatch) -> None:
        self.pieces[lane * LANE_STEP + tile_id] = batch

    def index(self, name: str) -> int:
        return next(i for i, lane in enumerate(self.lanes) if lane["name"] == name)

    def write(self, path: Path, *, share: bool = False) -> Path:
        """`share`: store identical pieces once, as the Rust `pmtiles` crate does."""
        meta = {**self.metadata, "lanes": self.lanes}
        entries, body, stored = [], bytearray(), {}
        for piece_id in sorted(self.pieces):
            piece = self.pieces[piece_id]
            raw = piece if isinstance(piece, bytes) else zstd_frame(piece.serialize().to_pybytes() + IPC_EOS)
            at = stored.get(raw) if share else None
            if at is None:
                at = stored[raw] = len(body)
                body += raw
            last = entries[-1] if entries else None
            if share and last and last.offset == at and last.tile_id + last.run_length == piece_id:
                last.run_length += 1
            else:
                entries.append(Entry(piece_id, at, len(raw), self.runs.get(piece_id, 1)))
        root, leaves = serialize_directory(entries), b""
        if len(root) > self.max_root:  # one level of leaf directories
            roots = []
            for i in range(0, len(entries), 100):
                leaf = serialize_directory(entries[i : i + 100])
                roots.append(Entry(entries[i].tile_id, len(leaves), len(leaf), 0))
                leaves += leaf
            root = serialize_directory(roots)
        packed = gzip.compress(json.dumps(meta, sort_keys=True).encode(), mtime=0)
        at_meta = 127 + len(root)
        at_leaves = at_meta + len(packed)
        header = {
            "version": 3,
            "root_offset": 127,
            "root_length": len(root),
            "metadata_offset": at_meta,
            "metadata_length": len(packed),
            "leaf_directory_offset": at_leaves,
            "leaf_directory_length": len(leaves),
            "tile_data_offset": at_leaves + len(leaves),
            "tile_data_length": len(body),
            "addressed_tiles_count": len(self.pieces),
            "tile_entries_count": len(entries),
            "tile_contents_count": len(stored),
            "clustered": True,
            "internal_compression": Compression.GZIP,
            "tile_compression": Compression.ZSTD,
            "tile_type": TileType.UNKNOWN,
            "min_zoom": 0,
            "max_zoom": self.max_zoom,
            "min_lon_e7": 0,
            "min_lat_e7": 0,
            "max_lon_e7": 0,
            "max_lat_e7": 0,
            "center_zoom": 0,
            "center_lon_e7": 0,
            "center_lat_e7": 0,
        }
        path.write_bytes(serialize_header(header) + root + packed + leaves + bytes(body))
        return path


def _present(v: Any) -> bool:
    return v is not None and math.isfinite(v)


def _weight(item: dict[str, Any], row: dict[str, Any]) -> float | None:
    spec = item.get("weight")
    if spec is None:
        return 1.0
    v = row[spec["column"]]
    if not _present(v):
        return None
    return 10.0 ** (spec["pow10"] * v) if "pow10" in spec else float(v)


def add_column_lanes(out: Archive, tables: dict[int, pa.Table]) -> None:
    first = next(iter(tables.values())).schema
    groups = ([["x_u16", "y_u16"]] if "x_u16" in first.names else []) + [
        [name] for name in first.names if name not in ("x_u16", "y_u16", "z")
    ]
    for names in groups:
        lane = out.lane("place" if len(names) == 2 else names[0], "columns", pa.schema([first.field(n) for n in names]))
        for tile_id, table in tables.items():
            out.put(lane, tile_id, table.select(names).combine_chunks().to_batches()[0])


def add_groups(out: Archive, tables: dict[int, pa.Table], columns: list[str]) -> None:
    out.metadata["groups"] = {}
    for name in columns:
        code_type = next(iter(tables.values())).schema.field(name).type
        rows, whole = [], defaultdict(int)
        for tile_id in sorted(tables):
            counts: dict[Any, int] = defaultdict(int)
            for code in tables[tile_id][name].to_pylist():
                counts[code] += 1
                whole[code] += 1
            rows += [(tile_id, c, counts[c]) for c in sorted(counts, key=lambda c: (c is None, c or 0))]
        schema = pa.schema(
            [pa.field("tile", pa.uint64(), False), pa.field("code", code_type), pa.field("n", pa.uint32(), False)]
        )
        lane = out.lane(f"groups.{name}", "groups", schema)
        out.put(lane, 0, pa.record_batch([pa.array(c, f.type) for c, f in zip(zip(*rows), schema)], schema=schema))
        out.metadata["groups"][name] = {"lane": lane}
        stat = out.metadata["stats"][name]
        stat["counts"] = [whole[i] for i in range(len(stat["categories"]))]


def add_area(out: Archive, tables: dict[int, pa.Table], cells: int, grids: list[dict[str, Any]]) -> None:
    """`grids`: the metadata entries of SPEC.md §7.5 without their lane numbers."""
    half = cells.bit_length() - 1
    inner = set()
    for tile_id in tables:
        z, x, y = tileid_to_zxy(tile_id)
        while z:
            z, x, y = z - 1, x >> 1, y >> 1
            inner.add(zxy_to_tileid(z, x, y))
    levels = sorted({tileid_to_zxy(t)[0] for t in inner})
    rows = [(*tileid_to_zxy(t)[0:3], row) for t in tables for row in tables[t].to_pylist()]
    done = []
    for i, grid in enumerate(grids):
        split, sums = grid.get("split"), grid.get("sums", [])
        found: dict[int, dict[tuple, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
        for level in levels:
            for z, x, y, row in rows:
                gx = grid_position(z, x, row["x_u16"], level, cells)
                gy = grid_position(z, y, row["y_u16"], level, cells)
                tile_id = zxy_to_tileid(level, gx >> half, gy >> half)
                if tile_id in inner:
                    v = row[split["column"]] if split else None
                    key = (math.floor(v / split["step"]) if _present(v) else None) if split else None
                    found[tile_id][key, (gy % cells) * cells + gx % cells].append(row)
        fields = [pa.field("cell", pa.uint16(), False), pa.field("n", pa.uint32(), False)]
        schema = pa.schema(([pa.field("range", pa.int16())] if split else []) + fields)
        grid = {**grid, "lane": out.lane(f"area.{i}", "area", schema), "sums": [dict(s) for s in sums]}
        order = {t: sorted(c, key=lambda k: (k[0] is None, k[0] or 0, k[1])) for t, c in found.items()}
        for tile_id, keys in order.items():
            data = ([[k[0] for k in keys]] if split else []) + [[k[1] for k in keys], [len(found[tile_id][k]) for k in keys]]
            out.put(grid["lane"], tile_id, pa.record_batch([pa.array(d, f.type) for d, f in zip(data, schema)], schema=schema))
        for item in grid["sums"]:
            column = item.get("column")
            parts = [(None if column is None else r[column], _weight(item, r)) for *_z, r in rows]
            missing_value = column is not None and any(not _present(v) for v, _w in parts)
            missing = missing_value or any(w is None for _v, w in parts)
            twin = any(o.get("column") is None and o.get("weight") == item.get("weight") for o in sums)
            weighted = column is not None and "weight" in item and (missing_value or not twin)
            names = ["sum"] + (["n"] if missing else []) + (["weight"] if weighted else [])
            schema_s = pa.schema([pa.field(n, pa.uint32() if n == "n" else pa.float32(), False) for n in names])
            item["lane"] = out.lane(f"area.{i}.{item['name']}", "area", schema_s)
            for tile_id, keys in order.items():
                values: dict[str, list[Any]] = {n: [] for n in names}
                for key in keys:
                    used = []
                    for row in found[tile_id][key]:
                        v, w = 1.0 if column is None else row[column], _weight(item, row)
                        if _present(v) and w is not None:
                            used.append((v, w))
                    totals = {"sum": math.fsum(v * w for v, w in used), "n": len(used), "weight": math.fsum(w for _v, w in used)}
                    for n in names:
                        values[n].append(totals[n])
                out.put(item["lane"], tile_id, pa.record_batch([pa.array(values[f.name], f.type) for f in schema_s], schema=schema_s))
        done.append(grid)
    out.metadata["area"] = {"cells": cells, "grids": done}


def from_v01(
    path: Path,
    *,
    cells: int = 8,
    grids: list[dict[str, Any]] | None = None,
    groups: list[str] | None = None,
) -> Archive:
    """Turn a v0.1 archive into a v0.2 one with the same rows."""
    with ArrowTilesReader(path) as reader:
        meta = reader.metadata()
        tables = {zxy_to_tileid(*t): table for t, table in reader.iter_tiles()}
        out = Archive(meta, reader.header()["max_zoom"])
    del meta["arrow_schema"]
    meta |= {"version": "0.2", "tiling": "quadtree-2d", "required_features": ["lanes"]}
    add_column_lanes(out, tables)
    if grids:
        add_area(out, tables, cells, grids)
    if groups:
        add_groups(out, tables, groups)
    return out


def without_map(table: pa.Table, stats: dict[str, Any], *, block_rows: int, seed: int = 42, sort_by: str | None = None) -> Archive:
    """A table without a map: shuffled blocks (SPEC.md §7.4). `table` has a non-nullable `row_id`."""
    ids = table["row_id"].to_pylist()
    order = sorted(range(len(ids)), key=lambda i: splitmix64_py(ids[i], seed))
    blocks = {}
    for b, start in enumerate(range(0, len(ids), block_rows)):
        block = table.take(order[start : start + block_rows])
        blocks[b] = block.sort_by(sort_by) if sort_by else block
    meta = {
        "format": "arrowtiles",
        "version": "0.2",
        "tiling": "rows",
        "required_features": ["lanes"],
        "priority": {"kind": "random", "seed": seed},
        "block_rows": block_rows,
        "total_rows": len(ids),
        "dropped_rows": 0,
        "dropped_columns": [],
        "stats": stats,
    }
    out = Archive(meta, tileid_to_zxy(len(blocks) - 1)[0])
    add_column_lanes(out, blocks)
    return out
