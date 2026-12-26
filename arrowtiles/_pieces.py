"""Shared helpers for reading pieces of an archive: directory lookup and v0.2 lanes (SPEC.md §7)."""

from __future__ import annotations

import base64
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import pyarrow as pa
import pyarrow.ipc as ipc
from pmtiles.tile import deserialize_directory, find_tile

LANE_STEP = 2**41  # above the largest PMTiles tile id at zoom 20
MAX_LANES = 2048
LANE_KINDS = ("columns", "area", "groups")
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
        yield from self._walk(self._root(), start, stop)

    def _walk(self, directory: list[Any], start: int, stop: int | None) -> Iterator[tuple[int, int, int]]:
        for i, entry in enumerate(directory):
            if stop is not None and entry.tile_id >= stop:
                return
            if entry.run_length > 0:
                for piece_id in range(entry.tile_id, entry.tile_id + entry.run_length):
                    if piece_id >= start and (stop is None or piece_id < stop):
                        yield piece_id, entry.offset, entry.length
            elif i + 1 == len(directory) or directory[i + 1].tile_id > start:
                yield from self._walk(self._leaf(entry), start, stop)


@dataclass(frozen=True)
class Lane:
    """One entry of `metadata.lanes`."""

    index: int
    name: str
    kind: str
    schema_bytes: bytes
    schema: pa.Schema

    def piece_id(self, tile_id: int) -> int:
        return self.index * LANE_STEP + tile_id


def parse_lanes(metadata: dict[str, Any]) -> list[Lane]:
    """Read `metadata.lanes`. Raises `ValueError` if it does not follow SPEC.md §7.2."""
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
        if kind not in LANE_KINDS:
            raise ValueError(f"lanes[{index}].kind {kind!r} is unknown (expected one of {LANE_KINDS})")
        if not isinstance(schema_b64, str) or not schema_b64:
            raise ValueError(f"lanes[{index}].schema is missing")
        try:
            schema_bytes = base64.b64decode(schema_b64, validate=True)
            schema = ipc.RecordBatchStreamReader(schema_bytes).schema
        except Exception as exc:
            raise ValueError(f"lanes[{index}].schema cannot be decoded: {exc}") from exc
        if len(schema_bytes) % 8 != 0 or schema_bytes[-8:] == IPC_EOS:
            raise ValueError(f"lanes[{index}].schema must be 8-byte aligned and have no EOS marker")
        names.add(name)
        lanes.append(Lane(index, name, kind, schema_bytes, schema))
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
