"""Checks for v0.2 archives: lanes, blocks, stored sums and group counts (SPEC.md §7)."""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.compute as pc
from pmtiles.tile import tileid_to_zxy, zxy_to_tileid

from arrowtiles._pieces import IPC_EOS, LANE_STEP, GetBytes, Lane, PieceIndex, column_lanes, parse_lanes
from arrowtiles._zstd import zstd_decompress

MAP_ONLY_KEYS = (
    "bounds",
    "sampling",
    "grid_size",
    "nominal_max_zoom",
    "tile_capacity",
    "max_tile_rows",
)
REQUIRED_V02_KEYS = (
    "format",
    "version",
    "tiling",
    "required_features",
    "lanes",
    "priority",
    "total_rows",
    "dropped_rows",
    "stats",
)
SUM_TOLERANCE = 1e-6  # of the sum of absolute values; a Float32 rounds at 6e-8
NO_RANGE = -(2**31)  # stands for a null range in SQL comparisons


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _is_number_type(t: pa.DataType) -> bool:
    return pa.types.is_integer(t) or pa.types.is_floating(t)


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


@dataclass
class V02Scan:
    """What `validate_file` puts into its `ValidationResult`."""

    tile_count: int = 0
    total_rows: int = 0
    actual_max_zoom: int = 0
    observed_max_tile_rows: int = 0
    max_piece_bytes: int = 0
    max_piece_coord: tuple[int, int, int] | None = None


