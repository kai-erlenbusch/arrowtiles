"""ArrowTiles v0.1/v0.2 2-pass DuckDB + Rust (PyO3) builder (Phase 2 deterministic & single-scan preflight)."""

from __future__ import annotations

import hashlib
import json
import math
import multiprocessing
import os
import re
import struct
import tempfile
import time
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.cffi as pc

from arrowtiles._pieces import MAX_LANES

SPEC_FORMAT = "arrowtiles"
SPEC_VERSION_V01 = "0.1"
SPEC_VERSION_LANES = "0.2"  # SPEC.md §7: separate columns, group counts, sums per area
SPEC_VERSION = SPEC_VERSION_LANES
FORMAT_VERSIONS = (SPEC_VERSION_V01, SPEC_VERSION_LANES)
# Viewers read the rows per group and tile of a column in one go: at most about 8 MiB
MAX_GROUP_ROWS = 1 << 23
SPEC_TILING = "quadtree-2d"
DEFAULT_TILE_CAPACITY = 25_000
DEFAULT_GAIA_TILE_CAPACITY = 100_000
DEFAULT_MAX_TILE_ROWS = 262_144
DEFAULT_NOMINAL_MAX_ZOOM = 14
DEFAULT_RANDOM_SEED = 42
MAX_CATEGORIES_CAP = 65_535
DEFAULT_AUTO_MAX_CATEGORIES = 4_096
OVERVIEW_Z0_2_WARN_BYTES = 10 * 1024 * 1024  # 10 MiB compressed Z=0..2 overview threshold
JS_MAX_SAFE_INTEGER = 9_007_199_254_740_991   # 2^53 - 1
FLOAT32_SAFE_MAX = 3.4028234e38               # Safe finite IEEE-754 Float32 ceiling (< FLT_MAX)
PANDAS_INDEX_COL_RE = re.compile(r"^__index_level_\d+__$")


def _round_f32(val: float) -> float:
    """Round a finite float to exact IEEE-754 Float32 precision, normalizing -0.0 to 0.0."""
    rounded = struct.unpack("<f", struct.pack("<f", val))[0]
    return 0.0 if rounded == 0.0 else rounded

SPLITMIX64_GAMMA = 11400714819323198485  # 0x9E3779B97F4A7C15
SPLITMIX64_MUL1 = 13787848793156543929   # 0xBF58476D1CE4E5B9
SPLITMIX64_MUL2 = 10723151780598845931   # 0x94D049BB133111EB
MASK_U64 = 18446744073709551615          # 0xFFFFFFFFFFFFFFFF


def splitmix64_py(row_id: int, seed: int) -> int:
    """Portable unsigned 64-bit SplitMix64 mix over (row_id, seed) per SPEC.md §6.1."""
    r_u64 = int(row_id) & MASK_U64
    seed_u64 = int(seed) & MASK_U64
    z0 = (r_u64 + seed_u64 + SPLITMIX64_GAMMA) & MASK_U64
    z1 = ((z0 ^ (z0 >> 30)) * SPLITMIX64_MUL1) & MASK_U64
    z2 = ((z1 ^ (z1 >> 27)) * SPLITMIX64_MUL2) & MASK_U64
    return (z2 ^ (z2 >> 31)) & MASK_U64


def _duckdb_splitmix64_sql(row_id_expr: str, seed: int) -> str:
    """Render portable unsigned 64-bit SplitMix64 in DuckDB SQL using UHUGEINT wrapping arithmetic."""
    seed_plus_gamma = ((int(seed) & MASK_U64) + SPLITMIX64_GAMMA) & MASK_U64
    mask_sql = f"CAST({MASK_U64} AS UHUGEINT)"
    r_u128 = f"CAST(CAST({row_id_expr} AS UBIGINT) AS UHUGEINT)"
    z0 = f"(({r_u128} + CAST({seed_plus_gamma} AS UHUGEINT)) & {mask_sql})"
    z1 = f"((xor({z0}, ({z0} >> 30)) * CAST({SPLITMIX64_MUL1} AS UHUGEINT)) & {mask_sql})"
    z2 = f"((xor({z1}, ({z1} >> 27)) * CAST({SPLITMIX64_MUL2} AS UHUGEINT)) & {mask_sql})"
    return f"CAST(xor({z2}, ({z2} >> 31)) AS UBIGINT)"

RESERVED_COLUMN_NAMES = frozenset({"row_id", "x_u16", "y_u16", "z", "final_tile_id"})

RESERVED_METADATA_KEYS = frozenset(
    {
        "format",
        "version",
        "tiling",
        "required_features",
        "arrow_schema",
        "bounds",
        "priority",
        "sampling",
        "grid_size",
        "nominal_max_zoom",
        "tile_capacity",
        "max_tile_rows",
        "total_rows",
        "dropped_rows",
        "dropped_columns",
        "stats",
        "tile_stats",
        "view",
        "layers",
        "edges",
    }
)

# Free for custom use in v0.1
V02_METADATA_KEYS = frozenset({"lanes", "area", "groups", "block_rows"})

DUCKDB_INTEGER_TYPES = frozenset(
    {
        "TINYINT",
        "SMALLINT",
        "INTEGER",
        "INT",
        "BIGINT",
        "HUGEINT",
        "UTINYINT",
        "USMALLINT",
        "UINTEGER",
        "UBIGINT",
    }
)

DUCKDB_NUMERIC_TYPES = DUCKDB_INTEGER_TYPES | frozenset(
    {"FLOAT", "REAL", "DOUBLE", "DECIMAL", "NUMERIC"}
)

# Types that can be added up in the sums of v0.2: whole numbers and floats in Arrow too
_SUMMABLE_TYPES = (DUCKDB_INTEGER_TYPES - {"HUGEINT"}) | {"FLOAT", "REAL", "DOUBLE"}
# Number columns that `area="auto"` adds up. The others still have the row count. With 30 million rows,
# 8 sums make the build 2 to 4% longer, and 16 about 30%.
MAX_AUTO_SUMS = 8

DUCKDB_TEMPORAL_TYPES = frozenset(
    {
        "DATE",
        "TIMESTAMP",
        "TIMESTAMP_S",
        "TIMESTAMP_MS",
        "TIMESTAMP_NS",
        "TIMESTAMPTZ",
        "TIMESTAMP WITH TIME ZONE",
    }
)


def _should_downcast_double(
    min_f: float,
    max_f: float,
    has_min: bool = True,
    has_max: bool = True,
) -> tuple[bool, str]:
    """Return whether a DOUBLE payload column can be safely downcast to Float32."""
    if (has_min and abs(min_f) > FLOAT32_SAFE_MAX) or (has_max and abs(max_f) > FLOAT32_SAFE_MAX):
        return (
            False,
            f"range [{min_f:.3g}, {max_f:.3g}] exceeds Float32 bounds",
        )
    if has_min and has_max and max_f > min_f:
        max_abs = max(abs(min_f), abs(max_f))
        if (max_f - min_f) < max_abs * 1e-4:
            return (
                False,
                f"narrow relative span ({max_f - min_f:.6g} across [{min_f:.6g}, {max_f:.6g}]) would lose Float32 precision",
            )
    elif (
        has_min
        and has_max
        and min_f == max_f
        and abs(min_f) > 16_777_216.0
        and _round_f32(min_f) != min_f
    ):
        return (
            False,
            f"constant value {min_f:.17g} exceeds 2^24 Float32 exact integer precision",
        )
    return True, ""


def _reject_non_finite_json(constant: str) -> Any:
    raise ValueError(
        f"Invalid JSON constant '{constant}': NaN and Infinity are forbidden in RFC 8259 metadata"
    )


def parse_strict_json_object(raw_json: str, label: str = "JSON") -> dict[str, Any]:
    """Parse a JSON string strictly (rejecting NaN/Infinity) and require a top-level object."""
    try:
        parsed = json.loads(raw_json, parse_constant=_reject_non_finite_json)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"Invalid {label}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"{label} must be a JSON object, got {type(parsed).__name__}")
    return parsed


_GAIA_LIGHT = {"column": "phot_g_mean_mag", "pow10": -0.4}
GAIA_AREA: dict[str, Any] = {
    "cells": 32,
    "grids": [
        {"sums": [{"name": "teff_gspphot", "column": "teff_gspphot"}]},
        {
            "split": {"column": "phot_g_mean_mag", "step": 2},
            "sums": [
                {"name": "flux_g", "weight": _GAIA_LIGHT},
                {"name": "flux_g*bp_rp", "column": "bp_rp", "weight": _GAIA_LIGHT},
            ],
        },
    ],
}


def _area_option(
    area: str | dict[str, Any] | None, format_version: str, default: str
) -> str | dict[str, Any] | None:
    """Settle the `area` option: "auto", sums as in SPEC.md §7.5, or `None` for no sums."""
    if format_version not in FORMAT_VERSIONS:
        raise ValueError(f"format_version must be one of {FORMAT_VERSIONS}, got {format_version!r}")
    if area is None:
        area = default if format_version == SPEC_VERSION_LANES else "none"
    if isinstance(area, str) and area not in ("auto", "none"):
        area = parse_strict_json_object(area, label="area")
    if area != "none" and format_version != SPEC_VERSION_LANES:
        raise ValueError(f"area needs format_version '{SPEC_VERSION_LANES}' (--format {SPEC_VERSION_LANES})")
    return None if area == "none" else area


def _check_lane_count(count: int) -> None:
    if count > MAX_LANES:
        raise ValueError(
            f"This table needs {count:,} lanes, and format 0.2 allows {MAX_LANES:,}. Store fewer columns."
        )


