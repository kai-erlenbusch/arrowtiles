# AGENTS.md — ArrowTiles (`arrowtiles`)

Engineering context, wire-format invariants, and verification commands for AI coding agents working in **ArrowTiles**.

---

## 1. Repository Scope & Sibling Boundary

- **This repository (`arrowtiles`):** DuckDB + Rust (`PyO3`) `.arrowtiles` `v0.1` spatial pyramid builder, reference Python reader, validator, CLI (`arrowtiles`), and canonical wire-format specification ([`docs/SPEC.md`](docs/SPEC.md)).
  - Target GitHub repository: `https://github.com/kai-erlenbusch/arrowtiles`
- **Sibling repository (`deepgraph`):** Pure-WebGPU billion-point and graph visualization engine (`npm install deepgraph`) that streams `.arrowtiles` archives over HTTP Range requests.
  - Located locally at `../deepgraph` (or `../deepgraph-arrowtiles-sandbox` prior to local folder rename).
  - Target GitHub repository: `https://github.com/kai-erlenbusch/deepgraph`
- Any change to `.arrowtiles` metadata keys, version gates, coordinate quantization, or tile compression **must** be updated in [`docs/SPEC.md`](docs/SPEC.md), enforced in both `arrowtiles/{reader,validator}.py` and `deepgraph/src/lib/DatasetSession.ts`, and covered by tests in both repositories.

---

## 2. Clean-Room Licensing Rule (`Apache-2.0`)

- ArrowTiles is licensed under **Apache License 2.0** (`LICENSE`, `NOTICE`).
- **NEVER** read, inspect, port, or copy code from `CC BY-NC-SA 4.0` repositories (`Quadfeather`, `deepscatter`, `deepscatter-source`, `gaia-deepscatter-study`). All bucketing, Hilbert ordering, and Arrow IPC packing logic must remain clean-room Apache-2.0 / MIT / BSD-compatible implementations.
- Do **not** add per-file license headers unless explicitly requested; root `LICENSE` and `NOTICE` are sufficient.

---

## 3. Source Layout

```text
arrowtiles/
├── __init__.py              # Public Python API exports (`build_generic`, `build_gaia`, `ArrowTilesReader`, `validate_file`, ...)
├── __main__.py              # CLI entry point (`arrowtiles build | validate | inspect`)
├── builder.py               # DuckDB SQL preflight, Pass 1/2 orchestration & `--resume` manifest
├── reader.py                # Reference reader for v0.1 and draft v0.2 (`list_tiles`, `read_tile`, `iter_tiles`, `read_block`, `read_area`, `read_groups`)
├── _pieces.py               # Directory lookup, v0.2 lanes, unpacking and the cell rule (SPEC §7)
├── validator.py             # SPEC archive validator (`validate_file` -> `ValidationResult`)
├── _validate_v02.py         # Draft v0.2 checks, called by `validator.py`
└── _zstd.py                 # Zstandard decompression helper (Python 3.14+ stdlib compression.zstd + PyArrow fallback)
arrowtiles-engine/
├── Cargo.toml               # `arrowtiles_core` PyO3 cdylib (`arrow`, `parquet`, `pmtiles`, `fast_hilbert`, `rayon`, `zstd`)
├── src/lib.rs               # Tile compression + PMTiles archive writer
├── src/regions.rs           # Region-by-region build: scatter, top tiles, region tiles, repeated rows
├── src/summaries.rs         # Draft v0.2: one lane per column, rows per group, counts and sums per area
└── src/packing.rs           # Draft v0.2: rearranges the bytes of number columns before Zstd (SPEC §7.2)
docs/
├── SPEC.md                  # Canonical wire-format specification (v0.1; §7 is the v0.2 draft)
├── BENCHMARK_parquet_vs_arrowtiles.md  # HTTP Range & browser decode benchmarks vs. GeoParquet/Parquet
└── PROGRESS_2026-11.md      # Chronological engineering ledger
scripts/
├── build_samples.py         # Builds `< 5 MiB` `samples/{gaia_sample,lmsys_sample}.arrowtiles` fixtures
└── bench/                   # Reproducible Parquet vs. ArrowTiles browser & Range benchmark suite
tests/                       # Pytest unit, determinism, completeness & spec-gate suites
```

---

## 4. Wire-Format, Determinism & Security Invariants (`docs/SPEC.md`)