class V02Validator:
    def __init__(
        self,
        source: GetBytes,
        header: dict[str, Any],
        metadata: dict[str, Any],
        errors: list[str],
        warnings: list[str],
        *,
        max_exact_rows: int,
        max_tiles: int | None,
    ) -> None:
        self.source = source
        self.header = header
        self.meta = metadata
        self.errors = errors
        self.warnings = warnings
        self.max_exact_rows = max_exact_rows
        self.max_tiles = max_tiles
        self.is_map = metadata.get("tiling") != "rows"
        self.scan = V02Scan()
        self.lanes: list[Lane] = []
        self.columns: dict[str, Lane] = {}
        self.pieces: dict[int, dict[int, tuple[int, int]]] = {}
        self.sums_ok = True

    # ---- entry point ------------------------------------------------------------------------

    def run(self) -> V02Scan:
        if "arrow_schema" in self.meta:
            self.errors.append("metadata.arrow_schema must not be present in v0.2 (each lane has its own schema)")
        try:
            self.lanes = parse_lanes(self.meta)
            self.columns = column_lanes(self.lanes)
        except ValueError as exc:
            self.errors.append(str(exc))
            return self.scan
        self.warnings.extend(
            f"Lane '{lane.name}' has the kind {lane.kind!r}, which this version does not know. It was not checked"
            for lane in self.lanes
            if not lane.is_known
        )
        complete = self._check_columns()
        if not self._read_directory() or not complete:
            return self.scan
        uses = self._check_area_metadata() + self._check_groups_metadata()
        self._check_summary_lanes_used(uses)
        rows = self._read_rows()
        if rows is None:
            return self.scan
        self._check_totals(rows)
        total_rows = self.meta.get("total_rows")
        if not _is_int(total_rows):
            return self.scan
        if total_rows > self.max_exact_rows:
            self.warnings.append(
                f"More than {self.max_exact_rows:,} rows: row ids across tiles, block order, stored sums "
                "and group counts were not recomputed"
            )
            return self.scan
        with duckdb.connect() as con:
            con.register("rows_view", rows)
            con.execute("CREATE TEMP TABLE r AS SELECT * FROM rows_view").fetchall()
            con.unregister("rows_view")
            self._check_row_ids(con)
            if not self.is_map:
                self._check_blocks(con)
            if self.sums_ok:
                self._check_groups(con)
                self._check_area(con)
        return self.scan

    # ---- metadata and directory ---------------------------------------------------------------

    def _check_columns(self) -> bool:
        """Return `False` if a required column is missing. The rows cannot be checked without it."""
        required = {"row_id": pa.uint64()}
        if self.is_map:
            required |= {"x_u16": pa.uint16(), "y_u16": pa.uint16()}
        required_ok = True
        for name, want in required.items():
            lane = self.columns.get(name)
            if lane is None:
                self.errors.append(f"Required column '{name}' is in no lane")
                required_ok = False
                continue
            field = lane.schema.field(name)
            if field.type != want or field.nullable:
                self.errors.append(f"Column '{name}' must be non-nullable {want}")
                required_ok = False
        if self.is_map:
            x_lane, y_lane = self.columns.get("x_u16"), self.columns.get("y_u16")
            if x_lane is not None and y_lane is not None and x_lane.index != y_lane.index:
                self.errors.append("Columns 'x_u16' and 'y_u16' must be in the same lane")
        for name, lane in self.columns.items():
            if pa.types.is_dictionary(lane.schema.field(name).type):
                self.errors.append(f"Column '{name}' uses DictionaryType, which is forbidden")
            forbidden = name in ("z", "final_tile_id") or name.startswith("__at_")
            if forbidden or (not self.is_map and name in ("x_u16", "y_u16")):
                self.errors.append(f"Column '{name}' must not be stored in this archive")
        dropped = self.meta.get("dropped_columns", [])
        if not isinstance(dropped, list) or not all(isinstance(c, str) for c in dropped):
            self.errors.append("metadata.dropped_columns must be a list of strings")
        else:
            for name in dropped:
                if name in self.columns:
                    self.errors.append(f"Column '{name}' listed in metadata.dropped_columns is still stored")

        stats = self.meta.get("stats")
        for name, stat in stats.items() if isinstance(stats, dict) else ():
            if not isinstance(stat, dict) or stat.get("type") != "categorical":
                continue
            labels = stat.get("categories")
            if not isinstance(labels, list):
                continue  # already reported
            if name not in self.columns:
                self.errors.append(f"Categorical stats column '{name}' is in no lane")
                continue
            want = pa.uint8() if len(labels) <= 256 else pa.uint16()
            if self.columns[name].schema.field(name).type != want:
                self.errors.append(f"Categorical column '{name}' ({len(labels)} categories) must have type {want}")
            counts = stat.get("counts")
            if counts is not None:
                if (
                    not isinstance(counts, list)
                    or len(counts) != len(labels)
                    or not all(_is_int(c) and c >= 0 for c in counts)
                ):
                    self.errors.append(f"stats['{name}'].counts must have one whole number per category")
                elif _is_int(stat.get("null_count")) and (
                    not _is_int(self.meta.get("total_rows"))
                    or sum(counts) + stat["null_count"] != self.meta.get("total_rows")
                ):
                    self.errors.append(f"stats['{name}'].counts and null_count do not add up to total_rows")
        return required_ok

    def _read_directory(self) -> bool:
        """Collect the pieces of every lane and check their order. Of unknown lanes, check only the order."""
        last_id, end = -1, 0
        try:
            for piece_id, run, offset, length in PieceIndex(self.source, self.header).runs():
                lane, tile_id = divmod(piece_id, LANE_STEP)
                if lane >= len(self.lanes):
                    self.errors.append(f"Piece {piece_id} is in lane {lane}, but there are {len(self.lanes)} lanes")
                    return False
                if tile_id + run > LANE_STEP:
                    self.errors.append(f"The entry of piece {piece_id} covers {run} ids and leaves lane {lane}")
                    return False
                if piece_id <= last_id:
                    self.errors.append(f"Pieces are not in ascending order: {piece_id} after {last_id}")
                    return False
                if offset > end:
                    self.errors.append(f"Piece {piece_id} is not stored right after the piece before it")
                last_id, end = piece_id + run - 1, max(end, offset + length)
                if not self.lanes[lane].is_known:
                    continue
                self.pieces.setdefault(lane, {}).update(dict.fromkeys(range(tile_id, tile_id + run), (offset, length)))
                if length > self.scan.max_piece_bytes:
                    self.scan.max_piece_bytes = length
                    self.scan.max_piece_coord = tuple(tileid_to_zxy(tile_id))
        except Exception as exc:
            self.errors.append(f"Corrupt PMTiles tile directory: {exc}")
            return False
        data_lanes = [lane for lane in self.lanes if lane.kind == "columns"]
        if not data_lanes:
            self.errors.append("Archive has no column lane")
            return False
        first = self.pieces.get(data_lanes[0].index, {})
        for lane in data_lanes[1:]:
            if self.pieces.get(lane.index, {}).keys() != first.keys():
                self.errors.append(f"Lane '{lane.name}' does not have the same tiles as lane '{data_lanes[0].name}'")
                return False
        if not first:
            self.errors.append("Archive contains 0 tiles")
            return False
        self.tiles = sorted(first)
        self.scan.tile_count = len(self.tiles)
        self.scan.actual_max_zoom = tileid_to_zxy(self.tiles[-1])[0]
        if self.header.get("max_zoom") != self.scan.actual_max_zoom:
            self.errors.append(
                f"PMTiles header max_zoom ({self.header.get('max_zoom')}) != deepest zoom level with rows "
                f"({self.scan.actual_max_zoom})"
            )
        if not self.is_map and self.tiles != list(range(len(self.tiles))):
            self.errors.append("Blocks must be numbered 0, 1, 2, ... without gaps")
        return True

    def _lane_of(self, ref: Any, kind: str, label: str) -> Lane | None:
        if not _is_int(ref) or not 0 <= ref < len(self.lanes) or self.lanes[ref].kind != kind:
            self.errors.append(f"{label}: {ref!r} is not a lane of kind '{kind}'")
            self.sums_ok = False
            return None
        return self.lanes[ref]

    def _fields(self, lane: Lane | None, label: str, want: dict[str, tuple[tuple[pa.DataType, ...], bool]]) -> None:
        """`want`: column -> (allowed types, may be null)."""
        if lane is None:
            return
        if lane.schema.names != list(want):
            self.errors.append(f"{label}: lane '{lane.name}' must have columns {list(want)}, found {lane.schema.names}")
            self.sums_ok = False
            return
        for name, (types, nullable) in want.items():
            field = lane.schema.field(name)
            if field.type not in types or (field.nullable and not nullable):
                self.errors.append(f"{label}: column '{name}' of lane '{lane.name}' has the wrong type ({field})")
                self.sums_ok = False

    def _number_column(self, name: Any, label: str) -> bool:
        stats = self.meta.get("stats")
        stat = stats.get(name) if isinstance(stats, dict) and isinstance(name, str) else None
        categorical = isinstance(stat, dict) and stat.get("type") == "categorical"
        ok = (
            isinstance(name, str)
            and name in self.columns
            and name not in ("row_id", "x_u16", "y_u16")
            and not categorical
            and _is_number_type(self.columns[name].schema.field(name).type)
        )
        if not ok:
            self.errors.append(f"{label}: {name!r} is not a stored numeric column")
            self.sums_ok = False
        return ok

    def _check_range_fits(self, split: dict[str, Any], label: str) -> None:
        """`range` is Int16. The stats show this without reading rows, so it also holds for very large archives."""
        stats = self.meta.get("stats")
        stat = stats.get(split["column"]) if isinstance(stats, dict) else None
        for end in ("min", "max"):
            value = stat.get(end) if isinstance(stat, dict) else None
            if not _is_num(value):
                continue
            place = float(value) / float(split["step"])
            if not math.isfinite(place) or not -32768 <= math.floor(place) <= 32767:
                self.errors.append(
                    f"{label}.split: step {split['step']} is too small, the {end} of '{split['column']}' "
                    f"({value}) does not fit in an Int16 range"
                )
                self.sums_ok = False

    def _check_area_metadata(self) -> list[int]:
        area = self.meta.get("area")
        if area is None:
            return []
        if not self.is_map:
            self.errors.append("metadata.area is only allowed on a map")
            self.sums_ok = False
            return []
        cells = area.get("cells") if isinstance(area, dict) else None
        grids = area.get("grids") if isinstance(area, dict) else None
        if not _is_int(cells) or not 2 <= cells <= 256 or cells & (cells - 1):
            self.errors.append(f"area.cells must be a power of 2 from 2 to 256, got {cells!r}")
            self.sums_ok = False
        if not isinstance(grids, list) or not grids or not all(isinstance(g, dict) for g in grids):
            self.errors.append("area.grids must be a non-empty list of JSON objects")
            self.sums_ok = False
            return []
        used: list[int] = []
        for i, grid in enumerate(grids):
            label = f"area.grids[{i}]"
            want: dict[str, tuple[tuple[pa.DataType, ...], bool]] = {
                "cell": ((pa.uint16(),), False),
                "n": ((pa.uint32(),), False),
            }
            split = grid.get("split")
            if split is not None:
                if not isinstance(split, dict) or not _is_num(split.get("step")) or split["step"] <= 0:
                    self.errors.append(f"{label}.split needs a 'column' and a 'step' above 0")
                    self.sums_ok = False
                elif self._number_column(split.get("column"), f"{label}.split"):
                    self._check_range_fits(split, label)
                want = {"range": ((pa.int16(),), True)} | want
            self._fields(self._lane_of(grid.get("lane"), "area", label), label, want)
            used.append(grid.get("lane"))
            sums = grid.get("sums", [])
            if not isinstance(sums, list) or not all(isinstance(s, dict) for s in sums):
                self.errors.append(f"{label}.sums must be a list of JSON objects")
                self.sums_ok = False
                continue
            names = [s.get("name") for s in sums]
            if len(set(map(str, names))) != len(names) or not all(isinstance(n, str) and n for n in names):
                self.errors.append(f"{label}.sums need unique names")
                self.sums_ok = False
            for item in sums:
                label_s = f"{label} sum {item.get('name')!r}"
                weight = item.get("weight")
                if item.get("column") is None and weight is None:
                    self.errors.append(f"{label_s} needs a 'column', a 'weight' or both")
                    self.sums_ok = False
                if item.get("column") is not None:
                    self._number_column(item["column"], label_s)
                if weight is not None:
                    if not isinstance(weight, dict) or not set(weight) <= {"column", "pow10"}:
                        self.errors.append(f"{label_s}: weight must be {{'column': ...}} with an optional 'pow10'")
                        self.sums_ok = False
                    else:
                        self._number_column(weight.get("column"), label_s)
                        if "pow10" in weight and not _is_num(weight["pow10"]):
                            self.errors.append(f"{label_s}: weight.pow10 must be a number")
                            self.sums_ok = False
                lane = self._lane_of(item.get("lane"), "area", label_s)
                used.append(item.get("lane"))
                if lane is None:
                    continue
                sum_idx = lane.schema.names.index("sum") if "sum" in lane.schema.names else -1
                value = pa.float64() if sum_idx >= 0 and lane.schema.field(sum_idx).type == pa.float64() else pa.float32()
                want_sum: dict[str, tuple[tuple[pa.DataType, ...], bool]] = {"sum": ((value,), False)}
                if "n" in lane.schema.names:
                    want_sum["n"] = ((pa.uint32(),), False)
                if "weight" in lane.schema.names:
                    want_sum["weight"] = ((value,), False)
                self._fields(lane, label_s, want_sum)
        return used

    def _check_groups_metadata(self) -> list[int]:
        groups = self.meta.get("groups")
        if groups is None:
            return []
        if not isinstance(groups, dict) or not all(isinstance(g, dict) for g in groups.values()):
            self.errors.append("metadata.groups must map column names to {'lane': <int>}")
            self.sums_ok = False
            return []
        stats = self.meta.get("stats") if isinstance(self.meta.get("stats"), dict) else {}
        for name, item in groups.items():
            label = f"groups['{name}']"
            stat = stats.get(name)
            if name not in self.columns or not isinstance(stat, dict) or stat.get("type") != "categorical":
                self.errors.append(f"{label} is not a stored categorical column")
                self.sums_ok = False
                continue
            lane = self._lane_of(item.get("lane"), "groups", label)
            code = self.columns[name].schema.field(name).type
            self._fields(
                lane, label, {"tile": ((pa.uint64(),), False), "code": ((code,), True), "n": ((pa.uint32(),), False)}
            )
            if lane is not None and list(self.pieces.get(lane.index, {})) != [0]:
                self.errors.append(f"{label} must have exactly one piece, at tile id 0")
                self.sums_ok = False
        return [item.get("lane") for item in groups.values()]

    def _check_summary_lanes_used(self, used: list[Any]) -> None:
        summary = [lane.index for lane in self.lanes if lane.kind in ("area", "groups")]
        refs = [u for u in used if _is_int(u)]
        if len(set(refs)) != len(refs):
            self.errors.append("Two entries of metadata.area or metadata.groups use the same lane")
            self.sums_ok = False
        for index in summary:
            if index not in refs:
                self.errors.append(f"Lane '{self.lanes[index].name}' is not used by metadata.area or metadata.groups")

    # ---- pieces -------------------------------------------------------------------------------

    def _decode(self, lane: Lane, tile_id: int) -> pa.Table | None:
        """Read one piece and check its framing. Returns `None` if it cannot be read."""
        offset, length = self.pieces[lane.index][tile_id]
        raw = self.source(self.header["tile_data_offset"] + offset, length)
        where = f"Tile {'/'.join(map(str, tileid_to_zxy(tile_id)))}" if self.is_map else f"Block {tile_id}"
        where = f"{where} of lane '{lane.name}'"
        try:
            if len(raw) < 5 or raw[:4] != b"\x28\xb5\x2f\xfd" or not raw[4] & 0x04:
                self.errors.append(f"{where} has no Zstd content checksum")
            data = zstd_decompress(raw)
            if data[:4] != b"\xff\xff\xff\xff" or data[-8:] != IPC_EOS:
                self.errors.append(f"{where} must start with an IPC message and end with the 8-byte EOS marker")
            batches = lane.decode(data)
        except Exception as exc:
            self.errors.append(f"{where} cannot be read: {exc}")
            return None
        if len(batches) != 1 or batches[0].num_rows == 0:
            self.errors.append(f"{where} must hold exactly 1 RecordBatch with at least 1 row")
            return None
        return pa.Table.from_batches(batches)

    def _needed_columns(self) -> list[str]:
        """Columns kept for the checks across tiles."""
        names = {"row_id"} | ({"x_u16", "y_u16"} if self.is_map else set())
        if self.sums_ok:
            names |= set(self.meta.get("groups") or {})
            for grid in (self.meta.get("area") or {}).get("grids", []):
                names.add((grid.get("split") or {}).get("column"))
                for item in grid.get("sums", []):
                    names |= {item.get("column"), (item.get("weight") or {}).get("column")}
        return [n for n in self.columns if n in names]

    def _read_rows(self) -> pa.Table | None:
        """Read every tile, check it, and return the columns needed later (or `None` if unusable)."""
        total_rows = self.meta.get("total_rows")
        keep = self._needed_columns() if _is_int(total_rows) and total_rows <= self.max_exact_rows else []
        stats = self.meta.get("stats") if isinstance(self.meta.get("stats"), dict) else {}
        self.nulls = dict.fromkeys(self.columns, 0)
        self.counts: dict[str, dict[int, int]] = {
            n: {}
            for n, s in stats.items()
            if isinstance(s, dict)
            and s.get("type") == "categorical"
            and isinstance(s.get("categories"), list)
            and n in self.columns
            and self.columns[n].schema.field(n).type in (pa.uint8(), pa.uint16())
        }
        kept: list[pa.Table] = []
        broken = False
        for done, tile_id in enumerate(self.tiles):
            if self.max_tiles is not None and done >= self.max_tiles:
                self.warnings.append(f"Stopped tile scan after {self.max_tiles} tiles (partial scan requested)")
                return None
            parts = {lane.index: self._decode(lane, tile_id) for lane in self.lanes if lane.kind == "columns"}
            if any(part is None for part in parts.values()):
                broken = True
                continue
            z, x, y = tileid_to_zxy(tile_id)
            label = f"Tile {z}/{x}/{y}" if self.is_map else f"Block {tile_id}"
            sizes = {part.num_rows for part in parts.values() if part is not None}
            if len(sizes) != 1:
                self.errors.append(f"{label}: its pieces have different numbers of rows {sorted(sizes)}")
                broken = True
                continue
            rows = sizes.pop()
            self.scan.total_rows += rows
            self.scan.observed_max_tile_rows = max(self.scan.observed_max_tile_rows, rows)
            self._check_tile_size(label, z, tile_id, rows)
            table = pa.table({name: parts[lane.index][name] for name, lane in self.columns.items()})
            for name in self.columns:
                self.nulls[name] += table[name].null_count
            for name, seen in self.counts.items():
                labels = len(stats[name].get("categories") or [])
                for item in pc.value_counts(table[name].combine_chunks()).to_pylist():
                    code = item["values"]
                    if code is None:
                        continue
                    if code >= labels:
                        self.errors.append(f"{label}: column '{name}' has code {code}, expected 0..{labels - 1}")
                    seen[code] = seen.get(code, 0) + item["counts"]
            if keep:
                part = table.select(keep)
                for name, value, kind in (("__z", z, pa.int64()), ("__x", x, pa.int64()), ("__y", y, pa.int64()), ("__t", tile_id, pa.uint64())):
                    part = part.append_column(name, pa.repeat(pa.scalar(value, kind), rows))
                kept.append(part)
        if broken:
            return None
        return pa.concat_tables(kept) if kept else pa.table({"row_id": pa.array([], pa.uint64())})

    def _check_tile_size(self, label: str, z: int, tile_id: int, rows: int) -> None:
        if not self.is_map:
            size = self.meta.get("block_rows")
            if _is_int(size) and (rows > size or (rows < size and tile_id != self.tiles[-1])):
                self.errors.append(f"{label} has {rows} rows, expected {size}")
            return
        limit, most = self.meta.get("tile_capacity"), self.meta.get("max_tile_rows")
        if _is_int(most) and rows > most:
            self.errors.append(f"{label} has {rows} rows > declared max_tile_rows ({most})")
        nominal, grid = self.meta.get("nominal_max_zoom"), self.meta.get("grid_size")
        if not _is_int(nominal) or z >= nominal:
            return
        if self.meta.get("sampling") == "even_coverage" and _is_int(grid) and z <= 6:
            limit = grid * grid
        if _is_int(limit) and rows > limit:
            self.errors.append(f"{label} has {rows} rows, more than the {limit} allowed at its zoom level")

    def _check_totals(self, rows: pa.Table) -> None:
        if not _is_int(self.meta.get("total_rows")) or self.scan.total_rows != self.meta.get("total_rows"):
            self.errors.append(
                f"Sum of tile rows ({self.scan.total_rows}) != metadata.total_rows ({self.meta.get('total_rows')})"
            )
        stats = self.meta.get("stats") if isinstance(self.meta.get("stats"), dict) else {}
        for name, stat in stats.items():
            if not isinstance(stat, dict) or name not in self.columns:
                continue
            if not _is_int(stat.get("null_count")) or stat.get("null_count") != self.nulls[name]:
                self.errors.append(
                    f"Column '{name}' has {self.nulls[name]} nulls, but stats say {stat.get('null_count')}"
                )
            counts = stat.get("counts")
            if name in self.counts and isinstance(counts, list):
                if counts != [self.counts[name].get(code, 0) for code in range(len(counts))]:
                    self.errors.append(f"stats['{name}'].counts do not match the rows")

    # ---- checks across tiles --------------------------------------------------------------------

    def _check_row_ids(self, con: duckdb.DuckDBPyConnection) -> None:
        total, distinct = con.execute("SELECT count(*), count(DISTINCT row_id) FROM r").fetchall()[0]
        if total != distinct:
            self.errors.append(f"Global row_id uniqueness violated: {distinct} distinct row_ids across {total} rows")

    def _check_blocks(self, con: duckdb.DuckDBPyConnection) -> None:
        from arrowtiles.builder import _duckdb_splitmix64_sql

        priority = self.meta.get("priority")
        if not isinstance(priority, dict) or priority.get("kind") != "random" or not _is_int(priority.get("seed")):
            self.errors.append("A table without a map needs priority {'kind': 'random', 'seed': <int>}")
            return
        rank = _duckdb_splitmix64_sql("row_id", priority["seed"])
        bad = con.execute(
            f"""WITH b AS (SELECT __t AS t, min(k) AS lo, max(k) AS hi FROM (SELECT __t, {rank} AS k FROM r) GROUP BY 1)
                SELECT min(t) FROM (SELECT t, lo, lag(hi) OVER (ORDER BY t) AS before FROM b) WHERE lo <= before"""
        ).fetchall()[0][0]
        if bad is not None:
            self.errors.append(f"Block {bad} holds rows that rank before rows of the block in front of it")

    def _check_groups(self, con: duckdb.DuckDBPyConnection) -> None:
        for name, item in (self.meta.get("groups") or {}).items():
            stored = self._decode(self.lanes[item["lane"]], 0)
            if stored is None:
                continue
            con.register("stored", stored.append_column("i", pa.array(range(stored.num_rows), pa.int64())))
            wrong = con.execute(
                f"""WITH t AS (SELECT __t AS tile, {_quote(name)} AS code, count(*) AS n FROM r GROUP BY ALL),
                         w AS (SELECT *, row_number() OVER (ORDER BY tile, code NULLS LAST) - 1 AS i FROM t)
                    SELECT count(*) FROM w FULL JOIN stored s ON w.i = s.i
                    WHERE w.tile IS DISTINCT FROM s.tile OR w.code IS DISTINCT FROM s.code OR w.n IS DISTINCT FROM s.n"""
            ).fetchall()[0][0]
            con.unregister("stored")
            if wrong:
                self.errors.append(f"groups['{name}'] does not match the rows ({wrong} entries differ or are out of order)")

    def _expected_area_tiles(self) -> set[int]:
        out: set[int] = set()
        for tile_id in self.tiles:
            z, x, y = tileid_to_zxy(tile_id)
            while z > 0:
                z, x, y = z - 1, x >> 1, y >> 1
                parent = zxy_to_tileid(z, x, y)
                if parent in out:
                    break
                out.add(parent)
        return out

    def _check_area(self, con: duckdb.DuckDBPyConnection) -> None:
        area = self.meta.get("area")
        if not isinstance(area, dict):
            return
        expected = self._expected_area_tiles()
        for i, grid in enumerate(area["grids"]):
            sums = grid.get("sums", [])
            lanes = [self.lanes[grid["lane"]], *(self.lanes[item["lane"]] for item in sums)]
            if any(set(self.pieces.get(lane.index, {})) != expected for lane in lanes):
                self.errors.append(f"area.grids[{i}]: its lanes must have a piece for exactly the {len(expected)} tiles with deeper tiles")
                continue
            for level, stored in self._stored_grids(i, lanes, sorted(expected)):
                con.register("stored", stored)
                self._compare_grid(con, f"area.grids[{i}] at zoom {level}", area["cells"], level, grid, sums, lanes)
                con.unregister("stored")

    def _stored_grids(self, i: int, lanes: list[Lane], tile_ids: list[int]) -> Iterator[tuple[int, pa.Table]]:
        """One table per zoom level: tile `ax`/`ay`, position `i`, the grid, and `s<k>_<column>` per sum."""
        by_level: dict[int, list[pa.Table]] = {}
        for tile_id in tile_ids:
            z, x, y = tileid_to_zxy(tile_id)
            parts = [self._decode(lane, tile_id) for lane in lanes]
            if any(part is None for part in parts):
                continue
            rows = parts[0].num_rows
            if any(part.num_rows != rows for part in parts):
                self.errors.append(f"area.grids[{i}]: the lanes have different numbers of rows at tile {z}/{x}/{y}")
                continue
            data = {name: parts[0][name] for name in parts[0].schema.names}
            for k, part in enumerate(parts[1:]):
                data |= {f"s{k}_{name}": part[name] for name in part.schema.names}
            data |= {"ax": pa.repeat(pa.scalar(x, pa.int64()), rows), "ay": pa.repeat(pa.scalar(y, pa.int64()), rows)}
            data["i"] = pa.array(range(rows), pa.int64())
            by_level.setdefault(z, []).append(pa.table(data))
        for z in sorted(by_level):
            yield z, pa.concat_tables(by_level[z])

    def _compare_grid(
        self,
        con: duckdb.DuckDBPyConnection,
        label: str,
        cells: int,
        level: int,
        grid: dict[str, Any],
        sums: list[dict[str, Any]],
        lanes: list[Lane],
    ) -> None:
        depth = level + cells.bit_length() - 1

        def axis(tile: str, u16: str) -> str:  # same as _pieces.grid_position
            per_tile = f"(1::BIGINT << greatest({depth} - __z, 0))"
            inside = f"least({per_tile} - 1, ({u16}::BIGINT * {per_tile}) // 65535)"
            return f"CASE WHEN __z <= {depth} THEN {tile} * {per_tile} + {inside} ELSE {tile} >> greatest(__z - {depth}, 0) END"

        def number(column: str) -> str:  # NULL if missing
            value = f"{_quote(column)}::DOUBLE"
            return f"CASE WHEN isfinite({value}) THEN {value} END"

        split = grid.get("split")
        if split:
            raw_pos = f"floor(({number(split['column'])}) / {float(split['step'])!r})"
            oob = con.execute(
                f"SELECT count(*) FROM r WHERE ({raw_pos}) < -32768 OR ({raw_pos}) > 32767"
            ).fetchall()[0][0]
            if oob:
                self.errors.append(
                    f"{label}.split: {oob} row(s) of '{split['column']}' do not fit in an Int16 range with step {split['step']}"
                )
                return
            ranges = f"({raw_pos})::BIGINT"
        else:
            ranges = "NULL::BIGINT"
        selects, tests = [], []
        for k, item in enumerate(sums):
            value = number(item["column"]) if item.get("column") is not None else "1::DOUBLE"
            weight = "1::DOUBLE"
            if item.get("weight") is not None:
                weight = number(item["weight"]["column"])
                if "pow10" in item["weight"]:
                    weight = f"pow(10::DOUBLE, {float(item['weight']['pow10'])!r} * ({weight}))"
            both = f"({weight}) * ({value})"
            selects += [
                f"coalesce(sum({both}), 0) AS t{k}_sum",
                f"coalesce(sum(abs({both})), 0) AS t{k}_abs",
                f"count({both}) AS t{k}_n",
                f"coalesce(sum(CASE WHEN ({both}) IS NOT NULL THEN {weight} END), 0) AS t{k}_weight",
            ]
            names = lanes[k + 1].schema.names
            tests.append((item, "sum", f"abs(s{k}_sum - t{k}_sum) > {SUM_TOLERANCE} * t{k}_abs + 1e-37"))
            if "n" in names:
                tests.append((item, "n", f"s{k}_n <> t{k}_n"))
            elif item.get("column") is not None or item.get("weight") is not None:
                tests.append((item, "missing n (values are missing)", f"t{k}_n <> truth.n"))
            if "weight" in names:
                tests.append((item, "weight", f"abs(s{k}_weight - t{k}_weight) > {SUM_TOLERANCE} * abs(t{k}_weight) + 1e-37"))
            elif item.get("column") is not None and item.get("weight") is not None:
                if not any(o.get("column") is None and o.get("weight") == item["weight"] for o in sums):
                    self.errors.append(f"{label}: sum {item['name']!r} needs a 'weight' column")
                has_weight = f"count({weight}) AS t{k}_w"
                selects.append(has_weight)
                tests.append((item, "missing weight (values are missing)", f"t{k}_n <> t{k}_w"))
        q = cells.bit_length() - 1
        stored_range = "range::BIGINT" if split else "NULL::BIGINT"
        con.execute(
            f"""CREATE OR REPLACE TEMP TABLE truth AS
                WITH g AS (SELECT *, {axis('__x', 'x_u16')} AS gx, {axis('__y', 'y_u16')} AS gy, {ranges} AS rg FROM r),
                     a AS (SELECT gx >> {q} AS ax, gy >> {q} AS ay, rg,
                                  (gy & {cells - 1}) * {cells} + (gx & {cells - 1}) AS cell, count(*) AS n
                                  {''.join(', ' + s for s in selects)}
                           FROM g WHERE (gx >> {q}, gy >> {q}) IN (SELECT (ax, ay) FROM stored) GROUP BY ALL)
                SELECT *, row_number() OVER (PARTITION BY ax, ay ORDER BY rg NULLS LAST, cell) - 1 AS i FROM a"""
        ).fetchall()
        wrong = con.execute(
            f"""SELECT count(*) FROM truth FULL JOIN stored ON truth.ax = stored.ax AND truth.ay = stored.ay AND truth.i = stored.i
                WHERE truth.cell IS DISTINCT FROM stored.cell OR truth.n IS DISTINCT FROM stored.n
                   OR truth.rg IS DISTINCT FROM {stored_range}"""
        ).fetchall()[0][0]
        if wrong:
            self.errors.append(f"{label}: {wrong} cells have the wrong count, place or order")
            return
        for item, what, test in tests:
            wrong = con.execute(
                f"SELECT count(*) FROM truth JOIN stored USING (ax, ay, i) WHERE {test}"
            ).fetchall()[0][0]
            if wrong:
                self.errors.append(f"{label}: sum {item['name']!r} is wrong in {wrong} cells ({what})")