def _check_area(
    area: dict[str, Any], numbers: set[str], stats: dict[str, dict[str, Any]], total_rows: int
) -> dict[str, Any]:
    """Check `area` before the long work starts, and return it without lane numbers.

    `numbers` are the stored columns that can be added up. The engine checks the limits again on
    the stored values.
    """

    def known(obj: Any, keys: set[str], label: str) -> dict[str, Any]:
        if not isinstance(obj, dict):
            raise ValueError(f"{label} must be a JSON object")
        if unknown := sorted(set(obj) - keys - {"lane"}):  # The builder numbers the lanes itself
            raise ValueError(f"{label} has unknown key(s): {', '.join(map(str, unknown))}")
        return {k: v for k, v in obj.items() if k != "lane" and v is not None}

    def items(obj: dict[str, Any], key: str, label: str) -> list[Any]:
        if not isinstance(obj.get(key, []), list):
            raise ValueError(f"{label}.{key} must be a list")
        return obj.get(key, [])

    def column(obj: dict[str, Any], label: str) -> str:
        name = obj.get("column")
        if not isinstance(name, str) or name not in numbers:
            raise ValueError(f"{label}: {name!r} is not a stored numeric column")
        return name

    def number(obj: dict[str, Any], key: str, label: str) -> float:
        v = obj.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"{label}.{key} must be a number")
        if float(f"{v:.15g}") != v:  # Readers in other languages may read more digits differently
            raise ValueError(f"{label}.{key} may have at most 15 digits, got {v!r}")
        return float(v)

    def ends(name: str) -> list[float]:
        stat = stats.get(name, {})
        return [float(stat[e]) for e in ("min", "max") if e in stat]

    out = known(area, {"cells", "grids"}, "area")
    cells = out.setdefault("cells", GAIA_AREA["cells"])
    if type(cells) is not int or not 2 <= cells <= 256 or cells & (cells - 1):
        raise ValueError(f"area.cells must be a power of 2 from 2 to 256, got {cells!r}")
    grids = []
    for i, raw_grid in enumerate(items(out, "grids", "area")):
        label = f"area.grids[{i}]"
        grid = known(raw_grid, {"split", "sums"}, label)
        if "split" in grid:
            split = grid["split"] = known(grid["split"], {"column", "step"}, f"{label}.split")
            name, step = column(split, f"{label}.split"), number(split, "step", f"{label}.split")
            if step <= 0:
                raise ValueError(f"{label}.split.step must be above 0")
            for end in ends(name):
                if not -32768 <= end / step < 32768:
                    raise ValueError(
                        f"{label}.split: step {split['step']} is too small, value {end} of "
                        f"'{name}' does not fit in an Int16 range"
                    )
        sums, names = [], set()
        for raw_sum in items(grid, "sums", label):
            item = known(raw_sum, {"name", "column", "weight"}, f"{label}.sums")
            name = item.get("name")
            if not isinstance(name, str) or not name or name in names:
                raise ValueError(f"{label}.sums need a unique 'name', got {name!r}")
            names.add(name)
            label_s = f"{label} sum '{name}'"
            if "column" not in item and "weight" not in item:
                raise ValueError(f"{label_s} needs a 'column', a 'weight' or both")
            largest = max(map(abs, ends(column(item, label_s))), default=0.0) if "column" in item else 1.0
            if "weight" in item:
                weight = item["weight"] = known(item["weight"], {"column", "pow10"}, f"{label_s} weight")
                values = ends(column(weight, f"{label_s} weight"))
                if "pow10" in weight:
                    power = number(weight, "pow10", f"{label_s} weight")
                    values = [10.0 ** min(power * v, 308.0) if power * v < 308 else math.inf for v in values]
                heaviest = max(map(abs, values), default=0.0)
                largest = max(largest, 1.0) * heaviest
            if not math.isfinite(largest * total_rows):
                raise ValueError(f"{label_s} becomes too large for a Float64")
            sums.append(item)
        grids.append({**grid, "sums": sums})
    if not grids:
        raise ValueError("area.grids must be a non-empty list")
    return {"cells": cells, "grids": grids}


def _load_core_module():
    try:
        from arrowtiles import _core

        if _core is not None:
            return _core
    except ImportError:
        pass
    try:
        import arrowtiles_core as _core  # type: ignore[no-redef]

        if _core is not None:
            return _core
    except ImportError:
        pass
    raise ImportError(
        "Native engine 'arrowtiles._core' not found. "
        "Run `maturin develop --release` inside the project virtualenv."
    )


