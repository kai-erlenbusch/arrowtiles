"""ArrowTiles reference Python reader for v0.1 and v0.2 (with v0.0 legacy compatibility warning)."""

from __future__ import annotations

import base64
import mmap
import os
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.ipc as ipc
from pmtiles.reader import Reader, all_tiles
from pmtiles.tile import tileid_to_zxy, zxy_to_tileid

from arrowtiles._pieces import LANE_STEP, Lane, PieceIndex, column_lanes, parse_lanes
from arrowtiles._zstd import zstd_decompress


MAX_SUPPORTED_V0_MINOR = 2
# Per 0.x minor version: the tilings and features a file may ask for.
SUPPORTED_TILINGS: dict[int, tuple[str, ...]] = {2: ("quadtree-2d", "rows")}
SUPPORTED_REQUIRED_FEATURES: dict[int, frozenset[str]] = {2: frozenset({"lanes"})}


def check_spec_version(metadata: dict[str, Any], path_label: str = "<archive>") -> tuple[bool, str | None]:
    """Validate format, version, tiling, and required_features metadata per SPEC.md §1.

    Returns `(is_legacy, version_str)`. Raises `ValueError` on unknown format, unsupported
    major/0.x-minor version, unsupported tiling, or unrecognized required_features.
    """
    fmt = metadata.get("format")
    ver = metadata.get("version")

    if fmt is None and ver is None:
        warnings.warn(
            f"Archive '{path_label}' lacks 'format'/'version' metadata; opening in v0.0 compatibility mode.",
            UserWarning,
            stacklevel=2,
        )
        return True, None

    if fmt != "arrowtiles":
        raise ValueError(
            f"Unsupported archive format {fmt!r} in '{path_label}' (expected 'arrowtiles')"
        )

    if not isinstance(ver, str):
        raise ValueError(f"Invalid ArrowTiles version {ver!r} in '{path_label}' (expected '<major>.<minor>')")

    parts = ver.split(".")
    if len(parts) != 2 or not parts[0].isascii() or not parts[1].isascii() or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError(f"Invalid ArrowTiles version {ver!r} in '{path_label}' (expected '<major>.<minor>')")

    major = int(parts[0])
    minor = int(parts[1])

    if major != 0:
        raise ValueError(
            f"Unsupported ArrowTiles major version {ver!r} in '{path_label}' (reader supports 0.x up to '0.{MAX_SUPPORTED_V0_MINOR}')"
        )

    if minor > MAX_SUPPORTED_V0_MINOR:
        raise ValueError(
            f"Unsupported ArrowTiles minor version {ver!r} in '{path_label}' (reader supports up to '0.{MAX_SUPPORTED_V0_MINOR}')"
        )

    tiling = metadata.get("tiling")
    tilings = SUPPORTED_TILINGS.get(minor, ("quadtree-2d",))
    if minor >= 2 and "tiling" not in metadata:
        raise ValueError(f"Missing ArrowTiles tiling in '{path_label}' (required since v0.2)")
    if "tiling" in metadata and tiling not in tilings:
        raise ValueError(
            f"Unsupported ArrowTiles tiling {tiling!r} in '{path_label}' (reader supports {', '.join(map(repr, tilings))})"
        )

    req_features = metadata.get("required_features")
    if "required_features" in metadata:
        if not isinstance(req_features, list) or not all(isinstance(f, str) for f in req_features):
            raise ValueError(
                f"Invalid ArrowTiles required_features {req_features!r} in '{path_label}' (expected list of strings)"
            )
        supported = SUPPORTED_REQUIRED_FEATURES.get(minor, frozenset())
        unknown = [f for f in req_features if f not in supported]
        if unknown:
            raise ValueError(
                f"Unsupported ArrowTiles required_features {unknown!r} in '{path_label}' (v{ver} supports {sorted(supported) or 'none'})"
            )
    if minor >= 2 and (not isinstance(req_features, list) or "lanes" not in req_features):
        raise ValueError(f"ArrowTiles {ver!r} archive '{path_label}' must list 'lanes' in required_features")

    return False, ver


