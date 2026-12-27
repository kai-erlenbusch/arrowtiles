"""Shared helpers for reading pieces of an archive: directory lookup and v0.2 lanes (SPEC.md §7)."""

from __future__ import annotations

import base64
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.ipc as ipc
from pmtiles.tile import deserialize_directory, find_tile

LANE_STEP = 2**41  # above the largest PMTiles tile id at zoom 20
MAX_LANES = 2048
LANE_KINDS = ("columns", "area", "groups")
PACKINGS = (None, "shuffle", "delta-shuffle")
IPC_EOS = b"\xff\xff\xff\xff\x00\x00\x00\x00"

GetBytes = Callable[[int, int], bytes]


class PieceIndex:
    """Finds pieces by PMTiles id. Reads only the directory, never the tile data."""

    def __init__(self, source: GetBytes, header: dict[str, Any]) -> None:
        self._source = source
        self._header = header
        self._cache: dict[tuple[int, int], list[Any]] = {}

    def _directory(self, offset: int, length: int) -> list[Any]:
        key = (offset, length)
        if key not in self._cache:
            self._cache[key] = deserialize_directory(self._source(offset, length))
        return self._cache[key]

    def _root(self) -> list[Any]:
        return self._directory(self._header["root_offset"], self._header["root_length"])

    def _leaf(self, entry: Any) -> list[Any]:
        return self._directory(self._header["leaf_directory_offset"] + entry.offset, entry.length)

    def get(self, piece_id: int) -> bytes | None:
        """Return the compressed bytes of a piece, or `None` if the archive does not have it."""
        directory = self._root()
        for _depth in range(4):
            entry = find_tile(directory, piece_id)
            if entry is None:
                return None
            if entry.run_length > 0:
                return self._source(self._header["tile_data_offset"] + entry.offset, entry.length)
            directory = self._leaf(entry)
        return None

    def entries(self, start: int = 0, stop: int | None = None) -> Iterator[tuple[int, int, int]]:
        """Yield `(piece_id, offset, length)` in ascending id order for `start <= id < stop`."""
        for first, run, offset, length in self.runs(start, stop):
            end = first + run if stop is None else min(stop, first + run)
            for piece_id in range(max(start, first), end):
                yield piece_id, offset, length

    def runs(self, start: int = 0, stop: int | None = None) -> Iterator[tuple[int, int, int, int]]:
        """Yield `(first_id, run_length, offset, length)`: directory entries as stored, without listing every id.

        One entry of a lane this version does not know can cover thousands of ids.
        """
        yield from self._walk(self._root(), start, stop)

    def _walk(self, directory: list[Any], start: int, stop: int | None) -> Iterator[tuple[int, int, int, int]]:
        for i, entry in enumerate(directory):
            if stop is not None and entry.tile_id >= stop:
                return
            if entry.run_length > 0:
                if entry.tile_id + entry.run_length > start:
                    yield entry.tile_id, entry.run_length, entry.offset, entry.length
            elif i + 1 == len(directory) or directory[i + 1].tile_id > start:
                yield from self._walk(self._leaf(entry), start, stop)


@dataclass(frozen=True)
class Lane:
    """One entry of `metadata.lanes`. A lane of an unknown kind keeps its place, but has an empty schema."""

    index: int
    name: str
    kind: str
    schema_bytes: bytes
    schema: pa.Schema
    packing: str | None = None

    @property
    def is_known(self) -> bool:
        return self.kind in LANE_KINDS

    def piece_id(self, tile_id: int) -> int:
        return self.index * LANE_STEP + tile_id

    def decode(self, data: bytes) -> list[pa.RecordBatch]:
        """The RecordBatches of a decompressed piece, with packed columns restored."""
        if not self.is_known:
            raise ValueError(f"Lane '{self.name}' has the unknown kind {self.kind!r} and cannot be read")
        batches = list(ipc.open_stream(self.schema_bytes + data))
        if self.packing is None:
            return batches
        delta = self.packing == "delta-shuffle"
        return [
            pa.RecordBatch.from_arrays([_unpack(col, delta) for col in batch.columns], schema=batch.schema)
            for batch in batches
        ]


def packed_width(t: pa.DataType) -> int | None:
    """Bytes per value, for the types that `packing` applies to (SPEC.md §7.2)."""
    if not (pa.types.is_integer(t) or pa.types.is_floating(t) or pa.types.is_temporal(t)):
        return None
    return t.bit_width // 8 if t.bit_width in (16, 32, 64) else None