def _compute_files_fingerprint(sorted_paths: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for p_str in sorted_paths:
        st = os.stat(p_str)
        out.append(
            {
                "path": p_str,
                "size": int(st.st_size),
                "mtime_ns": int(st.st_mtime_ns),
            }
        )
    return out


REPEATED_ROWS_CHOICES = ("warn", "drop", "error", "keep")
_WORK_DIR_NAME = "arrowtiles_partitions"
_MANIFEST_FORMAT = "arrowtiles-partitions-v3"
REGION_TARGET_ROWS = 2_000_000
_WORK_FILE_RE = re.compile(
    r"^(region_\d+_\d+\.(keys|rows)|tiles\.bin|(lookalikes|repeats)\.arrow|manifest\.json(\.tmp)?)$"
)
_MEMORY_UNITS = {"B": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}


def _clear_work_dir(work_dir: str) -> None:
    """Remove files made by an earlier build. Anything else in the folder is left alone."""
    if not os.path.isdir(work_dir):
        return
    for name in os.listdir(work_dir):
        if _WORK_FILE_RE.match(name):
            os.remove(os.path.join(work_dir, name))
    try:
        os.rmdir(work_dir)
    except OSError:
        pass  # Not empty


# Row number across all input files, as the row id of tables that have none
_FILE_ROW_ID = "CAST(off.base_offset + src.file_row_number AS UBIGINT)"
_JOIN_FILE_OFFSETS = (
    "INNER JOIN \"__at_file_offsets\" AS off "
    "ON replace(src.filename, '\\', '/') = off.file_path"
)


def _find_repeats(
    con: duckdb.DuckDBPyConnection,
    source: tuple[str, str, list[str]],
    lookalikes: str,
    answer: str,
) -> None:
    """Find which look-alike rows are equal in the source too, and write their row ids.

    The tiles leave out some columns and round others, so rows that look the same there can still
    differ. `source` is the FROM clause (table alias `src`), the row id expression and the columns
    to compare. Rows of one group that are equal in all of them count as one row and its repeats.
    """
    from_sql, row_id, columns = source
    q = ArrowTilesBuilder._quote_ident
    with pa.OSFile(lookalikes, "rb") as f, pa.ipc.open_stream(f) as rows:
        con.register("__at_tmp_lookalikes", rows)
        con.execute(
            'CREATE OR REPLACE TEMP TABLE "__at_lookalikes" AS SELECT * FROM __at_tmp_lookalikes'
        )
        con.unregister("__at_tmp_lookalikes")
    same = ", ".join(["look.grp", *(f"src.{q(c)}" for c in columns)])
    repeats = con.sql(
        f"""
        SELECT row_id FROM (
            SELECT look.row_id, row_number() OVER (PARTITION BY {same} ORDER BY look.row_id) AS nth
            FROM {from_sql}
            INNER JOIN "__at_lookalikes" AS look ON look.row_id = CAST({row_id} AS UBIGINT)
        ) WHERE nth > 1
        """
    ).to_arrow_reader(batch_size=100_000)
    with pa.OSFile(answer, "wb") as f, pa.ipc.new_stream(f, repeats.schema) as out:
        for batch in repeats:
            out.write_batch(batch)
    con.execute('DROP TABLE "__at_lookalikes"')


def _parse_memory(text: str) -> int:
    """Parse DuckDB's rendering of a memory size, e.g. '37.2 GiB'."""
    m = re.match(r"^\s*([\d.]+)\s*([KMGT]?)i?B(?:ytes)?\s*$", text.replace("bytes", "B"))
    if not m:
        raise ValueError(f"Unrecognised memory size '{text}'")
    return int(float(m.group(1)) * _MEMORY_UNITS[m.group(2) or "B"])


class ArrowTilesBuilder:
    """Two-pass out-of-core DuckDB + Rust ArrowTiles (v0.1 & v0.2) builder."""

    def __init__(
        self,
        memory_limit: str = "40GB",
        temp_dir: str | os.PathLike[str] | None = None,
        threads: int | None = None,
        show_progress: bool = True,
    ) -> None:
        if threads is None:
            total_threads = max(2, (multiprocessing.cpu_count() or 4) - 2)
        else:
            total_threads = max(2, int(threads))
        duckdb_threads = max(1, int(total_threads * 0.6))
        rayon_threads = max(1, total_threads - duckdb_threads)

        self.rayon_threads = rayon_threads
        self.total_threads = total_threads
        self.show_progress = show_progress

        self._explicit_temp_dir = temp_dir is not None
        self._owned_temp_dir: tempfile.TemporaryDirectory[str] | None = None
        if temp_dir is not None:
            resolved_temp = Path(temp_dir)
            resolved_temp.mkdir(parents=True, exist_ok=True)
            self.temp_dir = str(resolved_temp.resolve())
        else:
            self._owned_temp_dir = tempfile.TemporaryDirectory(prefix="arrowtiles_")
            self.temp_dir = str(Path(self._owned_temp_dir.name).resolve())

        self.con: duckdb.DuckDBPyConnection | None = duckdb.connect(
            config={
                "temp_directory": self.temp_dir,
                "max_memory": memory_limit,
                "threads": str(duckdb_threads),
            }
        )
        self.con.execute("PRAGMA max_temp_directory_size='400GB';")
        for pragma_sql in (
            "SET TimeZone = 'UTC';",
            "SET arrow_output_version = '1.0';",
            "SET produce_arrow_string_view = false;",
            "SET arrow_output_list_view = false;",
        ):
            try:
                self.con.execute(pragma_sql)
            except duckdb.Error:
                pass
        if show_progress:
            self.con.execute("PRAGMA enable_progress_bar;")
            self.con.execute("PRAGMA enable_print_progress_bar;")

    def close(self) -> None:
        """Close the underlying DuckDB connection and clean up any owned temporary directory."""
        if self.con is not None:
            self.con.close()
            self.con = None
        if self._owned_temp_dir is not None:
            try:
                self._owned_temp_dir.cleanup()
            except OSError:
                pass
            self._owned_temp_dir = None

    def __enter__(self) -> ArrowTilesBuilder:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    @staticmethod
    def format_time(seconds: float) -> str:
        m, s = divmod(int(seconds), 60)
        h, m = divmod(m, 60)
        if h > 0:
            return f"{h}h {m}m {s}s"
        if m > 0:
            return f"{m}m {s}s"
        return f"{s}s"

    def get_engine_path(self) -> str:
        return "NATIVE_PYO3"

    @staticmethod
    def _quote_ident(ident: str) -> str:
        return '"' + str(ident).replace('"', '""') + '"'

    @staticmethod
    def _sql_str(value: str | os.PathLike[str]) -> str:
        text = str(value).replace("'", "''")
        return f"'{text}'"

    @classmethod
    def _sql_path_expr(cls, input_parquet: str | os.PathLike[str] | list[str]) -> str:
        if isinstance(input_parquet, (list, tuple)):
            if not input_parquet:
                raise ValueError("input_parquet list must not be empty")
            items = [cls._sql_str(Path(p).as_posix()) for p in input_parquet]
            return "[" + ", ".join(items) + "]"
        norm = str(input_parquet).replace("\\", "/")
        return cls._sql_str(norm)

    @staticmethod
    def _base_duckdb_type(type_str: str) -> str:
        return str(type_str).split("(")[0].strip().upper()

    def _single_pass_preflight_direct(
        self,
        input_query: str,
        x_col: str,
        y_col: str,
        id_col: str,
        retained_col_types: list[tuple[str, str]],
        categorical_columns: dict[str, list[str]],
        need_stats: bool,
    ) -> tuple[int, int, dict[str, dict[str, Any]]]:
        """Run a single SQL scan over `input_query` for row counts, id_col checks, and optional stats."""
        assert self.con is not None
        q = self._quote_ident
        q_x = f"src.{q(x_col)}"
        q_y = f"src.{q(y_col)}"
        q_id = f"src.{q(id_col)}"
        finite_pred = (
            f"{q_x} IS NOT NULL AND {q_y} IS NOT NULL "
            f"AND isfinite(CAST({q_x} AS DOUBLE)) AND isfinite(CAST({q_y} AS DOUBLE))"
        )

        aggs: list[str] = [
            "COUNT(*) AS total_in",
            f"COUNT(*) FILTER (WHERE {finite_pred}) AS valid_in",
            f"COUNT(*) FILTER (WHERE {finite_pred} AND {q_id} IS NULL) AS null_ids",
            f"COUNT(*) FILTER (WHERE {finite_pred} AND {q_id} < 0) AS neg_ids",
            f"MAX(CAST({q_id} AS UBIGINT)) FILTER (WHERE {finite_pred} AND {q_id} IS NOT NULL AND {q_id} >= 0) AS max_id",
            f"COUNT(DISTINCT {q_id}) FILTER (WHERE {finite_pred} AND {q_id} IS NOT NULL) AS distinct_ids",
        ]
        meta_plan: list[tuple[str, str]] = []

        if need_stats:
            for col_name, col_type in retained_col_types:
                qc = f"src.{q(col_name)}"
                base_type = self._base_duckdb_type(col_type)
                if col_name in categorical_columns:
                    aggs.append(f"COUNT(*) FILTER (WHERE {finite_pred} AND {qc} IS NULL)")
                    meta_plan.append((col_name, "categorical"))
                elif base_type in DUCKDB_NUMERIC_TYPES:
                    aggs.append(
                        f"MIN(CAST({qc} AS DOUBLE)) FILTER (WHERE {finite_pred} AND {qc} IS NOT NULL AND isfinite(CAST({qc} AS DOUBLE)))"
                    )
                    aggs.append(
                        f"MAX(CAST({qc} AS DOUBLE)) FILTER (WHERE {finite_pred} AND {qc} IS NOT NULL AND isfinite(CAST({qc} AS DOUBLE)))"
                    )
                    aggs.append(f"COUNT(*) FILTER (WHERE {finite_pred} AND {qc} IS NULL)")
                    meta_plan.append((col_name, "numeric"))
                elif base_type in DUCKDB_TEMPORAL_TYPES:
                    aggs.append(
                        f"MIN(epoch({qc}) * 1000.0) FILTER (WHERE {finite_pred} AND {qc} IS NOT NULL AND isfinite({qc}))"
                    )
                    aggs.append(
                        f"MAX(epoch({qc}) * 1000.0) FILTER (WHERE {finite_pred} AND {qc} IS NOT NULL AND isfinite({qc}))"
                    )
                    aggs.append(f"COUNT(*) FILTER (WHERE {finite_pred} AND {qc} IS NULL)")
                    meta_plan.append((col_name, "numeric"))

        row = self.con.execute(
            f"SELECT {', '.join(aggs)} FROM ({input_query}) AS src"
        ).fetchall()[0]

        query_total_in = int(row[0] or 0)
        query_valid_in = int(row[1] or 0)
        null_ids = int(row[2] or 0)
        neg_ids = int(row[3] or 0)
        max_id_val = int(row[4] or 0)
        distinct_ids = int(row[5] or 0)
        if null_ids > 0:
            raise ValueError(f"id_col '{id_col}' contains {null_ids} NULL value(s)")
        if neg_ids > 0:
            raise ValueError(f"id_col '{id_col}' contains {neg_ids} negative value(s)")
        if query_valid_in == 0:
            raise ValueError("Input contains 0 rows with finite (x, y) coordinates")
        if distinct_ids != query_valid_in:
            raise ValueError(
                f"id_col '{id_col}' is not unique ({distinct_ids} distinct values across {query_valid_in} valid rows)"
            )
        if max_id_val > JS_MAX_SAFE_INTEGER:
            print(
                f"[ArrowTiles] Warning: id_col '{id_col}' has values > 2^53 - 1 (max={max_id_val}); "
                f"stored losslessly as UInt64, but JavaScript consumers should inspect rowIdBigInt for exact precision.",
                flush=True,
            )

        stats: dict[str, dict[str, Any]] = {}
        idx = 6
        for col_name, kind in meta_plan:
            if kind == "categorical":
                null_count = int(row[idx] or 0)
                idx += 1
                stats[col_name] = {
                    "type": "categorical",
                    "categories": list(categorical_columns[col_name]),
                    "null_count": null_count,
                }
            else:
                raw_min, raw_max, raw_null = row[idx], row[idx + 1], row[idx + 2]
                idx += 3
                min_f = float(raw_min) if raw_min is not None and math.isfinite(float(raw_min)) else 0.0
                max_f = float(raw_max) if raw_max is not None and math.isfinite(float(raw_max)) else 0.0
                stats[col_name] = {
                    "type": "numeric",
                    "min": min_f,
                    "max": max_f,
                    "null_count": int(raw_null or 0),
                }

        return query_valid_in, (query_total_in - query_valid_in), stats

    def build(
        self,
        input_query: str,
        output_path: str | os.PathLike[str],
        sort_col: str | None = None,
        x_col: str = "x_norm",
        y_col: str = "y_norm",
        sort_dir: str = "ASC",
        max_capacity: int = DEFAULT_TILE_CAPACITY,
        max_zoom: int = DEFAULT_NOMINAL_MAX_ZOOM,
        max_tile_rows: int | None = None,
        sampling: str = "proportional",
        grid_size: int | None = None,
        seed: int = DEFAULT_RANDOM_SEED,
        id_col: str | None = None,
        allow_oversize_leaves: bool = False,
        resume: bool = False,
        repeated_rows: str = "warn",
        custom_metadata: str | None = None,
        categorical_columns: dict[str, list[str]] | None = None,
        downcast_float32_cols: set[str] | None = None,
        bounds: dict[str, float] | None = None,
        stats: dict[str, dict[str, Any]] | None = None,
        view: dict[str, Any] | None = None,
        dropped_columns: list[str] | None = None,
        pre_dropped_rows: int = 0,
        format_version: str = SPEC_VERSION,
        area: dict[str, Any] | None = None,
        _max_group_rows: int = MAX_GROUP_ROWS,
        _prevalidated_counts: tuple[int, int] | None = None,
        _source_fingerprint: Any = None,
        _pass1_only: bool = False,
        _priority_column_name: str | None = None,
        _compare_source: tuple[str, str, list[str]] | None = None,
        _region_zoom: int | None = None,
        _memory_budget: int | None = None,
    ) -> dict[str, Any]:
        """Build an archive: DuckDB streams rows into regions, then Rust builds each region.

        `repeated_rows` covers rows equal in every column of the source except the row id, whether
        or not a column is stored in the archive: "warn" reports them, "drop" keeps one of each,
        "error" stops, "keep" skips the check.

        `format_version="0.2"` (default, SPEC.md §7) stores every column separately and adds the rows
        per group of each categorical column. `area` adds counts and sums per area, in the form of
        SPEC.md §7.5 without lane numbers.
        """
        area = _area_option(area, format_version, "none")
        if area == "auto":
            raise ValueError("area='auto' is only for build_generic() and build_gaia()")
        lanes = format_version == SPEC_VERSION_LANES
        if self.con is None:
            raise RuntimeError("ArrowTilesBuilder connection is already closed")

        if resume and not self._explicit_temp_dir:
            raise ValueError("--resume requires an explicit temp_dir")

        if repeated_rows not in REPEATED_ROWS_CHOICES:
            raise ValueError(
                f"repeated_rows must be one of {REPEATED_ROWS_CHOICES}, got '{repeated_rows}'"
            )

        if id_col is None or not str(id_col).strip():
            raise ValueError(
                "ArrowTiles requires an explicit deterministic integer 'id_col' "
                "(e.g. id_col='row_id') when calling ArrowTilesBuilder.build()."
            )

        if sampling not in ("even_coverage", "proportional"):
            raise ValueError(
                f"Unsupported sampling mode '{sampling}': expected 'even_coverage' or 'proportional'"
            )

        tile_capacity = max(1, int(max_capacity))
        configured_max_tile_rows = (
            max(tile_capacity, int(max_tile_rows))
            if max_tile_rows is not None
            else max(tile_capacity, DEFAULT_MAX_TILE_ROWS)
        )
        nominal_max_zoom = int(max_zoom)
        if not (0 <= nominal_max_zoom <= 20):
            raise ValueError(f"max_zoom must be between 0 and 20, got {nominal_max_zoom}")

        if grid_size is None:
            computed_grid = math.isqrt(tile_capacity)
            eff_grid_size = max(16, min(512, computed_grid))
        else:
            eff_grid_size = int(grid_size)
            if not (16 <= eff_grid_size <= 512):
                raise ValueError(f"grid_size must be between 16 and 512, got {eff_grid_size}")
            grid_rows = eff_grid_size**2
            uses_grid = sampling == "even_coverage" and nominal_max_zoom > 0
            if uses_grid and grid_rows > configured_max_tile_rows:
                raise ValueError(
                    f"grid_size {eff_grid_size} allows up to {grid_rows:,} rows in a tile, more "
                    f"than max_tile_rows ({configured_max_tile_rows:,}). Lower grid_size, or raise "
                    f"max_tile_rows to at least {grid_rows:,}."
                )

        # Strictly validate custom_metadata upfront before Pass 1 spends compute
        normalized_custom_metadata: str | None = None
        if custom_metadata is not None and custom_metadata.strip():
            parsed_custom = parse_strict_json_object(custom_metadata, label="custom_metadata")
            reserved = RESERVED_METADATA_KEYS | (V02_METADATA_KEYS if lanes else frozenset())
            colliding_keys = sorted(reserved.intersection(parsed_custom.keys()))
            if colliding_keys:
                raise ValueError(
                    f"custom_metadata contains reserved ArrowTiles key(s): {', '.join(colliding_keys)}"
                )
            normalized_custom_metadata = json.dumps(
                parsed_custom, allow_nan=False, sort_keys=True
            )

        core = _load_core_module()

        q = self._quote_ident
        desc_rows = self.con.execute(
            f"DESCRIBE SELECT * FROM ({input_query}) AS __at_in"
        ).fetchall()
        schema_map: dict[str, str] = {str(r[0]): str(r[1]) for r in desc_rows}
        col_order: list[str] = [str(r[0]) for r in desc_rows]

        if x_col not in schema_map:
            raise ValueError(f"x_col '{x_col}' not found in input query columns: {col_order}")
        if y_col not in schema_map:
            raise ValueError(f"y_col '{y_col}' not found in input query columns: {col_order}")
        if id_col not in schema_map:
            raise ValueError(f"id_col '{id_col}' not found in input query columns: {col_order}")
        if self._base_duckdb_type(schema_map[id_col]) not in DUCKDB_INTEGER_TYPES:
            raise ValueError(
                f"id_col '{id_col}' must have an integer type, got '{schema_map[id_col]}'"
            )
        if sort_col is not None and sort_col not in schema_map:
            raise ValueError(
                f"sort_col '{sort_col}' not found in input query columns: {col_order}"
            )

        internal_xy = {x_col, y_col}
        for col in col_order:
            if col in internal_xy or col == id_col:
                continue
            if _priority_column_name is not None and col == sort_col and col == "__at_sort_src":
                continue
            if col in RESERVED_COLUMN_NAMES or col.startswith("__at_"):
                raise ValueError(
                    f"Input column '{col}' collides with reserved ArrowTiles column name"
                )

        cat_cols = dict(categorical_columns or {})
        cat_lookup_tables: dict[str, tuple[str, str]] = {}
        for idx, (cat_col, categories) in enumerate(cat_cols.items()):
            if cat_col not in schema_map:
                raise ValueError(f"Categorical column '{cat_col}' not found in input query")
            if len(categories) == 0:
                raise ValueError(f"Categorical column '{cat_col}' must have at least 1 category")
            if len(categories) > MAX_CATEGORIES_CAP:
                raise ValueError(
                    f"Categorical column '{cat_col}' has {len(categories)} categories "
                    f"(max supported is {MAX_CATEGORIES_CAP})"
                )
            code_sql_type = "UTINYINT" if len(categories) <= 256 else "USMALLINT"
            pa_code_type = pa.uint8() if len(categories) <= 256 else pa.uint16()
            tbl_name = f"__at_cat_lookup_{idx}"
            lookup_arrow = pa.table(
                {
                    "label": pa.array([str(v) for v in categories], type=pa.string()),
                    "code": pa.array(list(range(len(categories))), type=pa_code_type),
                }
            )
            self.con.execute(f"DROP TABLE IF EXISTS {q(tbl_name)}")
            self.con.register("__at_tmp_cat_arrow", lookup_arrow)
            self.con.execute(
                f"CREATE TEMP TABLE {q(tbl_name)} AS "
                f"SELECT label, CAST(code AS {code_sql_type}) AS code FROM __at_tmp_cat_arrow"
            )
            self.con.unregister("__at_tmp_cat_arrow")
            cat_lookup_tables[cat_col] = (tbl_name, code_sql_type)

        q_x = q(x_col)
        q_y = q(y_col)
        q_id = q(id_col)

        sort_dir_clean = "DESC" if str(sort_dir).upper() == "DESC" else "ASC"
        if sort_col is not None:
            q_sort_src = f"src.{q(sort_col)}"
            if self._base_duckdb_type(schema_map[sort_col]) in DUCKDB_NUMERIC_TYPES:
                sort_key_expr = (
                    f"CASE WHEN {q_sort_src} IS NULL OR isnan(CAST({q_sort_src} AS DOUBLE)) "
                    f"THEN NULL ELSE {q_sort_src} END"
                )
            else:
                sort_key_expr = q_sort_src
            priority_meta: dict[str, Any] = {
                "kind": "column",
                "column": str(_priority_column_name) if _priority_column_name is not None else sort_col,
                "order": sort_dir_clean.lower(),
            }
            descending = sort_dir_clean == "DESC"
        else:
            sort_key_expr = _duckdb_splitmix64_sql(f"src.{q_id}", int(seed))
            priority_meta = {"kind": "random", "seed": int(seed)}
            descending = False

        source_col_types_for_stats: list[tuple[str, str]] = [
            (col, schema_map[col])
            for col in col_order
            if col != id_col and col not in internal_xy and not col.startswith("__at_")
        ]
        if lanes:  # Before the statistics, which are slow for very wide tables
            _check_lane_count(2 + len(source_col_types_for_stats))

        finite_pred = (
            f"src.{q_x} IS NOT NULL AND src.{q_y} IS NOT NULL "
            f"AND isfinite(CAST(src.{q_x} AS DOUBLE)) AND isfinite(CAST(src.{q_y} AS DOUBLE))"
        )

        # Single-pass preflight ONLY when not already computed by build_generic / build_gaia
        if _prevalidated_counts is not None and stats is not None:
            _valid_in, total_dropped_rows = int(_prevalidated_counts[0]), int(_prevalidated_counts[1])
            computed_stats = stats
        else:
            _valid_in, query_dropped, direct_stats = self._single_pass_preflight_direct(
                input_query=input_query,
                x_col=x_col,
                y_col=y_col,
                id_col=id_col,
                retained_col_types=source_col_types_for_stats,
                categorical_columns=cat_cols,
                need_stats=(stats is None),
            )
            total_dropped_rows = int(pre_dropped_rows) + query_dropped
            computed_stats = stats if stats is not None else direct_stats

        downcast_f32_set: set[str] = set()
        if downcast_float32_cols:
            for cand in downcast_float32_cols:
                if (
                    cand in schema_map
                    and cand not in cat_lookup_tables
                    and self._base_duckdb_type(schema_map[cand]) == "DOUBLE"
                ):
                    if (
                        stats is None
                        and cand in computed_stats
                        and computed_stats[cand].get("type") == "numeric"
                    ):
                        c_min_v = float(computed_stats[cand]["min"])
                        c_max_v = float(computed_stats[cand]["max"])
                        ok_f32, reason = _should_downcast_double(c_min_v, c_max_v)
                        if ok_f32:
                            downcast_f32_set.add(cand)
                            computed_stats[cand]["min"] = _round_f32(c_min_v)
                            computed_stats[cand]["max"] = _round_f32(c_max_v)
                        else:
                            print(
                                f"[ArrowTiles] Retaining Float64 for column '{cand}' ({reason}).",
                                flush=True,
                            )
                    else:
                        downcast_f32_set.add(cand)

        select_exprs: list[str] = [f"CAST(src.{q_id} AS UBIGINT) AS \"row_id\""]
        join_clauses: list[str] = []
        retained_col_types: list[tuple[str, str]] = []

        for join_idx, col in enumerate(col_order):
            if col == id_col or col in internal_xy or col.startswith("__at_"):
                continue
            qc = q(col)
            if col in cat_lookup_tables:
                tbl_name, code_sql_type = cat_lookup_tables[col]
                alias = f"__at_cj_{join_idx}"
                join_clauses.append(
                    f"LEFT JOIN {q(tbl_name)} AS {alias} ON CAST(src.{qc} AS VARCHAR) = {alias}.label"
                )
                select_exprs.append(f"{alias}.code AS {qc}")
                retained_col_types.append((col, code_sql_type))
            elif col in downcast_f32_set:
                select_exprs.append(f"CAST(src.{qc} AS FLOAT) AS {qc}")
                retained_col_types.append((col, "FLOAT"))
            else:
                select_exprs.append(f"src.{qc} AS {qc}")
                retained_col_types.append((col, schema_map[col]))

        group_cols: list[str] = []
        if lanes:
            stats_type = {c: s.get("type") for c, s in computed_stats.items()}
            group_cols = [c for c in cat_cols if stats_type.get(c) == "categorical"]
            if area is not None:
                numbers = {
                    c
                    for c, t in retained_col_types
                    if c not in cat_cols and self._base_duckdb_type(t) in _SUMMABLE_TYPES
                }
                area = _check_area(area, numbers, computed_stats, _valid_in)
            grids = area["grids"] if area is not None else []
            lane_count = 2 + len(retained_col_types) + len(group_cols)
            _check_lane_count(lane_count + sum(1 + len(g["sums"]) for g in grids))

        select_exprs.append(f"CAST(src.{q_x} AS DOUBLE) AS \"__at_x_norm\"")
        select_exprs.append(f"CAST(src.{q_y} AS DOUBLE) AS \"__at_y_norm\"")
        select_exprs.append(f"{sort_key_expr} AS \"__at_sort_key\"")

        valid_projected_sql = f"""
            SELECT {', '.join(select_exprs)}
            FROM ({input_query}) AS src
            {' '.join(join_clauses)}
            WHERE {finite_pred}
        """

        bounds_meta = bounds or {
            "min_x": 0.0,
            "max_x": 1.0,
            "min_y": 0.0,
            "max_y": 1.0,
        }
        for bk in ("min_x", "max_x", "min_y", "max_y"):
            if bk not in bounds_meta or not math.isfinite(float(bounds_meta[bk])):
                raise ValueError(f"bounds['{bk}'] must be a finite float")

        dropped_cols_list = [str(c) for c in (dropped_columns or [])]

        # What the tiles do not store exactly, for telling repeated rows from look-alikes.
        # Maps are compared here too, because the engine cannot compare them.
        from_sql, source_id, compare_cols = _compare_source or (
            f"({input_query}) AS src",
            f"src.{q_id}",
            [x_col, y_col, *sorted(downcast_f32_set)],
        )
        compare_cols = [*compare_cols, *(c for c, t in retained_col_types if "MAP(" in t)]
        compare_source = (from_sql, source_id, compare_cols)

        from arrowtiles import __version__  # Set only once the package has loaded this module

        # Compute full SHA-256 build fingerprint for --resume safety
        fingerprint_payload = {
            "arrowtiles": __version__,
            "source": _source_fingerprint if _source_fingerprint is not None else {"query": input_query},
            "nominal_max_zoom": int(nominal_max_zoom),
            "tile_capacity": int(tile_capacity),
            "configured_max_tile_rows": int(configured_max_tile_rows),
            "sampling": sampling,
            "grid_size": int(eff_grid_size),
            "priority": priority_meta,
            "id_col": id_col,
            "retained_columns": [[c, t] for c, t in retained_col_types],
            "categorical_columns": cat_cols,
            "dropped_columns": dropped_cols_list,
            "allow_oversize_leaves": bool(allow_oversize_leaves),
        }
        manifest_fingerprint = hashlib.sha256(
            json.dumps(fingerprint_payload, sort_keys=True, allow_nan=False).encode("utf-8")
        ).hexdigest()

        t_global = time.time()
        output_path_str = str(output_path)
        work_dir = os.path.join(self.temp_dir, _WORK_DIR_NAME)
        manifest_path = os.path.join(work_dir, "manifest.json")
        memory_budget = _memory_budget
        if memory_budget is None:
            limit = self.con.execute("SELECT current_setting('memory_limit')").fetchall()[0][0]
            memory_budget = int(_parse_memory(str(limit)) * 0.6)

        # ==========================================
        # PASS 1: stream rows into quadtree regions on disk, in any order
        # ==========================================
        regions: list[tuple[int, int, int]] | None = None
        if resume:
            regions, resumed_dropped = _load_regions(manifest_path, manifest_fingerprint)
            if regions is None and os.path.isfile(manifest_path):
                print(
                    "[ArrowTiles] --resume manifest fingerprint mismatch or incomplete regions; "
                    "discarding them and re-running Pass 1.",
                    flush=True,
                )
            elif regions is not None:
                total_dropped_rows = resumed_dropped
        resumed_pass1 = regions is not None

        if regions is None:
            _clear_work_dir(work_dir)
            os.makedirs(work_dir, exist_ok=True)

            region_zoom = _region_zoom
            if region_zoom is None:
                region_zoom = 0
                while region_zoom < 4 and _valid_in > REGION_TARGET_ROWS * 4**region_zoom:
                    region_zoom += 1

            reader = self.con.sql(valid_projected_sql).to_arrow_reader(batch_size=100_000)
            c_stream = pc.ffi.new("struct ArrowArrayStream*")
            ptr = int(pc.ffi.cast("uintptr_t", c_stream))
            reader._export_to_c(ptr)
            regions = core.scatter_regions(
                ptr,
                work_dir,
                int(region_zoom),
                max(1, memory_budget // 3),
                "__at_x_norm",
                "__at_y_norm",
                self.rayon_threads,
            )
            del reader

            manifest_payload = {
                "format": _MANIFEST_FORMAT,
                "fingerprint": manifest_fingerprint,
                "dropped_rows": int(total_dropped_rows),
                "regions": [list(r) for r in regions],
                "files": {
                    name: os.path.getsize(os.path.join(work_dir, name))
                    for name in sorted(os.listdir(work_dir))
                    if name.startswith("region_")
                },
            }
            manifest_tmp = f"{manifest_path}.tmp"
            with open(manifest_tmp, "w", encoding="utf-8") as mf:
                json.dump(manifest_payload, mf, allow_nan=False, sort_keys=True)
            os.replace(manifest_tmp, manifest_path)

        if _pass1_only:
            for tbl_name, _ in cat_lookup_tables.values():
                self.con.execute(f"DROP TABLE IF EXISTS {q(tbl_name)}")
            return {
                "output_path": output_path_str,
                "total_rows": sum(r[2] for r in regions),
                "dropped_rows": int(total_dropped_rows),
                "dropped_columns": dropped_cols_list,
                "resumed_pass1": resumed_pass1,
                "pass1_only": True,
                "fingerprint": manifest_fingerprint,
                "elapsed_seconds": time.time() - t_global,
            }

        # ==========================================
        # PASS 2: build each region on its own, then copy the tiles into the archive in order
        # ==========================================
        t_pass2_start = time.time()
        pass1_seconds = t_pass2_start - t_global
        if self.show_progress:
            print(f"[ArrowTiles] Building tiles from {len(regions)} region(s)...", flush=True)
        tiles = core.pack_regions(
            work_dir,
            regions,
            sampling,
            int(nominal_max_zoom),
            int(tile_capacity),
            int(configured_max_tile_rows),
            int(eff_grid_size),
            bool(allow_oversize_leaves),
            descending,
            repeated_rows,
            lambda rows, answer: _find_repeats(self.con, compare_source, rows, answer),
            memory_budget,
            not self._explicit_temp_dir,  # A resume needs the region files
            self.total_threads,
            (
                json.dumps(area, allow_nan=False) if area is not None else None,
                group_cols,
                int(_max_group_rows),
                priority_meta.get("column"),
            )
            if lanes
            else None,
        )
        if tiles.repeated_rows:
            if repeated_rows == "drop":
                total_dropped_rows += tiles.repeated_rows
                for col, n in tiles.dropped_nulls.items():
                    if "null_count" in computed_stats.get(col, {}):
                        computed_stats[col]["null_count"] -= n
                note = "Dropped"
            else:
                note = "Warning: found"
            print(
                f"[ArrowTiles] {note} {tiles.repeated_rows:,} repeated row(s): same position and "
                f"same values as another row in every column of the source."
                + ("" if repeated_rows == "drop" else ' Use --repeated-rows drop to keep one of each.'),
                flush=True,
            )

        effective_max_tile_rows = (
            max(configured_max_tile_rows, int(tiles.max_rows_deepest))
            if allow_oversize_leaves
            else configured_max_tile_rows
        )

        spec_metadata: dict[str, Any] = {
            "format": SPEC_FORMAT,
            "version": format_version,
            "tiling": SPEC_TILING,
            "bounds": {
                "min_x": float(bounds_meta["min_x"]),
                "max_x": float(bounds_meta["max_x"]),
                "min_y": float(bounds_meta["min_y"]),
                "max_y": float(bounds_meta["max_y"]),
            },
            "priority": priority_meta,
            "sampling": sampling,
            "grid_size": int(eff_grid_size),
            "nominal_max_zoom": int(nominal_max_zoom),
            "tile_capacity": int(tile_capacity),
            "max_tile_rows": int(effective_max_tile_rows),
            "total_rows": int(tiles.total_rows),
            "dropped_rows": int(total_dropped_rows),
            "dropped_columns": dropped_cols_list,
            "stats": computed_stats,
        }
        if view:
            spec_metadata["view"] = view
        if lanes:
            v02_metadata = json.loads(tiles.v02_metadata)
            counts = v02_metadata.pop("counts")
            if left_out := [c for c in group_cols if c not in v02_metadata.get("groups", {})]:
                print(
                    f"[ArrowTiles] Warning: no rows per group and tile for {', '.join(map(repr, left_out))}: too many "
                    f"groups for this many tiles. The counts for the whole table are stored.",
                    flush=True,
                )
            spec_metadata |= {"required_features": ["lanes"], **v02_metadata}
            spec_metadata["stats"] = {
                c: s if c not in counts else {**s, "counts": counts[c] + [0] * (len(s["categories"]) - len(counts[c]))}
                for c, s in computed_stats.items()
            }

        spec_metadata_json = json.dumps(spec_metadata, allow_nan=False, sort_keys=True)

        in_schema = (
            self.con.sql(f"SELECT * FROM ({valid_projected_sql}) LIMIT 0").to_arrow_table().schema
        )
        stored = [f for f in in_schema if not f.name.startswith("__at_")]  # row_id is the first
        places = [("x_u16", pa.uint16()), ("y_u16", pa.uint16()), ("z", pa.uint8())]
        tile_schema = pa.schema([stored[0], *places, *stored[1:]])
        dummy_reader = pa.RecordBatchReader.from_batches(tile_schema, [])

        c_schema_stream = pc.ffi.new("struct ArrowArrayStream*")
        ptr_schema = int(pc.ffi.cast("uintptr_t", c_schema_stream))
        dummy_reader._export_to_c(ptr_schema)

        packer = core.ArrowTilesPacker(
            output_path_str,
            ptr_schema,
            500_000,
            int(tiles.max_zoom),
            int(effective_max_tile_rows),
            spec_metadata_json,
            normalized_custom_metadata,
            self.rayon_threads,
        )

        packer.append_tiles(tiles)
        (
            packed_rows,
            observed_max_rows,
            max_compressed_bytes,
            overview_z0_2_bytes,
        ) = packer.finalize()

        expected_rows = sum(r[2] for r in regions)
        if repeated_rows == "drop":
            expected_rows -= tiles.repeated_rows
        if int(packed_rows) != expected_rows:
            raise RuntimeError(f"Packed {packed_rows} rows, expected {expected_rows}")

        # In v0.2 a viewer downloads only the columns it draws
        if int(overview_z0_2_bytes) > OVERVIEW_Z0_2_WARN_BYTES and not lanes:
            ov_mib = int(overview_z0_2_bytes) / (1024.0 * 1024.0)
            print(
                f"[ArrowTiles] Warning: Z=0..2 overview tiles total {ov_mib:.2f} MiB "
                f"(> 10.0 MiB). On wide tables, pass --columns (or columns=[...]) to retain "
                f"only active visual columns for faster initial streaming.",
                flush=True,
            )

        for tbl_name, _ in cat_lookup_tables.values():
            self.con.execute(f"DROP TABLE IF EXISTS {q(tbl_name)}")

        try:
            _clear_work_dir(work_dir)
        except OSError:
            pass

        t_done = time.time()
        return {
            "output_path": output_path_str,
            "total_rows": int(packed_rows),
            "dropped_rows": int(total_dropped_rows),
            "dropped_columns": dropped_cols_list,
            "actual_max_zoom": int(tiles.max_zoom),
            "observed_max_tile_rows": int(observed_max_rows),
            "max_compressed_tile_bytes": int(max_compressed_bytes),
            "overview_z0_2_bytes": int(overview_z0_2_bytes),
            "repeated_rows": int(tiles.repeated_rows),
            "resumed_pass1": resumed_pass1,
            "fingerprint": manifest_fingerprint,
            "pass1_seconds": round(pass1_seconds, 3),
            "pass2_seconds": round(t_done - t_pass2_start, 3),
            "elapsed_seconds": t_done - t_global,
        }


def _load_regions(
    manifest_path: str, fingerprint: str
) -> tuple[list[tuple[int, int, int]] | None, int]:
    """Return the regions of an earlier Pass 1, or None if they are missing or do not match."""
    try:
        with open(manifest_path, "r", encoding="utf-8") as mf:
            manifest = json.load(mf)
        if manifest["format"] != _MANIFEST_FORMAT or manifest["fingerprint"] != fingerprint:
            return None, 0
        for name, size in manifest["files"].items():
            if os.path.getsize(os.path.join(os.path.dirname(manifest_path), name)) != size:
                return None, 0
        return [(int(z), int(h), int(n)) for z, h, n in manifest["regions"]], int(
            manifest["dropped_rows"]
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None, 0


def _prepare_parquet_files_and_offsets(
    con: duckdb.DuckDBPyConnection,
    input_parquet: str | os.PathLike[str] | list[str],
    row_limit: int | None = None,
) -> tuple[list[str], int, str]:
    """Resolve Parquet files deterministically, sort lexicographically, and register base offsets."""
    src_expr = ArrowTilesBuilder._sql_path_expr(input_parquet)
    meta_rows = con.execute(
        f"SELECT file_name, CAST(num_rows AS BIGINT) FROM parquet_file_metadata({src_expr})"
    ).fetchall()
    if not meta_rows:
        raise ValueError(f"No Parquet files matched '{input_parquet}'")

    normalized_files: list[tuple[str, int]] = []
    for raw_name, nrows in meta_rows:
        posix_path = Path(str(raw_name)).resolve().as_posix()
        normalized_files.append((posix_path, int(nrows or 0)))
    normalized_files.sort(key=lambda item: item[0])

    sorted_paths: list[str] = []
    offset_paths: list[str] = []
    base_offsets: list[int] = []
    running_offset = 0
    for posix_path, nrows in normalized_files:
        if row_limit is not None and running_offset >= row_limit:
            break
        sorted_paths.append(posix_path)
        offset_paths.append(posix_path)
        base_offsets.append(running_offset)
        running_offset += nrows

    total_input_rows = min(running_offset, row_limit) if row_limit is not None else running_offset

    offsets_table = pa.table(
        {
            "file_path": pa.array(offset_paths, type=pa.string()),
            "base_offset": pa.array(base_offsets, type=pa.uint64()),
        }
    )
    con.execute('DROP TABLE IF EXISTS "__at_file_offsets"')
    con.register("__at_tmp_offsets", offsets_table)
    con.execute('CREATE TEMP TABLE "__at_file_offsets" AS SELECT * FROM __at_tmp_offsets')
    con.unregister("__at_tmp_offsets")

    files_sql = ArrowTilesBuilder._sql_path_expr(sorted_paths)
    return sorted_paths, total_input_rows, files_sql


def build_generic(
    input_parquet: str | os.PathLike[str] | list[str],
    output_path: str | os.PathLike[str],
    x_col: str,
    y_col: str,
    sort_col: str | None = None,
    sort_dir: str = "ASC",
    id_col: str | None = None,
    columns: list[str] | None = None,
    categorical_cols: list[str] | None = None,
    keep_source_xy: bool = False,
    keep_float64: bool = False,
    max_capacity: int = DEFAULT_TILE_CAPACITY,
    max_zoom: int = DEFAULT_NOMINAL_MAX_ZOOM,
    max_tile_rows: int | None = None,
    sampling: str = "proportional",
    grid_size: int | None = None,
    seed: int = DEFAULT_RANDOM_SEED,
    max_categories: int = DEFAULT_AUTO_MAX_CATEGORIES,
    allow_oversize_leaves: bool = False,
    row_limit: int | None = None,
    resume: bool = False,
    repeated_rows: str = "warn",
    memory_limit: str = "40GB",
    temp_dir: str | os.PathLike[str] | None = None,
    threads: int | None = None,
    custom_config: str | None = None,
    show_progress: bool = True,
    format_version: str = SPEC_VERSION,
    area: str | dict[str, Any] | None = None,
    _pass1_only: bool = False,
) -> dict[str, Any]:
    """Build a spec-compliant .arrowtiles archive from Parquet file(s) or glob.

    `format_version="0.2"` (default, SPEC.md §7) stores every column separately and adds the rows per
    group. `area` then adds counts and sums of the rows below each tile: "auto" (default: the row
    count, and the sums of up to 8 number columns, the default colour column first), "none", or your
    own sums in the form of SPEC.md §7.5 without lane numbers.
    """
    area = _area_option(area, format_version, "auto")
    if not (1 <= int(max_categories) <= MAX_CATEGORIES_CAP):
        raise ValueError(f"max_categories must be in 1..{MAX_CATEGORIES_CAP}, got {max_categories}")
    if resume and temp_dir is None:
        raise ValueError("--resume requires an explicit temp_dir")

    with ArrowTilesBuilder(
        memory_limit=memory_limit,
        temp_dir=temp_dir,
        threads=threads,
        show_progress=show_progress,
    ) as builder:
        assert builder.con is not None
        con = builder.con
        q = ArrowTilesBuilder._quote_ident

        sorted_paths, _meta_rows, files_sql = _prepare_parquet_files_and_offsets(
            con, input_parquet, row_limit=row_limit
        )
        source_fp = {
            "files": _compute_files_fingerprint(sorted_paths),
            "row_limit": int(row_limit) if row_limit is not None else None,
            "x_col": x_col,
            "y_col": y_col,
            "keep_source_xy": bool(keep_source_xy),
            "keep_float64": bool(keep_float64),
            "max_categories": int(max_categories),
            "categorical_cols": sorted(categorical_cols) if categorical_cols else [],
        }

        schema_rows = con.execute(
            f"DESCRIBE SELECT * FROM read_parquet({files_sql})"
        ).fetchall()
        all_cols = [str(r[0]) for r in schema_rows]
        col_type_map = {str(r[0]): str(r[1]) for r in schema_rows}

        if x_col not in col_type_map:
            raise ValueError(f"x_col '{x_col}' not found in Parquet columns: {all_cols}")
        if y_col not in col_type_map:
            raise ValueError(f"y_col '{y_col}' not found in Parquet columns: {all_cols}")
        if sort_col is not None and sort_col not in col_type_map:
            raise ValueError(f"sort_col '{sort_col}' not found in Parquet columns: {all_cols}")
        if id_col is not None and id_col not in col_type_map:
            raise ValueError(f"id_col '{id_col}' not found in Parquet columns: {all_cols}")

        explicit_cat_set = set(categorical_cols or [])
        missing_cats = [c for c in explicit_cat_set if c not in col_type_map]
        if missing_cats:
            raise ValueError(f"categorical_cols not found in Parquet schema: {sorted(missing_cats)}")

        explicit_cols_set: set[str] | None = None
        if columns is not None:
            missing_req = [c for c in columns if c not in col_type_map]
            if missing_req:
                raise ValueError(f"Requested column(s) not found in Parquet schema: {missing_req}")
            explicit_cols_set = set(columns)
            payload_cols = [c for c in dict.fromkeys(columns) if c != id_col]
        else:
            payload_cols = [
                c
                for c in all_cols
                if c != id_col and (keep_source_xy or c not in (x_col, y_col))
            ]

        if keep_source_xy:
            for c in (x_col, y_col):
                if c != id_col and c not in payload_cols:
                    payload_cols.append(c)
        else:
            payload_cols = [c for c in payload_cols if c not in (x_col, y_col)]

        pre_dropped_columns: list[str] = []
        if columns is None:
            protected_index_cols = {x_col, y_col, id_col, sort_col} | explicit_cat_set
            filtered_payload: list[str] = []
            for c in payload_cols:
                if PANDAS_INDEX_COL_RE.match(c) and c not in protected_index_cols:
                    pre_dropped_columns.append(c)
                    print(
                        f"[ArrowTiles] Dropping pandas index column '{c}'; "
                        f"pass --columns to retain.",
                        flush=True,
                    )
                else:
                    filtered_payload.append(c)
            payload_cols = filtered_payload

        for c in payload_cols:
            if c in RESERVED_COLUMN_NAMES or c.startswith("__at_"):
                raise ValueError(
                    f"Input column '{c}' collides with reserved ArrowTiles column name"
                )

        needed_src_cols = list(
            dict.fromkeys(
                [
                    *payload_cols,
                    x_col,
                    y_col,
                    *([id_col] if id_col else []),
                    *([sort_col] if sort_col else []),
                ]
            )
        )
        src_proj = ", ".join(f"src.{q(c)}" for c in needed_src_cols)
        if id_col is not None:
            row_id_expr = f"src.{q(id_col)} AS \"__at_row_id\""
            join_offsets_sql = ""
            read_pq_sql = f"read_parquet({files_sql})"
            limit_clause = (
                f'ORDER BY "__at_row_id" ASC LIMIT {int(row_limit)}'
                if row_limit is not None
                else ""
            )
        else:
            row_id_expr = f'{_FILE_ROW_ID} AS "__at_row_id"'
            join_offsets_sql = _JOIN_FILE_OFFSETS
            read_pq_sql = f"read_parquet({files_sql}, filename=true, file_row_number=true)"
            limit_clause = (
                f"WHERE (off.base_offset + src.file_row_number) < {int(row_limit)}"
                if row_limit is not None
                else ""
            )
        raw_source_sql = f"""
            SELECT {row_id_expr}, {src_proj}
            FROM {read_pq_sql} AS src
            {join_offsets_sql}
            {limit_clause}
        """

        q_x = q(x_col)
        q_y = q(y_col)
        finite_xy = (
            f"{q_x} IS NOT NULL AND {q_y} IS NOT NULL "
            f"AND isfinite(CAST({q_x} AS DOUBLE)) AND isfinite(CAST({q_y} AS DOUBLE))"
        )

        # Single-pass aggregation over raw_source_sql: counts, id_col uniqueness, bounds, numeric/temporal stats, string/explicit-cat distincts
        numeric_payload = [
            c
            for c in payload_cols
            if c not in explicit_cat_set
            and ArrowTilesBuilder._base_duckdb_type(col_type_map[c]) in DUCKDB_NUMERIC_TYPES
        ]
        temporal_payload = [
            c
            for c in payload_cols
            if c not in explicit_cat_set
            and ArrowTilesBuilder._base_duckdb_type(col_type_map[c]) in DUCKDB_TEMPORAL_TYPES
        ]
        string_payload = [
            c
            for c in payload_cols
            if c in explicit_cat_set
            or ArrowTilesBuilder._base_duckdb_type(col_type_map[c]) in ("VARCHAR", "STRING", "TEXT")
        ]
        if format_version == SPEC_VERSION_LANES:  # Text columns may still be dropped
            _check_lane_count(2 + len(payload_cols) - len(string_payload))

        agg_items = [
            "COUNT(*) AS input_rows",
            f"COUNT(*) FILTER (WHERE {finite_xy}) AS valid_rows",
            f"MIN(CAST({q_x} AS DOUBLE)) FILTER (WHERE {finite_xy}) AS min_x",
            f"MAX(CAST({q_x} AS DOUBLE)) FILTER (WHERE {finite_xy}) AS max_x",
            f"MIN(CAST({q_y} AS DOUBLE)) FILTER (WHERE {finite_xy}) AS min_y",
            f"MAX(CAST({q_y} AS DOUBLE)) FILTER (WHERE {finite_xy}) AS max_y",
        ]
        if id_col is not None:
            agg_items.extend(
                [
                    'COUNT("__at_row_id") AS id_non_null',
                    'COUNT(DISTINCT "__at_row_id") AS id_distinct',
                    'COUNT(*) FILTER (WHERE "__at_row_id" < 0) AS id_neg',
                    'MAX(CAST("__at_row_id" AS UBIGINT)) FILTER (WHERE "__at_row_id" IS NOT NULL AND "__at_row_id" >= 0) AS id_max',
                ]
            )
        for col in numeric_payload:
            qc = q(col)
            agg_items.append(
                f"MIN(CAST({qc} AS DOUBLE)) FILTER (WHERE {finite_xy} AND {qc} IS NOT NULL AND isfinite(CAST({qc} AS DOUBLE)))"
            )
            agg_items.append(
                f"MAX(CAST({qc} AS DOUBLE)) FILTER (WHERE {finite_xy} AND {qc} IS NOT NULL AND isfinite(CAST({qc} AS DOUBLE)))"
            )
            agg_items.append(
                f"COUNT(*) FILTER (WHERE {finite_xy} AND {qc} IS NULL)"
            )
        for col in temporal_payload:
            qc = q(col)
            agg_items.append(
                f"MIN(epoch({qc}) * 1000.0) FILTER (WHERE {finite_xy} AND {qc} IS NOT NULL AND isfinite({qc}))"
            )
            agg_items.append(
                f"MAX(epoch({qc}) * 1000.0) FILTER (WHERE {finite_xy} AND {qc} IS NOT NULL AND isfinite({qc}))"
            )
            agg_items.append(
                f"COUNT(*) FILTER (WHERE {finite_xy} AND {qc} IS NULL)"
            )
        for col in string_payload:
            qc = q(col)
            agg_items.append(
                f"COUNT(DISTINCT CAST({qc} AS VARCHAR)) FILTER (WHERE {finite_xy} AND {qc} IS NOT NULL)"
            )
            agg_items.append(
                f"COUNT(*) FILTER (WHERE {finite_xy} AND {qc} IS NULL)"
            )

        agg_row = con.execute(
            f"SELECT {', '.join(agg_items)} FROM ({raw_source_sql}) AS raw_src"
        ).fetchall()[0]

        input_rows = int(agg_row[0] or 0)
        valid_rows = int(agg_row[1] or 0)
        cursor = 6
        if id_col is not None:
            id_non_null = int(agg_row[cursor] or 0)
            id_distinct = int(agg_row[cursor + 1] or 0)
            id_neg = int(agg_row[cursor + 2] or 0)
            id_max = int(agg_row[cursor + 3] or 0)
            cursor += 4
            if id_non_null != input_rows:
                raise ValueError(f"id_col '{id_col}' contains NULL values")
            if id_neg > 0:
                raise ValueError(f"id_col '{id_col}' contains negative values")
            if id_distinct != input_rows:
                raise ValueError(
                    f"id_col '{id_col}' is not unique ({id_distinct} distinct values across {input_rows} rows)"
                )
            if id_max > JS_MAX_SAFE_INTEGER:
                print(
                    f"[ArrowTiles] Warning: id_col '{id_col}' has values > 2^53 - 1 (max={id_max}); "
                    f"stored losslessly as UInt64, but JavaScript consumers should inspect rowIdBigInt for exact precision.",
                    flush=True,
                )

        if valid_rows == 0:
            raise ValueError("Input Parquet contains 0 rows with finite (x, y) coordinates")
        dropped_rows = input_rows - valid_rows

        min_x = float(agg_row[2])
        max_x = float(agg_row[3])
        min_y = float(agg_row[4])
        max_y = float(agg_row[5])
        span_x = (max_x - min_x) if (max_x - min_x) != 0.0 else 1.0
        span_y = (max_y - min_y) if (max_y - min_y) != 0.0 else 1.0

        bounds_dict = {
            "min_x": min_x,
            "max_x": max_x,
            "min_y": min_y,
            "max_y": max_y,
        }

        stats_dict: dict[str, dict[str, Any]] = {}
        downcast_float32_cols: set[str] = set()
        for col in numeric_payload:
            rmin, rmax, rnull = agg_row[cursor], agg_row[cursor + 1], agg_row[cursor + 2]
            cursor += 3
            base_t = ArrowTilesBuilder._base_duckdb_type(col_type_map[col])
            has_min = rmin is not None and math.isfinite(float(rmin))
            has_max = rmax is not None and math.isfinite(float(rmax))
            min_f = float(rmin) if has_min else 0.0
            max_f = float(rmax) if has_max else 0.0

            can_downcast = (
                not keep_float64
                and base_t == "DOUBLE"
                and not (keep_source_xy and col in (x_col, y_col))
            )
            if can_downcast:
                ok_f32, reason = _should_downcast_double(
                    min_f, max_f, has_min=has_min, has_max=has_max
                )
                if ok_f32:
                    downcast_float32_cols.add(col)
                    if has_min:
                        min_f = _round_f32(min_f)
                    if has_max:
                        max_f = _round_f32(max_f)
                else:
                    print(
                        f"[ArrowTiles] Retaining Float64 for column '{col}' ({reason}).",
                        flush=True,
                    )

            stats_dict[col] = {
                "type": "numeric",
                "min": 0.0 if min_f == 0.0 else min_f,
                "max": 0.0 if max_f == 0.0 else max_f,
                "null_count": int(rnull or 0),
            }

        for col in temporal_payload:
            rmin, rmax, rnull = agg_row[cursor], agg_row[cursor + 1], agg_row[cursor + 2]
            cursor += 3
            has_min = rmin is not None and math.isfinite(float(rmin))
            has_max = rmax is not None and math.isfinite(float(rmax))
            min_f = float(rmin) if has_min else 0.0
            max_f = float(rmax) if has_max else 0.0
            stats_dict[col] = {
                "type": "numeric",
                "min": 0.0 if min_f == 0.0 else min_f,
                "max": 0.0 if max_f == 0.0 else max_f,
                "null_count": int(rnull or 0),
            }

        categorical_columns: dict[str, list[str]] = {}
        dropped_columns: list[str] = list(pre_dropped_columns)
        for col in string_payload:
            dist_cnt = int(agg_row[cursor] or 0)
            null_cnt = int(agg_row[cursor + 1] or 0)
            cursor += 2
            if 0 < dist_cnt <= int(max_categories):
                qc = q(col)
                dist_rows = con.execute(
                    f"""
                    SELECT CAST({qc} AS VARCHAR) AS lbl
                    FROM ({raw_source_sql}) AS raw_src
                    WHERE {finite_xy} AND {qc} IS NOT NULL
                    GROUP BY lbl
                    ORDER BY MIN({qc}) ASC, lbl ASC
                    """
                ).fetchall()
                vals = [str(v[0]) for v in dist_rows]
                categorical_columns[col] = vals
                stats_dict[col] = {
                    "type": "categorical",
                    "categories": vals,
                    "null_count": null_cnt,
                }
            elif dist_cnt > int(max_categories):
                # D7a: drop unrequested high-cardinality free-text columns by default unless named in columns=
                explicitly_requested = (
                    explicit_cols_set is not None and col in explicit_cols_set
                )
                if not explicitly_requested:
                    payload_cols = [c for c in payload_cols if c != col]
                    dropped_columns.append(col)
                    print(
                        f"[ArrowTiles] Dropping high-cardinality string column '{col}' "
                        f"({dist_cnt:,} distinct values > max_categories={max_categories}); "
                        f"pass --columns to retain.",
                        flush=True,
                    )

        default_visual_field = (
            sort_col
            if (sort_col is not None and sort_col in payload_cols)
            else (
                numeric_payload[0]
                if numeric_payload
                else (
                    temporal_payload[0]
                    if temporal_payload
                    else (payload_cols[0] if payload_cols else "x_u16")
                )
            )
        )
        field_stats = stats_dict.get(default_visual_field, {})
        c_min = float(field_stats.get("min", 0.0))
        c_max = float(field_stats.get("max", 100.0))

        view_dict: dict[str, Any] = {
            "mode": "Chart Mode",
            "colorField": default_visual_field,
            "colorMin": c_min,
            "colorMax": c_max,
            "sizeField": default_visual_field,
            "sizeMin": c_min,
            "sizeMax": c_max,
            "colorScale": "viridis",
            "preserveAspect": True,
        }

        extra_custom_json: str | None = None
        if custom_config is not None and custom_config.strip():
            parsed_cfg = parse_strict_json_object(custom_config, label="custom_config")
            colliding = sorted(RESERVED_METADATA_KEYS.intersection(parsed_cfg.keys()))
            if colliding:
                raise ValueError(
                    f"custom_config contains reserved ArrowTiles key(s): {', '.join(colliding)}"
                )
            for vk in (
                "mode",
                "colorField",
                "colorMin",
                "colorMax",
                "sizeField",
                "sizeMin",
                "sizeMax",
                "colorScale",
                "preserveAspect",
            ):
                if vk in parsed_cfg:
                    view_dict[vk] = parsed_cfg[vk]
            extra_custom_json = json.dumps(parsed_cfg, allow_nan=False, sort_keys=True)

        retained_selects = ['"__at_row_id" AS "row_id"', *(q(col) for col in payload_cols)]
        eff_sort_col: str | None = sort_col
        priority_col_override: str | None = None
        if sort_col is not None and sort_col not in payload_cols:
            if id_col is not None and sort_col == id_col:
                eff_sort_col = "row_id"
                priority_col_override = sort_col
            else:
                retained_selects.append(f'{q(sort_col)} AS "__at_sort_src"')
                eff_sort_col = "__at_sort_src"
                priority_col_override = sort_col

        generic_query = f"""
            SELECT
                {', '.join(retained_selects)},
                LEAST(GREATEST((CAST({q_x} AS DOUBLE) - ({min_x!r})) / ({span_x!r}), 0.0), 1.0) AS "__at_in_x",
                LEAST(GREATEST((({max_y!r}) - CAST({q_y} AS DOUBLE)) / ({span_y!r}), 0.0), 1.0) AS "__at_in_y"
            FROM ({raw_source_sql}) AS raw_src
            WHERE {finite_xy}
        """

        if area == "auto":

            def summable(col: str) -> bool:
                stored = "FLOAT" if col in downcast_float32_cols else col_type_map[col]
                if col in categorical_columns or ArrowTilesBuilder._base_duckdb_type(stored) not in _SUMMABLE_TYPES:
                    return False
                stat = stats_dict[col]  # A sum must fit in a Float64
                return math.isfinite(max(abs(stat["min"]), abs(stat["max"])) * valid_rows)

            colour = view_dict.get("colorField")
            by_use = sorted(payload_cols, key=lambda col: col != colour)  # The colour column first
            summed = [col for col in by_use if summable(col)][:MAX_AUTO_SUMS]
            area = {"grids": [{"sums": [{"name": col, "column": col} for col in summed]}]}

        return builder.build(
            input_query=generic_query,
            output_path=output_path,
            sort_col=eff_sort_col,
            x_col="__at_in_x",
            y_col="__at_in_y",
            sort_dir=sort_dir,
            max_capacity=max_capacity,
            max_zoom=max_zoom,
            max_tile_rows=max_tile_rows,
            sampling=sampling,
            grid_size=grid_size,
            seed=seed,
            id_col="row_id",
            allow_oversize_leaves=allow_oversize_leaves,
            repeated_rows=repeated_rows,
            resume=resume,
            custom_metadata=extra_custom_json,
            categorical_columns=categorical_columns,
            downcast_float32_cols=downcast_float32_cols,
            bounds=bounds_dict,
            stats=stats_dict,
            view=view_dict,
            dropped_columns=dropped_columns,
            pre_dropped_rows=dropped_rows,
            format_version=format_version,
            area=area,
            _prevalidated_counts=(valid_rows, dropped_rows),
            _source_fingerprint=source_fp,
            _pass1_only=_pass1_only,
            _priority_column_name=priority_col_override,
            _compare_source=(
                f"{read_pq_sql} AS src {join_offsets_sql}",
                f"src.{q(id_col)}" if id_col is not None else _FILE_ROW_ID,
                [
                    c
                    for c in all_cols
                    if c != id_col and (c not in payload_cols or c in downcast_float32_cols)
                ],
            ),
        )


def build_gaia(
    input_parquet: str | os.PathLike[str] | list[str],
    output_path: str | os.PathLike[str],
    row_limit: int | None = None,
    max_capacity: int = DEFAULT_GAIA_TILE_CAPACITY,
    max_zoom: int = DEFAULT_NOMINAL_MAX_ZOOM,
    max_tile_rows: int | None = None,
    sampling: str = "even_coverage",
    grid_size: int | None = None,
    allow_oversize_leaves: bool = False,
    custom_config: str | None = None,
    resume: bool = False,
    repeated_rows: str = "warn",
    memory_limit: str = "40GB",
    temp_dir: str | os.PathLike[str] | None = None,
    threads: int | None = None,
    show_progress: bool = True,
    format_version: str = SPEC_VERSION,
    area: str | dict[str, Any] | None = None,
    _pass1_only: bool = False,
) -> dict[str, Any]:
    """Build a spec-compliant Gaia Hammer-projection .arrowtiles archive (`phot_g_mean_mag ASC`).

    `format_version="0.2"` (default, SPEC.md §7) stores every column separately and adds counts and
    sums of the stars below each tile: temperature, light, and light x colour in steps of 2
    magnitudes. `area` changes them ("none", or your own sums in the form of SPEC.md §7.5).
    """
    area = _area_option(area, format_version, "auto")
    if area == "auto":
        area = GAIA_AREA
    if resume and temp_dir is None:
        raise ValueError("--resume requires an explicit temp_dir")
    hammer_half_w = 2.0 * math.sqrt(2.0)  # 2.8284271247461903
    hammer_half_h = math.sqrt(2.0)  # 1.4142135623730951

    with ArrowTilesBuilder(
        memory_limit=memory_limit,
        temp_dir=temp_dir,
        threads=threads,
        show_progress=show_progress,
    ) as builder:
        assert builder.con is not None
        con = builder.con
        q = builder._quote_ident

        sorted_paths, _meta_rows, files_sql = _prepare_parquet_files_and_offsets(
            con, input_parquet, row_limit=row_limit
        )
        source_fp = {
            "preset": "gaia",
            "files": _compute_files_fingerprint(sorted_paths),
            "row_limit": int(row_limit) if row_limit is not None else None,
        }

        # Inspect input Parquet columns so both raw ESA Gaia DR3 names (phot_g_mean_mag, bp_rp)
        # and local s3_cache names (magnitude, bv) are accepted seamlessly.
        src_desc = con.execute(
            f"DESCRIBE SELECT * FROM read_parquet({files_sql})"
        ).fetchall()
        src_cols = {str(r[0]) for r in src_desc}

        if "ra" not in src_cols or "dec" not in src_cols:
            raise ValueError(
                f"Gaia preset requires 'ra' and 'dec' columns in input Parquet; found {sorted(src_cols)}"
            )

        if "phot_g_mean_mag" in src_cols:
            mag_src_expr = f"src.{q('phot_g_mean_mag')}"
        elif "magnitude" in src_cols:
            mag_src_expr = f"src.{q('magnitude')}"
        elif "abs_m" in src_cols:
            mag_src_expr = f"src.{q('abs_m')}"
        else:
            raise ValueError(
                "Gaia preset requires a brightness column ('phot_g_mean_mag' or 'magnitude') "
                f"in input Parquet; found {sorted(src_cols)}"
            )

        if "bp_rp" in src_cols:
            bprp_src_expr = f"src.{q('bp_rp')}"
        elif "bv" in src_cols:
            bprp_src_expr = f"src.{q('bv')}"
        else:
            bprp_src_expr = "CAST(NULL AS FLOAT)"

        opt_exprs: dict[str, str] = {}
        for opt_col in ("parallax", "pmra", "pmdec", "radial_velocity", "teff_gspphot"):
            opt_exprs[opt_col] = (
                f"src.{q(opt_col)}" if opt_col in src_cols else "CAST(NULL AS FLOAT)"
            )

        limit_clause = (
            f"WHERE (off.base_offset + src.file_row_number) < {int(row_limit)}"
            if row_limit is not None
            else ""
        )
        numbered_files_sql = (
            f"read_parquet({files_sql}, filename=true, file_row_number=true) AS src "
            f"{_JOIN_FILE_OFFSETS}"
        )
        raw_gaia_sql = f"""
            SELECT
                {_FILE_ROW_ID} AS "row_id",
                src.{q('ra')} AS ra,
                src.{q('dec')} AS dec,
                {mag_src_expr} AS phot_g_mean_mag,
                {bprp_src_expr} AS bp_rp,
                {opt_exprs['parallax']} AS parallax,
                {opt_exprs['pmra']} AS pmra,
                {opt_exprs['pmdec']} AS pmdec,
                {opt_exprs['radial_velocity']} AS radial_velocity,
                {opt_exprs['teff_gspphot']} AS teff_gspphot
            FROM {numbered_files_sql}
            {limit_clause}
        """

        finite_ra_dec = (
            "ra IS NOT NULL AND dec IS NOT NULL "
            "AND isfinite(CAST(ra AS DOUBLE)) AND isfinite(CAST(dec AS DOUBLE))"
        )

        # Single-pass preflight for row counts + all 7 Gaia float column stats
        gaia_out_cols = [
            "phot_g_mean_mag",
            "bp_rp",
            "parallax",
            "pmra",
            "pmdec",
            "radial_velocity",
            "teff_gspphot",
        ]
        gaia_aggs = [
            "COUNT(*) AS total_in",
            f"COUNT(*) FILTER (WHERE {finite_ra_dec}) AS valid_in",
        ]
        for out_name in gaia_out_cols:
            f_expr = f"CAST({out_name} AS FLOAT)"
            gaia_aggs.append(
                f"MIN(CAST({f_expr} AS DOUBLE)) FILTER (WHERE {finite_ra_dec} AND {out_name} IS NOT NULL AND isfinite(CAST({f_expr} AS DOUBLE)))"
            )
            gaia_aggs.append(
                f"MAX(CAST({f_expr} AS DOUBLE)) FILTER (WHERE {finite_ra_dec} AND {out_name} IS NOT NULL AND isfinite(CAST({f_expr} AS DOUBLE)))"
            )
            gaia_aggs.append(
                f"COUNT(*) FILTER (WHERE {finite_ra_dec} AND {out_name} IS NULL)"
            )

        preflight_row = con.execute(
            f"SELECT {', '.join(gaia_aggs)} FROM ({raw_gaia_sql}) AS g"
        ).fetchall()[0]
        total_in, valid_in = int(preflight_row[0] or 0), int(preflight_row[1] or 0)
        if valid_in == 0:
            raise ValueError("Gaia input contains 0 rows with finite (ra, dec)")
        dropped_rows = total_in - valid_in

        gaia_stats: dict[str, dict[str, Any]] = {}
        g_cur = 2
        for out_name in gaia_out_cols:
            rmin, rmax, rnull = preflight_row[g_cur], preflight_row[g_cur + 1], preflight_row[g_cur + 2]
            g_cur += 3
            gaia_stats[out_name] = {
                "type": "numeric",
                "min": float(rmin) if rmin is not None and math.isfinite(float(rmin)) else 0.0,
                "max": float(rmax) if rmax is not None and math.isfinite(float(rmax)) else 0.0,
                "null_count": int(rnull or 0),
            }

        gaia_query = f"""
            WITH raw_data AS (
                SELECT
                    "row_id",
                    ra, dec, phot_g_mean_mag, bp_rp, parallax, pmra, pmdec, radial_velocity, teff_gspphot,
                    RADIANS(CAST(ra AS DOUBLE)) AS ra_rad,
                    RADIANS(CAST(dec AS DOUBLE)) AS dec_rad,
                    RADIANS(192.85948) AS a_g,
                    RADIANS(27.12825) AS d_g,
                    RADIANS(122.93192) AS l_ncp
                FROM ({raw_gaia_sql}) AS g
                WHERE {finite_ra_dec}
            ),
            galactic AS (
                SELECT
                    *,
                    ASIN(LEAST(GREATEST(SIN(d_g)*SIN(dec_rad) + COS(d_g)*COS(dec_rad)*COS(ra_rad - a_g), -1.0), 1.0)) AS b_rad,
                    l_ncp - ATAN2(
                        COS(dec_rad)*SIN(ra_rad - a_g),
                        COS(d_g)*SIN(dec_rad) - SIN(d_g)*COS(dec_rad)*COS(ra_rad - a_g)
                    ) AS l_rad_raw
                FROM raw_data
            ),
            wrapped AS (
                SELECT
                    *,
                    ((l_rad_raw + 5*PI()) % (2*PI())) - PI() AS l_rad
                FROM galactic
            ),
            projected AS (
                SELECT
                    "row_id",
                    ((-2.0 * sqrt(2.0) * cos(b_rad) * sin(l_rad / 2.0)) / GREATEST(sqrt(1.0 + cos(b_rad) * cos(l_rad / 2.0)), 1e-12)) AS x_h,
                    ((sqrt(2.0) * sin(b_rad)) / GREATEST(sqrt(1.0 + cos(b_rad) * cos(l_rad / 2.0)), 1e-12)) AS y_h,
                    CAST(phot_g_mean_mag AS FLOAT) AS phot_g_mean_mag,
                    CAST(bp_rp AS FLOAT) AS bp_rp,
                    CAST(parallax AS FLOAT) AS parallax,
                    CAST(pmra AS FLOAT) AS pmra,
                    CAST(pmdec AS FLOAT) AS pmdec,
                    CAST(radial_velocity AS FLOAT) AS radial_velocity,
                    CAST(teff_gspphot AS FLOAT) AS teff_gspphot
                FROM wrapped
            )
            SELECT
                "row_id",
                LEAST(GREATEST((x_h + {hammer_half_w!r}) / {2.0 * hammer_half_w!r}, 0.0), 1.0) AS "__at_in_x",
                LEAST(GREATEST(({hammer_half_h!r} - y_h) / {2.0 * hammer_half_h!r}, 0.0), 1.0) AS "__at_in_y",
                phot_g_mean_mag,
                bp_rp,
                parallax,
                pmra,
                pmdec,
                radial_velocity,
                teff_gspphot
            FROM projected
        """

        bounds_dict = {
            "min_x": -hammer_half_w,
            "max_x": hammer_half_w,
            "min_y": -hammer_half_h,
            "max_y": hammer_half_h,
        }
        gaia_view: dict[str, Any] = {
            "mode": "Gaia Baseline",
            "colorField": "bp_rp",
            "colorMin": -0.5,
            "colorMax": 4.0,
            "sizeField": "phot_g_mean_mag",
            "sizeMin": 0.0,
            "sizeMax": 20.0,
            "colorScale": "viridis",
            "preserveAspect": True,
        }

        extra_custom_json: str | None = None
        if custom_config is not None and custom_config.strip():
            parsed_cfg = parse_strict_json_object(custom_config, label="custom_config")
            colliding = sorted(RESERVED_METADATA_KEYS.intersection(parsed_cfg.keys()))
            if colliding:
                raise ValueError(
                    f"custom_config contains reserved ArrowTiles key(s): {', '.join(colliding)}"
                )
            for vk in (
                "mode",
                "colorField",
                "colorMin",
                "colorMax",
                "sizeField",
                "sizeMin",
                "sizeMax",
                "colorScale",
                "preserveAspect",
            ):
                if vk in parsed_cfg:
                    gaia_view[vk] = parsed_cfg[vk]
            extra_custom_json = json.dumps(parsed_cfg, allow_nan=False, sort_keys=True)

        return builder.build(
            input_query=gaia_query,
            output_path=output_path,
            sort_col="phot_g_mean_mag",
            x_col="__at_in_x",
            y_col="__at_in_y",
            sort_dir="ASC",
            max_capacity=max_capacity,
            max_zoom=max_zoom,
            max_tile_rows=max_tile_rows,
            sampling=sampling,
            grid_size=grid_size,
            id_col="row_id",
            allow_oversize_leaves=allow_oversize_leaves,
            repeated_rows=repeated_rows,
            resume=resume,
            custom_metadata=extra_custom_json,
            bounds=bounds_dict,
            stats=gaia_stats,
            view=gaia_view,
            dropped_columns=[],
            pre_dropped_rows=dropped_rows,
            format_version=format_version,
            area=area,
            _prevalidated_counts=(valid_in, dropped_rows),
            _source_fingerprint=source_fp,
            _pass1_only=_pass1_only,
            _compare_source=(numbered_files_sql, _FILE_ROW_ID, [str(r[0]) for r in src_desc]),
        )
