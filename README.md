# ArrowTiles (`arrowtiles`)

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![DuckDB](https://img.shields.io/badge/DuckDB-v1.0.0+-orange.svg)](https://duckdb.org)
[![Rust](https://img.shields.io/badge/Rust-1.80+-blue.svg)](https://www.rust-lang.org/)
[![Python](https://img.shields.io/badge/Python-3.10+-yellow.svg)](https://www.python.org/)

**ArrowTiles** (`pip install arrowtiles`) is a deterministic DuckDB + Rust (`PyO3`) spatial pyramid builder, reference reader, and validator that packs multi-million to billion-row Parquet datasets (verified end-to-end on **`1,348,176,623` local ESA Gaia DR3 stars** from the 1.8B-star survey and **`2,835,490` LMSys UMAP embeddings**) into single-file, HTTP Range-streamable **`.arrowtiles` (`v0.1`)** archives.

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

# 3. Validate an .arrowtiles archive against SPEC.md v0.1 (human report or --json):
arrowtiles validate "embeddings.arrowtiles"

# 4. Inspect PMTiles header, Arrow schema, and JSON metadata:
arrowtiles inspect "embeddings.arrowtiles"
```

> **Wide Tables & `--columns`:** Each `.arrowtiles` `v0.1` tile packs all retained columns into one Arrow IPC `RecordBatch` so browsers fetch an entire tile in **1 HTTP Range request**. On wide 30+-column tables, pass **`--columns <col1> <col2> ...`** (space- or comma-separated) to retain only the columns needed for visual encoding and keep `Z=0..2` overview bytes below `10 MiB`.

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
| `--format` | `0.1` (default) or `0.2` (**draft**, may still change, and `deepgraph` cannot open it yet): stores every column separately, so a viewer downloads only the columns it draws, packs numbers better without rounding them, and adds the number of rows per category. |
| `--area` | With `--format 0.2`: counts and sums of the rows below each tile, so a viewer can show what it has not loaded yet. `auto` (default: the row count, and the sums of up to 8 number columns; with `--preset gaia`: temperature, light and colour of hidden stars), `none`, or your own as JSON, see [`docs/SPEC.md`](docs/SPEC.md) §7.5. |
| `--repeated-rows` | Rows equal to another in every column of the source except the row id, including columns that are not stored in the archive: `warn` (default, count them), `drop` (keep one of each), `error`, or `keep` (skip the check). |

---

## Python API Reference

```python
from arrowtiles import ArrowTilesReader, build_gaia, build_generic, validate_file

# 1. Build a v0.1 archive from Parquet:
summary = build_generic(
    input_parquet="embeddings.parquet",
    output_path="embeddings.arrowtiles",
    x_col="x_umap",
    y_col="y_umap",
    columns=["model", "num_of_tokens"],
    sampling="proportional",
)

# 2. Validate SPEC.md v0.1 invariants:
report = validate_file("embeddings.arrowtiles")
assert report.ok, report.errors

# 3. Inspect metadata and read decoded pyarrow.Table tiles:
with ArrowTilesReader("embeddings.arrowtiles") as reader:
    header = reader.header()       # PMTiles v3 header dict (max_zoom, num_addressed_tiles, ...)
    meta = reader.metadata()       # ArrowTiles v0.1 JSON metadata (bounds, stats, priority, ...)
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

## Roadmap

- **2.5D Extrusion & 3D Octree Tiling (`tiling: "octree-3d"`):** Extending the 53-bit PMTiles `tile_id` curve and `xyz_u16` quantization to volumetric 3D point clouds while `v0.1` readers cleanly gate on `"tiling"` and `"required_features"`.
- **Format `v0.2` (draft):** Every column stored separately, plus stored counts and sums, in one file. The builder, reader and validator support it (`--format 0.2`). Next: tables without a map, and support in `deepgraph`.
- **Python / Jupyter Integration (`pydeepgraph`):** Interactive `anywidget` embedding powered by `deepgraph` and `ArrowTilesReader`.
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