1. **Forward/Backward Version & Feature Gates (`SPEC.md` §1 & §6.4):**
   - While `major == 0`, readers and validators **must** reject any `minor` above the highest they implement. Python reader and validator: `"0.2"` (draft, SPEC §7) accepted, `"0.3"` rejected. The builder writes `"0.1"` by default and `"0.2"` with `--format 0.2`, and deepgraph rejects `"0.2"` until its loader supports it.
   - v0.2 readers and validators **must** skip a lane whose `kind` they do not know, keep its position, and not check its schema, packing or pieces (SPEC §7.2). The validator warns. Additions a viewer can ignore stay `"0.2"`; anything it must understand to draw the rows needs a new required feature or version (SPEC §7.7).
   - v0.2 counts, sums and cells **must** be computed from the stored values, never the source values (SPEC §7.3). `arrowtiles-engine/src/summaries.rs` reads them back from the finished tiles and always adds in the same order. Do not add up in the order in which threads finish.
   - A v0.2 build stores the row counts and the sums of up to 8 number columns unless `--area none` is given (SPEC §7.5.8). A column that cannot be added up is left out of the sums and **must not** stop the build.
   - Changes for v0.2 **must not** change the bytes of a v0.1 build.
   - `"tiling"` defaults to `"quadtree-2d"` when omitted; unknown tiling identifiers **must** be rejected.
   - `"required_features"` (`string[]`, `[]` or omitted in `v0.1`) **must** reject non-array values or any unrecognized feature string.
   - Archives lacking both `"format"` and `"version"` open in `v0.0` legacy compatibility mode with a clear warning.
2. **Bit-Identical SHA-256 Reproducibility:**
   - The build (`arrowtiles-engine/src/regions.rs`) never sorts the whole input. In `(priority_key, row_id ASC)` order each row takes the first free place from zoom 0 down; because a place always goes to its best contender, rows may arrive in any order. The output **must not** depend on arrival order, region zoom, memory limit or thread count (`tests/test_region_build.py`).
   - Rows count as repeated only if they are equal in **every source column** except the row id, stored or not. The engine finds look-alikes in the stored columns; `builder.py` compares those in the source (`_find_repeats`). Never decide from the stored columns alone.
   - `flate2` is pinned in `Cargo.toml` only so the archive header compresses to the same bytes. Do not remove it.
   - JSON metadata is serialized with `sort_keys=True`. Re-running a build (with or without `--resume` against a matching `arrowtiles-partitions-v3` SHA-256 manifest) **must** produce a byte-identical `.arrowtiles` output.
3. **Out-of-Core, Column Pruning & SQL Safety Discipline:**
   - Never materialize multi-GB datasets into Python lists or NumPy/Pandas copies; stream Arrow `RecordBatchReader` batches between DuckDB and Rust (`arrow::ffi_stream`).
   - Generic builds omit unrequested `__index_level_<N>__` columns (`^__index_level_\d+__$`) and high-cardinality strings (`> max_categories`, recorded in `metadata.dropped_columns`), and downcast in-range `DOUBLE` (`Float64`) payload attributes (`|min|, |max| <= 3.4028234e38`) to `Float32` after `Float64` coordinate normalization and `Float64` `sort_col` ordering unless `--keep-float64` (`keep_float64=True`) is requested.
   - Always quote SQL identifiers via `ArrowTilesBuilder._quote_ident` and escape file paths via `_sql_path_expr`. Never enable DuckDB `allow_unsigned_extensions`.
   - Always close DuckDB connections deterministically (`with ArrowTilesBuilder(...)` / `with ArrowTilesReader(...)`) so temporary files can be unlinked cleanly on Windows.

---

## 5. Build & Verification Commands

```powershell
# Recompile the Rust PyO3 extension (`arrowtiles._core`) in release mode after editing `arrowtiles-engine/`:
$env:VIRTUAL_ENV = (Resolve-Path .\.venv).Path
maturin develop --release

# Install editable Python package + dev dependencies (`pytest`):
.\.venv\Scripts\python.exe -m pip install -e ".[dev]" --no-build-isolation

# Run full pytest suite (CPU-only):
.\.venv\Scripts\python.exe -m pytest -v -rs -p no:cacheprovider

# CLI smoke checks:
.\.venv\Scripts\python.exe -m arrowtiles validate samples\lmsys_sample.arrowtiles
.\.venv\Scripts\python.exe -m arrowtiles inspect samples\lmsys_sample.arrowtiles
```

- **Release Gate:** Do **not** run `git push` or `maturin publish` / `twine upload` unless explicitly instructed by the repository owner.

---

## 6. Engineering, Research & Audit Logs (`logs/`)

Persist substantive `RESEARCH`, read-only `AUDIT`, approved `PLAN`, locked `ADR`, and post-execution `WALKTHROUGH` documents in `logs/` following [`logs/README.md`](logs/README.md) (`YYYY-MM-DD_<seq>_<TYPE>_<scope>_<topic-slug>.md` with YAML frontmatter, indexed chronologically in `logs/README.md`). Never commit credentials, `.env` values, or binary artifacts (`logs/assets/` and `logs/old/` remain gitignored).
