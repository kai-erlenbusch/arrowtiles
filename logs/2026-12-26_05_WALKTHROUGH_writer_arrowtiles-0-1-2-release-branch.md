---
log_id: 2026-12-26_05
date: 2026-12-26
type: WALKTHROUGH
status: executed
scope: [arrowtiles]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# ArrowTiles 0.1.2: Release Branch

Part 1 of Antigravity's work order of 26 December. It was made on the local branch `release/0.1.2` and goes to `main` as one commit, tagged `v0.1.2`. The other commits named here are local.

**Browser check:** Antigravity reports that it opened four newly built files in deepgraph in Chrome on 26 December, and that all four behaved as they should: a general one, a Gaia one, one with a map column, and one damaged on purpose. I did not repeat this.

## The branch

- It starts at `85222ef`, which holds the region builder and the December logs. The DuckDB extension proof (`6cfd4fe`) stays on `wip/region-build-and-duckdb-proof`.
- The retired light file is gone: `scripts/build_light.py`, `docs/LIGHT.md`, `tests/test_light.py` and two lines in `AGENTS.md`.

## The repeated-rows bug

The old check compared only the columns stored in the archive. Rows that differed in a sort column, a left-out column, dropped text or a rounded number counted as repeats, and `--repeated-rows drop` deleted them.

Now the engine only finds rows that look the same. The builder then compares those rows in the source, in every column except the row id. The source is read once more, and only if there are look-alikes.

| Check | Before | Now |
| :-- | --: | --: |
| 2,000 different rows, sort column not stored, `drop` | 1,000 kept | 2,000 kept |
| LMSys with 4 columns, `drop` | 25 messages deleted | all 2,835,490 kept |
| Gaia patch with stars stored three times | 881,355 repeats | 881,355 repeats, the same as DuckDB counts |

A table that stores a map column used to fail when rows shared a position. That works now.

## Other changes

| Change | Result |
| :-- | :-- |
| Each tile ends with a 4-byte checksum | Of 300 tiles with one flipped bit, 237 used to unpack without an error. Now none do. |
| Columns start with `row_id, x_u16, y_u16, z` | Readers find columns by name, so old readers still work |
| Tiles go to disk one by one | A region no longer holds all its finished tiles in memory |
| Memory for the repeat check is counted | Peak of 2.3 GB with a 3 GB limit when all 8 million rows share positions, about the same as before |
| `grid_size` that cannot fit `max_tile_rows` | Refused before the build starts, but only if the user set `grid_size`. An automatic grid can still fail late when `max_tile_rows` is below 256. |
| Version in the `--resume` check | Files left by another version are not reused |
| Clippy | 3 warnings before, 0 now |

## Tests

- 97 tests pass, 21 of them new. All 21 fail on the old builder.
- `cargo test` passes, but the project has no Rust tests of its own.
- Old and new files hold the same rows, order and values: all 221 tiles of two LMSys files, and 1,355 of the 4,064 tiles of a 30-million-star file.
- LMSys and the Gaia patch give identical bytes with 2, 8 and all threads, with 1, 2, 8 and 12 GB, and after `--resume`.
- `@bokuweb/zstd-wasm`, the library deepgraph unpacks tiles with, read 40 of 40 new tiles and refused 40 of 40 damaged ones in Node.

## Speed

| Build | Before | Now |
| :-- | --: | --: |
| LMSys, 4 columns | 5.2 s | 7.4 s (5.5 s with `keep`) |
| LMSys, default columns | 16.2 s | 14.1 s |
| 30 million stars | 18.5 s | 18.9 s |

The extra 2 s on LMSys is the second read of the source, message texts included, for 25 look-alike pairs. On the full Gaia source, looking up 1.76 million rows took 21 s. A full Gaia build was not run.
