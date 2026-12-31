# ArrowTiles (`arrowtiles`)

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![DuckDB](https://img.shields.io/badge/DuckDB-v1.0.0+-orange.svg)](https://duckdb.org)
[![Rust](https://img.shields.io/badge/Rust-1.80+-blue.svg)](https://www.rust-lang.org/)
[![Python](https://img.shields.io/badge/Python-3.10+-yellow.svg)](https://www.python.org/)

**ArrowTiles** (`pip install arrowtiles`) is a deterministic DuckDB + Rust (`PyO3`) spatial pyramid builder, reference reader, and validator that packs multi-million to billion-row Parquet datasets (verified end-to-end on **`1,348,176,623` local ESA Gaia DR3 stars** from the 1.8B-star survey and **`2,835,490` LMSys UMAP embeddings**) into single-file, HTTP Range-streamable **`.arrowtiles` (`v0.2` default, plus `v0.1`)** archives.

- **Wire-Format Specification:** [`docs/SPEC.md`](docs/SPEC.md)
- **`1.35B` Gaia Hardware Crucible & Dual-GPU Benchmarks (`v0.1.1`):** [`docs/BENCHMARK_v011_crucible.md`](docs/BENCHMARK_v011_crucible.md)
- **Range & Decode Benchmarks vs. Parquet:** [`docs/BENCHMARK_parquet_vs_arrowtiles.md`](docs/BENCHMARK_parquet_vs_arrowtiles.md)
- **Companion WebGPU Viewer Engine:** **[deepgraph](https://github.com/kai-erlenbusch/deepgraph)** (`npm install deepgraph`, `CC BY-NC 4.0` + commercial license)

---

## Why `.arrowtiles`? ("PMTiles for Point Clouds & Embeddings")

Traditional multiscale scatterplots write hundreds of thousands of tiny `.feather` or `.bin` files (exhausting S3 PUT budgets and browser HTTP connection pools), while raw remote Parquet files require fetching wide multi-megabyte row groups for coarse overviews.

`.arrowtiles` packs a multiscale priority quadtree of Zstd-compressed, schema-stripped **Apache Arrow IPC `RecordBatch`es** inside a standard **PMTiles v3** single-file container:
- **Single-file CDN/S3 deployment:** Zero server logic—any static bucket or HTTP Range server streams tiles directly to WebGPU workers.
- **Byte-for-byte deterministic builds:** Rebuilding the same Parquet input produces an identical SHA-256 `.arrowtiles` archive across runs and `--resume` checkpoints.
- **Zero-copy GPU column alignment:** Coordinates quantize to `x_u16` / `y_u16` per tile while categorical dictionaries (`UInt8`/`UInt16`) and global column `min`/`max` statistics live in the single PMTiles JSON header.

---

## Architecture: Build by Region, No Global Sort

```mermaid
flowchart TD
    A[("Input Parquet File(s) / Glob")] -->|"One preflight scan"| B["DuckDB stream, any row order"]
    subgraph "Pass 1: split the plane (Rust)"
        B -->|"Arrow C Data Interface"| C[("Quadtree regions on disk + manifest.json")]
    end
    subgraph "Pass 2: build regions in parallel (Rust)"
        C --> D["Decide which rows the tiles above the regions keep"]
        D --> E["Each region alone: priority order, place rows, compress tiles"]
        E --> F[("Single .arrowtiles archive (PMTiles v3)")]
    end
```

1. **Preflight (`arrowtiles/builder.py`):** DuckDB computes bounds, row counts, `id_col` uniqueness, numeric `min`/`max` and category lists in one scan. It omits unrequested Pandas index columns (`__index_level_<N>__`) and high-cardinality text (`distinct > 4,096`), and stores in-range `Float64` columns as `Float32` unless `--keep-float64` is passed.
2. **Pass 1:** rows stream straight into quadtree regions on disk, unsorted. Regions too large for `--memory-limit` are split again.
3. **Pass 2 (`arrowtiles-engine/src/regions.rs`):** in priority order (`--sort-col`, or `SplitMix64(row_id, seed)`), each row takes the first free place from zoom 0 down. A place always goes to its highest-priority contender, so the result does not depend on arrival order, region size or thread count, and regions can be built side by side. Tiles are then Zstd-compressed and copied into the archive in tile order.

---

## Installation & Source Build

```bash
pip install arrowtiles
```

### Building from Source (Python 3.10+ & Rust 1.80+)

```bash
git clone https://github.com/kai-erlenbusch/arrowtiles.git
cd arrowtiles

python -m venv .venv
# Windows: .venv\Scripts\activate   |   Linux/macOS: source .venv/bin/activate

pip install "maturin>=1.4,<2.0"
pip install -e ".[dev]" --no-build-isolation
maturin develop --release

# Run the test suite:
pytest -v
```

---

## CLI Usage (`arrowtiles` / `python -m arrowtiles`)

```bash
# 1. Generic 2D embedding / point cloud (select active visual columns for fast overview streaming):
arrowtiles build \
  --input "embeddings.parquet" \
  --output "embeddings.arrowtiles" \
  --x-col x_umap --y-col y_umap \
  --columns model clusters_14 num_of_tokens \
  --categorical-cols clusters_14

# 2. ESA Gaia DR3 Hammer sky preset (phot_g_mean_mag ASC + even_coverage, 100k tile capacity):
arrowtiles build \
  --preset gaia \
  --input "gaia_batches/*.parquet" \
  --output "gaia.arrowtiles"

# 3. Validate an .arrowtiles archive against SPEC.md v0.1 / v0.2 (human report or --json):
arrowtiles validate "embeddings.arrowtiles"

# 4. Inspect PMTiles header, Arrow schema, and JSON metadata:
arrowtiles inspect "embeddings.arrowtiles"
```

> **Per-Column Lanes & `--columns`:** In `.arrowtiles` `v0.2` (the default), each column is stored in its own lane (`g * 2^41 + tile_id`) with lossless byte-shuffle / delta-shuffle packing, so browsers download only `place` + the active visual column (`~2.0 MB` instead of `40+ MB` on a 38-column table) and append extra columns on demand. Pass `--columns <col1> <col2> ...` whenever you want to omit cold columns from the archive altogether (or to keep single-RecordBatch `--format 0.1` overview tiles below `10 MiB`).

### Key `arrowtiles build` Options

| Argument | Description |
| :--- | :--- |
| `--input` | *(Required)* Path or glob pattern to input Parquet file(s). |
| `--output` | *(Required)* Output `.arrowtiles` archive path. |
| `--x-col`, `--y-col` | Source coordinate columns (required for generic builds). |
| `--columns` | Space- or comma-separated subset of payload columns to retain in tiles. |
| `--categorical-cols` | Space- or comma-separated columns (including integer cluster IDs) to dictionary-encode as `UInt8`/`UInt16`. |
| `--preset gaia` | Astronomical Galactic Hammer projection (`phot_g_mean_mag ASC`, `even_coverage`, `100,000` tile capacity). |
| `--sampling` | `proportional` (generic default, `25,000` capacity) or `even_coverage` (`G×G` sub-grid occupancy at `Z <= 6`). |
| `--tile-capacity` | Max rows per non-leaf tile (`25,000` generic default; `100,000` on `--preset gaia`). |
| `--max-zoom` | Nominal maximum quadtree zoom level before overflow spilling (default: `14`). |
| `--sort-col`, `--sort-dir` | Explicit priority column (`ASC` or `DESC`); defaults to deterministic `SplitMix64(row_id, seed)`. |
| `--seed` | Random seed for default `SplitMix64` priority ordering (default: `42`). |
| `--id-col` | Optional unique unsigned integer row ID column (defaults to dense `0 .. N-1` Parquet offset). |
| `--keep-source-xy` | Retain raw `Float32`/`Float64` source X/Y columns alongside quantized `x_u16`/`y_u16`. |
| `--keep-float64` | Retain `Float64` (`DOUBLE`) payload columns instead of downcasting in-range floats to `Float32`. |
| `--temp-dir`, `--resume` | Keep the Pass 1 regions in `--temp-dir` and reuse them on `--resume` if the input and settings still match. Needs about 100 bytes of free disk per row on a Gaia-like table. |
| `--format` | `0.2` (default) or `0.1`: `0.2` stores every column in its own lane (so viewers download only the columns they draw), packs numbers losslessly via byte-shuffle / delta-shuffle, and stores per-tile category counts (`groups`) and sub-tile `32×32` `area` counts & sums. |
| `--area` | With `--format 0.2`: counts and sums of the rows below each tile, so a viewer can show what it has not loaded yet. `auto` (default: the row count, and the sums of up to 8 number columns; with `--preset gaia`: temperature, light and colour of hidden stars), `none`, or your own as JSON, see [`docs/SPEC.md`](docs/SPEC.md) §7.5. |
| `--repeated-rows` | Rows equal to another in every column of the source except the row id, including columns that are not stored in the archive: `warn` (default, count them), `drop` (keep one of each), `error`, or `keep` (skip the check). |

---

## Python API Reference

```python
from arrowtiles import ArrowTilesReader, build_gaia, build_generic, validate_file

# 1. Build a v0.2 archive (default, with per-column lanes + 32x32 area counts & sums) from Parquet:
summary = build_generic(
    input_parquet="embeddings.parquet",
    output_path="embeddings.arrowtiles",
    x_col="x_umap",
    y_col="y_umap",
    columns=["model", "num_of_tokens"],
    sampling="proportional",
)

# 2. Validate SPEC.md v0.1 / v0.2 invariants:
report = validate_file("embeddings.arrowtiles")
assert report.ok, report.errors

# 3. Inspect metadata and read decoded pyarrow.Table tiles:
with ArrowTilesReader("embeddings.arrowtiles") as reader:
    header = reader.header()       # PMTiles v3 header dict (max_zoom, num_addressed_tiles, ...)
    meta = reader.metadata()       # ArrowTiles JSON metadata (version, bounds, stats, priority, area, ...)
    schema = reader.schema()       # pyarrow.Schema of stored tile columns
    coords = reader.list_tiles()   # [(z, x, y), ...] non-empty tile coordinates

    # Read root tile (0, 0, 0) with dequantized (x_decoded, y_decoded) & string category labels:
    root_table = reader.read_tile(0, 0, 0, decode_coords=True, decode_categories=True)

    # Stream all non-empty tiles in PMTiles Hilbert order:
    for (z, x, y), tile_table in reader.iter_tiles(decode_coords=False):
        pass
```

For contributor invariants and wire-format rules, see [`AGENTS.md`](AGENTS.md) and [`docs/SPEC.md`](docs/SPEC.md).

---

## Version Compatibility & Format Comparison

### Version Compatibility

| Package | Version | Writes `.arrowtiles` | Reads / Validates `.arrowtiles` | Notes |
| :--- | :---: | :---: | :---: | :--- |
| **`arrowtiles`** (PyPI) | `0.2.x` | **`0.2` (default)** or `0.1` | **`0.1` and `0.2`** | Per-column lanes, lossless byte-shuffle / delta-shuffle packing, `groups` counts, and default `32×32` `area` counts & sums |
| **`arrowtiles`** (PyPI) | `0.1.x` | `0.1` | `0.1` only | All columns packed together per tile |
| **`deepgraph`** (npm) | `0.3.x` | — | **`0.1` and `0.2`** | Density-accurate default look on `0.2` archives with `area` counts, `plot.getDensityInfo()`, and forward-compatible unknown-lane skipping |
| **`deepgraph`** (npm) | `0.1.x` – `0.2.x` | — | `0.1` only | Rejects `0.2` (`required_features: ["lanes"]`) |
| **`pydeepgraph`** (PyPI) | `0.3.x` | **`0.2` (default)** or `0.1` | **`0.1` and `0.2`** | Requires `arrowtiles >= 0.2.0`; isolated `0.2` vs `0.1` cache digests |
| **`pydeepgraph`** (PyPI) | `0.1.x` – `0.2.x` | `0.1` | `0.1` only | Requires `arrowtiles >= 0.1.1` |

### `.arrowtiles 0.2` Compared With Well-Ordered Parquet

We benchmarked `.arrowtiles 0.2` head-to-head against tuned single-file Parquet layouts ([Cloud-Optimized GeoParquet](https://github.com/Kanahiro/cloud-optimized-geoparquet) coarse-to-fine Hilbert order and whole-tile spatial order, Zstd level 3, `16 kB` Range coalescing, identical worker count and `@uwdata/flechette` / typed-array decoders) over a throttled **`50 ms` RTT, `50 Mbit/s` HTTP/2** link:

| Workload (`50 ms`, `50 Mbit/s` HTTP/2) | `.arrowtiles 0.2` | Tuned Parquet | Time Ratio (`Parquet / 0.2`) | File Size (`0.2` vs Parquet) |
| :--- | ---: | ---: | :---: | :---: |
| **LMSys (`2.84M` rows, `38` columns)** — first picture | `501–505 ms` | **`415 ms`** | `0.93–0.95×` overall | `165.9 MB` vs **`159.0–159.1 MB`** |
| LMSys — switch colour column / median zoom | **`78 ms`** / `272 ms` | `82 ms` / **`269 ms`** | (close; Parquet slightly faster overall) | (includes `0.2` `area` & `groups` summaries) |
| **Gaia (`135M` stars, 9 dense regions)** — first picture | **`207 ms`** | `263 ms` | **`1.15×`** (indexes pre-read) / **`1.42×`** (all index reads counted) | **`2,926 MB`** vs `2,962–2,976 MB` |
| Gaia (`135M` stars) — median deep zoom across 9 landmarks | **`3.00 s`** | `3.69 s` | ~`20%` fewer bytes downloaded per zoom | (includes `32×32` `0.2` light & colour grids) |
| **Full Gaia (`1.35B` stars, `36,931` tiles)** — cold first picture | **`0.61 s`** (`33 kB` root index) | `0.77 s` (`4M`-row groups, `213 kB`) – `1.53 s` (`262k` COGP default, `3.39 MB`) | **`1.27–1.42×`** | — |

**Summary of trade-offs:**
- **Raw speed and file size are close on multi-million-row tables:** On `2.84M`-row wide tables (LMSys), well-ordered Parquet is ~`5–7%` faster overall and opens directly in DuckDB, PyArrow, Polars, and pandas without a dedicated reader.
- **Where `.arrowtiles 0.2` adds value:** On `100M–1.35B`-row priority-ordered datasets (such as Gaia), `0.2`'s within-tile `16-bit` coordinates, delta-shuffled priority column, and `33 kB` PMTiles root directory cut cold startup and deep-zoom transfers by ~`20–30%`. More importantly, `.arrowtiles 0.2` natively embeds **per-tile `32×32` unloaded row counts and column sums (`"area"`) plus exact per-tile category counts (`"groups"`)** in the same archive—keeping overview brightness, averages, and category totals accurate when <`1%` of rows are loaded, without losing those summaries when another tool rewrites a Parquet file.

---

## Roadmap

- **Serverless Row Text & 1-Hop Link Lanes (`v0.2`-compatible lane kinds):** Single-Range-request lookup of clicked-row conversations/abstracts and 1-hop graph neighbors inside the same `.arrowtiles` file while older `v0.2` readers skip unknown lane kinds cleanly.
- **2.5D Extrusion & 3D Octree Tiling (`tiling: "octree-3d"`):** Extending the 53-bit PMTiles `tile_id` curve and `xyz_u16` quantization to volumetric 3D point clouds.
- **Python / Marimo & Jupyter Integration (`pydeepgraph`):** Interactive `anywidget` embedding powered by `deepgraph` (`0.3.0+`) and `arrowtiles` (`0.2.0+`).
- **Loadable DuckDB Extension:** Native `COPY (...) TO 'out.arrowtiles' (FORMAT ARROWTILES)` SQL sink.

---

## Citing

If you use ArrowTiles in academic or scientific work, please cite:

> Erlenbusch, K. (2026). *ArrowTiles: Spatial Pyramid Format and DuckDB + Rust Builder for Large-Scale Point Clouds and Embeddings* [Computer software]. https://github.com/kai-erlenbusch/arrowtiles

## Licensing

Licensed under the **Apache License 2.0**. See [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).

### Data Attribution
- **ESA Gaia DR3:** Gaia data © ESA/Gaia/DPAC (attribution required).
- **LMSys-Chat-1M:** Subject to its upstream dataset terms and is not redistributed in this repository.
