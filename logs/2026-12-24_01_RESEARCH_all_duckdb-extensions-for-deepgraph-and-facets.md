---
log_id: 2026-12-24_01
date: 2026-12-24
type: RESEARCH
status: draft
scope: [deepgraph, arrowtiles, facets]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# DuckDB Extensions for Deepgraph, ArrowTiles and a Facets Successor

An earlier audit of 485 extensions, read again for three uses: drawing (deepgraph), building files (ArrowTiles) and a Facets successor. Nothing here is approved work. No extension was installed.

**Sources:** the audit file of 2026-12-06, the public catalogue on 2026-12-24 (496 community descriptions, 47 of them new to the audit), our own code, and timings on all 2,835,490 LMSys rows with DuckDB 2.0.1. It also checks Antigravity's `duckdb_extensions_facets_deepgraph_synthesis.md` of the same day.

## 1. The answer

1. A first Facets prototype needs **no extensions**. Plain DuckDB already gives true counts and a place for every dot.
2. Three extensions are worth testing: `fts`, `stats_duck` and `hdbscan`.
3. The most useful extension is one nobody has published: ArrowTiles itself, so that anyone can write a file with `COPY ... TO 'map.arrowtiles'`.

## 2. What plain DuckDB already does (measured)

One thread is a rough stand-in for a browser, which will be slower still.

| Job, on all LMSys rows | 8 threads | 1 thread |
| :-- | --: | --: |
| True counts by model, language and role | 58 ms | 187 ms |
| Every total for 4 columns at once | 88 ms | 232 ms |
| Exact quartiles and distinct counts, 5 number columns | 695 ms | 1,541 ms |
| Same, approximate | 124 ms | 1,900 ms |
| Place of every row inside its group | 0.36 s | 4.8 s |
| One brush over every row | 3.3 ms | 35.7 ms |
| One brush using a summary table | 1.6 ms | 7.9 ms |

Counts added up to 2,835,490, and no two rows shared a place.

Two slower jobs, on 4 threads with both running together:

- Searching all message text for one word, from Parquet: 4.4 to 5.2 s.
- Ranking 7 columns by how differently two groups are spread: 7.0 s.

**What LMSys can show in facets:**

- `language` has one value, English, so it is no use as a facet. Use `model` (25 values), `role` (2) or the cluster columns (28 at the finest level).
- One model, `vicuna-13b`, holds 1,475,096 rows, 52% of the data. A 1000×800 view has 800,000 pixels. One dot per row cannot work there, so large groups must switch to shading with the true count shown.

## 3. Worth testing

| Extension | Why | What to check |
| :-- | :-- | :-- |
| `fts` (DuckDB core) | Text search takes seconds today. Results could highlight points on the map. | Time to build the index on 2.8 M messages, and its size. The text is not in our archive, so this needs the source table. |
| `stats_duck` (Apache-2.0, 14.9 MB) | One call per column for the Facets overview, comparing two groups. | Is it faster than the 7.0 s above? With millions of rows almost every p-value looks significant, so rank by size of difference. |
| `hdbscan` (Apache-2.0, 14.4 MB) | Finds clusters, so label placement could work on data that has none. | Compare with LMSys's own cluster columns. It is version 0.1.0 with 43 downloads last week, so treat it as unproven. |

## 4. Our own extension

**Updated 2026-12-24:** a test extension now writes and reads archives correctly, and reading is faster than this section expected. See log [`2026-12-24_02`](2026-12-24_02_AUDIT_all_duckdb-extension-handoff-to-antigravity.md). The points below were written before that test.

- No community description mentions WebGPU, quadtree tiles, facet views of rows, or graph layout. `duckgl` is the nearest. It draws maps with deck.gl and can make point tiles through its Python API.
- Writing suits an extension: one SQL line in, one file out. `lance_conversion` already works this way for Lance files.
- Reading is a poor fit for now. A few zoom levels give the wrong proportions, and every column of a tile is compressed together. Antigravity reached the same view.
- **It looks possible (checked in DuckDB's interface, not built).** DuckDB lets an extension add its own `COPY ... TO` format, and that part has been stable since 1.5.6. ArrowTiles is on 1.5.3, so it would need the upgrade. At least five Rust extensions already show this kind of command in their descriptions: `nsv`, `orc`, `qvd`, `qvd_next` and `rrd`.
- **Main obstacle:** our builder reads the data twice, first for the map's bounds and categories, then to write. `COPY` hands over each row once, so rows would have to wait in a temporary file. A second form, a function that takes a Parquet path, could read twice as today.
- **Byte-identical output** needs a stable row id. `COPY` may not deliver rows in order, so the id must come from the data.
- **Code split:** the tile code is Rust, but `builder.py` (1,809 lines) holds the checks, categories and metadata. That logic would move to Rust, with Python and DuckDB both calling it.
- **Testing** our own build means loading an unsigned extension, which `AGENTS.md` forbids. The owner would have to allow it for tests.
- Wait until the v0.2 format is settled.

## 5. Later, or not at all

- **Later:** `duckpgq` and `onager` once we have real graph data. `duckboost` to explain a selection. `sirius` only if building summaries over 1.35 billion rows proves slow. It needs Linux and an NVIDIA card.
- **Query.Farm extensions** (`datasketches`, `lindel`, `airport`, `rapidfuzz`, `a5`, `bitfilters`): for DuckDB 2.0.1 on Windows all six publish the same 14,291 KB file. The `airport` copy on this computer refuses to load and says to add Query.Farm's own repository. That means trusting another source, which is the owner's decision.
- **`vss` and GPU nearest neighbours:** LMSys has no vector column, so there is nothing to search yet.
- **`lance`, `vortex`:** a second file beside the archive breaks the one-file rule. SPEC still describes `layers` as separate files and needs the same correction.
- **Sky maps:** no community description mentions HEALPix. `astro` reads astronomy files but has no Windows build for 2.0.1. When we download DR3 or DR4 again, keep `source_id`: dividing it by a fixed number gives the HEALPix sky cell.

## 6. Antigravity's document

**Right:**

- Deepgraph's brush never uses Mosaic's fast summary tables. `src/mosaic.ts` passes no `scales`, and `PreAggregator.ts` then gives up. Confirmed in both files.
- The Query.Farm placeholders, confirmed by loading `airport`.
- Facet totals must come from all rows, not from loaded tiles.

**Needs changing:**

- **The brush fix is not free.** Summary tables round the brush to screen pixels. In my imitation, with 2-pixel steps and 20 brushes, counts differed from the exact answer by 2.9% in the middle case and 6.4% at worst. Use the summary while dragging and the exact count on release. The gain matters in a browser, not on a desktop.
- **`datasketches` is not needed for LMSys.** Exact numbers took 0.7 s, and on one thread the approximate version was slower.
- **Dot positions:** it packs only the rows already loaded, so dots would move as tiles arrive. Placing every row in DuckDB first avoids that.
- **The filter fix it lists** is already committed (`c94b252`), and not yet retested.

## 7. Not tested

No extension listed here was run, apart from the failed `airport` load. Nothing was timed in a real browser. The six Windows files match in size; only `airport` was opened.
