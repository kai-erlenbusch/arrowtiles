---
log_id: 2026-12-23_02
date: 2026-12-23
type: AUDIT
status: draft
scope: [all]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Codebase Review of `arrowtiles` and `deepgraph` Against the PubMed and Gaia Bar

Follows [`2026-12-23_01`](2026-12-23_01_RESEARCH_all_deepscatter-pubmed-and-gaia-dr4-bar.md). Read-only: no source file was changed in either repository.

**State reviewed:** `arrowtiles` at `43e89b6`; `deepgraph` at `e083cb9` plus 10 uncommitted files. Viewer tests used the existing `dist/standalone.js` (built 2026-12-03) in headless Chrome on the Intel `xe-lpg` GPU.

**Test results:** `arrowtiles` pytest 67 of 67 passed. `deepgraph` unit tests 24 of 24 passed, and both type checks are clean.

---

## 1. Findings

### F1. A build deletes the user's files in `<temp_dir>/partitions` (data loss, reproduced)

- **Where:** `arrowtiles/builder.py` lines 798-801 (removes every file) and 988-990 (`shutil.rmtree`).
- **Evidence:** with `temp_dir` set to a folder that already held `partitions/my_results.csv` and `partitions/sub/nested.txt`, both files were gone after a successful build.
- **Fix:** use a distinctive folder name, delete only `z_*.parquet` and `manifest.json`, and refuse a non-empty folder that has no ArrowTiles manifest.

### F2. Highlighted points in unloaded tiles are invisible, with no warning (reproduced)

- **Where:** `deepgraph/src/lib/ViewerLayer.ts:1974` (`setFilteredRowIds` masks loaded tiles only).
- **Evidence:** LMSys archive at full view, unselected points hidden. 2,000 IDs from the root tile lit 2,807 pixels. 2,000 IDs from the deepest tiles lit **0**.
- **Why it matters:** this is the weakness the PubMed page warns its users about.
- **Fix direction:** `HighlightOverlay` can already draw points from unloaded tiles when given coordinates, but it is capped at 64 markers and only the edge code feeds it. A larger buffer plus a public call taking IDs with coordinates would cover search results.

### F3. The overview misstates density by up to 12 times (measured)

- **Where:** per-tile capacity in `arrowtiles-engine/src/lib.rs:376-411`, and `docs/SPEC.md` §5.
- **Evidence:** share of rows drawn at zoom levels 0 to 2 in the LMSys archive, by overview block: 8.0% to 9.3% in the four central blocks, 100% in the four corners. Faint square edges remain in the fully loaded view.
- **Note:** `"proportional"` holds within a full tile, not between tiles, so the name can mislead.
- **Fix direction:** the per-tile summary grids already planned for `v0.2` (`tile_stats`, `D7`).

### F4. Custom axes only ever show the overview (reproduced)

- **Where:** `deepgraph/src/PMTilesClient.ts:1573-1576` caps chart axes at zoom level 2.
- **Evidence:** 458,389 of 2,835,490 rows (16%) at full view, and the same 458,389 after zooming in.
- **Why it matters:** the PubMed layout switch would show at most 525,000 of 20.7M papers (21 tiles of 25,000) and never add detail.
- **Fix direction:** one archive per layout, joined by `row_id`, or the planned `layers` sidecars.

### F5. Overview points snap to a visible grid at deep zoom (measured against source data)

- **Where:** 16-bit in-tile coordinates (`docs/SPEC.md` §3), while `deepgraph/src/core/Renderer.ts:21` allows zoom up to 1,000,000.
- **Evidence:** root-tile position error on a 1280 px canvas:

| Zoom (1 = data fills the canvas width) | Grid step | Largest error |
| ---: | ---: | ---: |
| 64 | 1.25 px | 0.63 px |
| 288 | 5.63 px | 2.81 px |
| 1,024 | 20.0 px | 10.0 px |

- **Why it matters:** coarse tiles hold the highest-priority rows, so in Gaia the brightest stars are the least precise.
- **Fix direction:** a `v0.2` format change that stores extra coordinate bits.

### F6. A large `grid_size` fails only at the end of the build (reproduced)

- **Where:** `arrowtiles/builder.py:490-496` does not compare `grid_size` squared with `max_tile_rows`.
- **Evidence:** `grid_size=512`, `max_tile_rows=50000` failed in Pass 2 with a 178,709-row tile. With the default `max_tile_rows`, a `tile_capacity` of 25,000 produced a 261,316-row tile.
- **Fix:** reject the combination before Pass 1.

### F7. `--resume` does not record the engine version (from reading, not tested)

- **Where:** fingerprint at `arrowtiles/builder.py:704-717`. Partitions from an older engine would be reused after an upgrade that changed tile assignment.

### F8. Stale documentation

- `AGENTS.md` §5 says 53 tests; there are 67.

---

## 2. Build Slowdown at Scale: Cause Still Open

The same 20M Gaia stars, same machine, one run each:

| DuckDB memory | Peak spill | Total | Average busy cores |
| :--- | ---: | ---: | ---: |
| 16 GB | 0 | 26.7 s | 2.1 |
| 1 GB | 0.48 GiB | 22.4 s | 2.4 |
| 1 GB, 64 MB streaming buffer | 0.52 GiB | 19.4 s | 2.7 |
| 400 MB | 0.94 GiB | 23.1 s | 2.4 |

- All four archives were byte-identical, which supports the determinism claim.
- **Sorting on disk did not slow the build at this size.** It is not shown to be the cause of the slowdown at 1.35B. Runs were single and the source was probably cached, so differences of a few seconds mean little.
- **The build keeps only 2 to 3 of 24 cores busy.** Tile assignment and partition writing run on one thread (`lib.rs:326-422` and `460-500`).
- **Next measurement:** profile CPU, disk and memory during a 500M build, where the slowdown first appears in the benchmark.

---

## 3. PubMed Feature Check

| Feature | `deepgraph` today |
| :--- | :--- |
| More points on zoom | Yes |
| Hover and click details | Yes, with a hook for loading titles from a separate file |
| Recolour by field, date and year sliders | Yes, through `setEncoding` and `setFilter` |
| Title search, paste a list of IDs | Partly: DuckDB finds the rows, but F2 hides matches in unloaded tiles |
| Switch between two layouts | Partly: the 2-second animation exists, but F4 limits it to the overview |
| Scroll-driven story | Host page work. `setViewport` jumps, and there is no animated camera move |
| Smooth loading | Partly: tiles fade in over 0.3 s, but blocks still appear one at a time |

Titles need a decision when building PubMed: the builder drops text columns above 4,096 distinct values unless they are named in `--columns`.

---

## 4. Not Covered

- Not read closely: `validator.py`, `reader.py`, the WGSL shaders, `EdgeOverlay`, `PickingLayer`, the `pydeepgraph` package, and the 10 uncommitted `deepgraph` files.
- Not run: the Playwright suites, the `pydeepgraph` tests, and the 1.35B archive.