def _unpack(col: pa.Array, delta: bool) -> pa.Array:
    width = packed_width(col.type)
    if width is None or len(col) == 0:
        return col
    n = len(col)
    validity, values = col.buffers()
    packed = memoryview(values)[col.offset * width : (col.offset + n) * width]
    out = bytearray(n * width)
    for b in range(width):
        out[b::width] = packed[b * n : (b + 1) * n]
    restored = pa.py_buffer(out)
    if delta:  # whole numbers that wrap around, so nothing is rounded
        bits = {2: pa.uint16(), 4: pa.uint32(), 8: pa.uint64()}[width]
        one = pa.scalar(1, bits)
        steps = pa.Array.from_buffers(bits, n, [None, restored])
        sign = pc.subtract(pa.scalar(0, bits), pc.bit_wise_and(steps, one))
        steps = pc.bit_wise_xor(pc.shift_right(steps, one), sign)
        restored = pc.cumulative_sum(steps).buffers()[1]
    return pa.Array.from_buffers(col.type, n, [validity, restored], col.null_count)


def parse_lanes(metadata: dict[str, Any]) -> list[Lane]:
    """Read `metadata.lanes`. Raises `ValueError` if it does not follow SPEC.md §7.2.

    Lanes of an unknown kind stay in the list, because the position of a lane is part of its piece numbers.
    Nothing else about them is checked, so that later additions to v0.2 still open here.
    """
    raw_lanes = metadata.get("lanes")
    if not isinstance(raw_lanes, list) or not 1 <= len(raw_lanes) <= MAX_LANES:
        raise ValueError(f"metadata.lanes must be a list of 1 to {MAX_LANES} lanes")
    lanes: list[Lane] = []
    names: set[str] = set()
    for index, raw in enumerate(raw_lanes):
        if not isinstance(raw, dict):
            raise ValueError(f"lanes[{index}] must be a JSON object")
        name, kind, schema_b64 = raw.get("name"), raw.get("kind"), raw.get("schema")
        if not isinstance(name, str) or not name or name in names:
            raise ValueError(f"lanes[{index}].name must be a unique non-empty string, got {name!r}")
        if not isinstance(kind, str) or not kind:
            raise ValueError(f"lanes[{index}].kind must be a non-empty string, got {kind!r}")
        names.add(name)
        if kind not in LANE_KINDS:
            lanes.append(Lane(index, name, kind, b"", pa.schema([])))
            continue
        if raw.get("packing") not in PACKINGS:
            raise ValueError(f"lanes[{index}].packing {raw['packing']!r} is unknown (expected one of {PACKINGS[1:]})")
        if not isinstance(schema_b64, str) or not schema_b64:
            raise ValueError(f"lanes[{index}].schema is missing")
        try:
            schema_bytes = base64.b64decode(schema_b64, validate=True)
            schema = ipc.RecordBatchStreamReader(schema_bytes).schema
        except Exception as exc:
            raise ValueError(f"lanes[{index}].schema cannot be decoded: {exc}") from exc
        if len(schema_bytes) % 8 != 0 or schema_bytes[-8:] == IPC_EOS:
            raise ValueError(f"lanes[{index}].schema must be 8-byte aligned and have no EOS marker")
        lanes.append(Lane(index, name, kind, schema_bytes, schema, raw.get("packing")))
    return lanes


def column_lanes(lanes: list[Lane]) -> dict[str, Lane]:
    """Map each data column to its lane. Raises `ValueError` if two lanes hold the same column."""
    out: dict[str, Lane] = {}
    for lane in lanes:
        if lane.kind != "columns":
            continue
        for name in lane.schema.names:
            if name in out:
                raise ValueError(f"Column '{name}' is in more than one lane")
            out[name] = lane
    return out


def grid_position(z: int, tile: int, u16: int, level: int, cells: int) -> int:
    """Column (or row) of a stored place on the whole map's grid of cells at zoom `level` (SPEC.md §7.5).

    `tile` and `u16` are the row's tile coordinate and `x_u16` (or `y_u16`) at zoom `z`. Divide the
    result by `cells` for the area tile; the remainder is the cell inside it.
    """
    shift = level + cells.bit_length() - 1 - z
    if shift < 0:
        return tile >> -shift
    per_tile = 1 << shift
    return tile * per_tile + min(per_tile - 1, u16 * per_tile // 65535)