class ArrowTilesReader:
    """Reference reader for `.arrowtiles` PMTiles v3 + Zstd Arrow IPC archives."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)
        if not self.path.is_file():
            raise FileNotFoundError(f"Archive not found: {self.path}")

        self._fh = open(self.path, "rb")  # noqa: SIM115
        self._mmap: mmap.mmap | None = None
        try:
            mm = mmap.mmap(self._fh.fileno(), 0, access=mmap.ACCESS_READ)
            self._mmap = mm
            self._source = lambda offset, length: mm[offset : offset + length]
            self._reader = Reader(self._source)
            self._header = dict(self._reader.header())
            raw_meta = self._reader.metadata()
            if not isinstance(raw_meta, dict):
                raise ValueError(f"Expected JSON object metadata in '{self.path}'")
            self._metadata: dict[str, Any] = raw_meta
            self.is_legacy, self.version = check_spec_version(self._metadata, str(self.path))

            self._index = PieceIndex(self._source, self._header)
            self._lanes: list[Lane] = []
            self._column_lanes: dict[str, Lane] = {}
            if "lanes" in (self._metadata.get("required_features") or []):
                self._lanes = parse_lanes(self._metadata)
                self._column_lanes = column_lanes(self._lanes)
                if not self._column_lanes:
                    raise ValueError(f"Archive '{self.path}' has no column lane")
                self._schema = pa.schema(
                    [field for lane in self._lanes if lane.kind == "columns" for field in lane.schema]
                )
            else:
                b64_schema = self._metadata.get("arrow_schema")
                if not b64_schema or not isinstance(b64_schema, str):
                    raise ValueError(f"Missing 'arrow_schema' in metadata of '{self.path}'")
                self._schema_bytes = base64.b64decode(b64_schema)
                self._schema = ipc.RecordBatchStreamReader(self._schema_bytes).schema
        except Exception:
            if self._mmap is not None and not self._mmap.closed:
                self._mmap.close()
            self._fh.close()
            raise

    def close(self) -> None:
        mm = getattr(self, "_mmap", None)
        if mm is not None and not mm.closed:
            mm.close()
        if getattr(self, "_fh", None) is not None and not self._fh.closed:
            self._fh.close()

    def __enter__(self) -> ArrowTilesReader:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def header(self) -> dict[str, Any]:
        return dict(self._header)

    def metadata(self) -> dict[str, Any]:
        return dict(self._metadata)

    def schema(self) -> pa.Schema:
        return self._schema

    @property
    def has_map(self) -> bool:
        """`False` for a v0.2 table without a map, which is read by block instead of by tile."""
        return self._metadata.get("tiling") != "rows"

    def _require_map(self, has_map: bool) -> None:
        if self.has_map != has_map:
            raise ValueError(
                f"'{self.path}' has no map: use block_count() and read_block()"
                if has_map
                else f"'{self.path}' has a map: use list_tiles() and read_tile()"
            )

    def _tile_ids(self) -> Iterator[int]:
        """Ids of all tiles (or blocks) with rows, read from the directory alone."""
        first = next((lane.index for lane in self._lanes if lane.kind == "columns"), 0)
        start = first * LANE_STEP
        stop = start + LANE_STEP if self._lanes else None
        return (piece_id - start for piece_id, _offset, _length in self._index.entries(start, stop))

    def list_tiles(self) -> list[tuple[int, int, int]]:
        """All `(z, x, y)` with rows. Reads only the directory, not the tiles."""
        self._require_map(True)
        return [tuple(tileid_to_zxy(tile_id)) for tile_id in self._tile_ids()]  # type: ignore[misc]

    def _decode_piece(self, lane: Lane, raw: bytes) -> pa.Table:
        return pa.Table.from_batches(lane.decode(zstd_decompress(raw)), schema=lane.schema)

    def _read_lanes(self, tile_id: int, columns: list[str] | None) -> pa.Table | None:
        """Join the pieces of one tile. Only the lanes that hold `columns` are read."""
        names = self._schema.names if columns is None else columns
        parts: dict[int, pa.Table] = {}
        for name in names:
            lane = self._column_lanes[name]
            if lane.index not in parts:
                raw = self._index.get(lane.piece_id(tile_id))
                if raw is None:
                    if parts:
                        raise ValueError(f"Tile id {tile_id} has no piece in lane '{lane.name}' of '{self.path}'")
                    return None
                parts[lane.index] = self._decode_piece(lane, raw)
        if len({part.num_rows for part in parts.values()}) > 1:
            raise ValueError(f"The pieces of tile id {tile_id} in '{self.path}' have different numbers of rows")
        return pa.table(
            [parts[self._column_lanes[name].index][name] for name in names],
            schema=pa.schema([self._schema.field(name) for name in names]),
        )

    def _check_columns(self, columns: list[str] | None) -> list[str] | None:
        if columns is None:
            return None
        if not columns:
            raise ValueError("columns must name at least one column")
        unknown = [c for c in columns if c not in self._schema.names]
        if unknown:
            raise ValueError(f"Unknown column(s) {unknown!r} in '{self.path}'")
        return list(dict.fromkeys(columns))

    def _decode_table_payload(
        self,
        raw_tile: bytes,
        z: int,
        x: int,
        y: int,
        *,
        decode_coords: bool = True,
        decode_categories: bool = False,
    ) -> pa.Table:
        decompressed = zstd_decompress(raw_tile)
        table = ipc.open_stream(self._schema_bytes + decompressed).read_all()
        return self._finish_table(
            table, z, x, y, decode_coords=decode_coords, decode_categories=decode_categories
        )

    def _finish_table(
        self,
        table: pa.Table,
        z: int,
        x: int,
        y: int,
        *,
        decode_coords: bool,
        decode_categories: bool,
    ) -> pa.Table:
        if decode_categories:
            stats = self._metadata.get("stats")
            if isinstance(stats, dict):
                for col_name, col_meta in stats.items():
                    if (
                        isinstance(col_meta, dict)
                        and col_meta.get("type") == "categorical"
                        and isinstance(col_meta.get("categories"), list)
                        and col_name in table.schema.names
                    ):
                        col_idx = table.schema.get_field_index(col_name)
                        col_chunked = table.column(col_idx)
                        if pa.types.is_unsigned_integer(col_chunked.type) or pa.types.is_integer(
                            col_chunked.type
                        ):
                            labels = pa.array(
                                [str(v) for v in col_meta["categories"]],
                                type=pa.string(),
                            )
                            decoded_col = pc.take(labels, col_chunked)
                            table = table.set_column(col_idx, col_name, decoded_col)

        if decode_coords and "x_u16" in table.schema.names and "y_u16" in table.schema.names:
            bounds = self._metadata.get("bounds")
            if isinstance(bounds, dict):
                min_x = float(bounds.get("min_x", 0.0))
                max_x = float(bounds.get("max_x", 1.0))
                min_y = float(bounds.get("min_y", 0.0))
                max_y = float(bounds.get("max_y", 1.0))
            else:
                min_x, max_x, min_y, max_y = 0.0, 1.0, 0.0, 1.0

            span_x = max_x - min_x
            span_y = max_y - min_y
            inv_n = 1.0 / float(1 << int(z))

            x_frac = pc.divide(pc.cast(table["x_u16"], pa.float64()), 65535.0)
            y_frac = pc.divide(pc.cast(table["y_u16"], pa.float64()), 65535.0)
            x_norm = pc.multiply(pc.add(x_frac, float(x)), inv_n)
            y_norm = pc.multiply(pc.add(y_frac, float(y)), inv_n)

            x_dec = pc.add(min_x, pc.multiply(x_norm, span_x))
            if self.is_legacy and not isinstance(bounds, dict):
                # Legacy v0.0 archives without bounds return normalized coordinates
                y_dec = y_norm
            else:
                # ArrowTiles v0.1 top-down Y: y_hat = max_y - y_norm * span_y
                y_dec = pc.subtract(max_y, pc.multiply(y_norm, span_y))

            table = table.append_column("x_decoded", x_dec)
            table = table.append_column("y_decoded", y_dec)

        return table

    def read_tile(
        self,
        z: int,
        x: int,
        y: int,
        *,
        columns: list[str] | None = None,
        decode_coords: bool = True,
        decode_categories: bool = False,
    ) -> pa.Table | None:
        """Read and decode a single `(z, x, y)` tile, or return `None` if empty.

        With `columns`, a v0.2 archive reads only those columns. Decoded coordinates are added when
        `x_u16` and `y_u16` are among the columns read.
        """
        self._require_map(True)
        wanted = self._check_columns(columns)
        tile_id = zxy_to_tileid(int(z), int(x), int(y))
        if self._lanes:
            table = self._read_lanes(tile_id, wanted)
            if table is None:
                return None
        else:
            raw_tile = self._index.get(tile_id)
            if raw_tile is None:
                return None
            table = ipc.open_stream(self._schema_bytes + zstd_decompress(raw_tile)).read_all()
            if wanted is not None:
                table = table.select(wanted)
        return self._finish_table(
            table,
            int(z),
            int(x),
            int(y),
            decode_coords=decode_coords,
            decode_categories=decode_categories,
        )

    def iter_tiles(
        self,
        *,
        decode_coords: bool = False,
        decode_categories: bool = False,
    ) -> Iterator[tuple[tuple[int, int, int], pa.Table]]:
        """Stream all non-empty tiles in PMTiles Hilbert order."""
        self._require_map(True)
        if self._lanes:
            for zxy in self.list_tiles():
                table = self.read_tile(*zxy, decode_coords=decode_coords, decode_categories=decode_categories)
                if table is not None:
                    yield zxy, table
            return
        for (z, x, y), raw_tile in all_tiles(self._source):
            yield (
                (int(z), int(x), int(y)),
                self._decode_table_payload(
                    raw_tile,
                    int(z),
                    int(x),
                    int(y),
                    decode_coords=decode_coords,
                    decode_categories=decode_categories,
                ),
            )

    def block_count(self) -> int:
        """Number of blocks of a table without a map (SPEC.md §7.4)."""
        self._require_map(False)
        return sum(1 for _ in self._tile_ids())

    def read_block(
        self, block: int, *, columns: list[str] | None = None, decode_categories: bool = False
    ) -> pa.Table | None:
        """Read one block of a table without a map, or return `None` past the last block."""
        self._require_map(False)
        if not 0 <= int(block) < LANE_STEP:
            return None
        table = self._read_lanes(int(block), self._check_columns(columns))
        if table is None:
            return None
        return self._finish_table(table, 0, 0, 0, decode_coords=False, decode_categories=decode_categories)

    def _summary_lane(self, ref: Any, kind: str, label: str) -> Lane:
        if (
            not isinstance(ref, int)
            or isinstance(ref, bool)
            or not 0 <= ref < len(self._lanes)
            or self._lanes[ref].kind != kind
        ):
            raise ValueError(f"{label} in '{self.path}' does not reference a valid '{kind}' lane ({ref!r})")
        return self._lanes[ref]

    def read_area(self, z: int, x: int, y: int, *, grid: int = 0) -> pa.Table | None:
        """Counts and sums of all rows in a tile's area (SPEC.md §7.5).

        Columns are `range` (split grids only), `cell` and `n`, then `<sum name>.sum`, `.n` and
        `.weight` where stored. Returns `None` for a tile that has no deeper tiles.
        """
        area = self._metadata.get("area") if self._lanes else None
        if not isinstance(area, dict):
            raise ValueError(f"'{self.path}' has no stored sums")
        grids = area.get("grids")
        if (
            not isinstance(grids, list)
            or not isinstance(grid, int)
            or isinstance(grid, bool)
            or not 0 <= grid < len(grids)
            or not isinstance(grids[grid], dict)
        ):
            raise ValueError(f"Invalid area grid index {grid!r} in '{self.path}'")
        spec = grids[grid]
        tile_id = zxy_to_tileid(int(z), int(x), int(y))
        lane = self._summary_lane(spec.get("lane"), "area", f"area.grids[{grid}]")
        raw = self._index.get(lane.piece_id(tile_id))
        if raw is None:
            return None
        table = self._decode_piece(lane, raw)
        sums = spec.get("sums", [])
        if not isinstance(sums, list):
            raise ValueError(f"area.grids[{grid}].sums in '{self.path}' is not a list")
        for item in sums:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"]:
                raise ValueError(f"Invalid sum entry in area.grids[{grid}] of '{self.path}'")
            lane = self._summary_lane(item.get("lane"), "area", f"area.grids[{grid}] sum {item['name']!r}")
            raw = self._index.get(lane.piece_id(tile_id))
            part = None if raw is None else self._decode_piece(lane, raw)
            if part is None or part.num_rows != table.num_rows:
                raise ValueError(f"Lane '{lane.name}' of '{self.path}' does not match its grid at {z}/{x}/{y}")
            for name in part.schema.names:
                table = table.append_column(f"{item['name']}.{name}", part[name])
        return table

    def read_groups(self, column: str) -> pa.Table:
        """Rows of each group in each tile: `tile`, `code`, `n` (SPEC.md §7.6)."""
        groups = self._metadata.get("groups") if self._lanes else None
        if not isinstance(groups, dict) or column not in groups or not isinstance(groups[column], dict):
            raise ValueError(f"'{self.path}' has no group counts for {column!r}")
        lane = self._summary_lane(groups[column].get("lane"), "groups", f"groups[{column!r}]")
        raw = self._index.get(lane.piece_id(0))
        if raw is None:
            raise ValueError(f"Lane '{lane.name}' of '{self.path}' is empty")
        return self._decode_piece(lane, raw)
