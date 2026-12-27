---
log_id: 2026-12-27_01
date: 2026-12-27
type: AUDIT
status: draft
scope: [deepgraph, arrowtiles]
---

# Review of deepgraph's loader for format 0.2 (step 1)

I read the five commits after `dfce659` (up to `a0e69e5`, branch `feat/arrowtiles-v02`) and ran them on a separate copy, next to the version before them. Nothing in the deepgraph repository was changed.

> **Added later the same day:** Antigravity's own audit found a serious fault that this review missed: after one colour change and a zoom, the workers never come to rest. It also shows a better way than raising the size limit (point 4). The checked findings and the fix list to use are in `2026-12-27_02`.

**Verdict:** good work. Files in format 0.2 open, look the same as 0.1, and load much faster when zooming. Two faults should be fixed before step 2: a column that fails to load is handled badly, and the filter gives wrong answers about categories after zooming.

## What holds up

| Point | What I measured |
| --- | --- |
| Same picture as 0.1 | 31 comparisons of the same data in 0.1 and 0.2: 30 are identical pixel for pixel, one differs in a single pixel by one colour step. They cover all four Gaia views and a chart of parallax against motion, on the Gaia sample, 30 million stars and the Large Magellanic Cloud at 36 and 114 times zoom, plus three LMSys colours at two zooms |
| 0.1 files look the same as before | 21 comparisons of the old and new code: 17 identical, the others differ in 2 to 302 of 576,000 pixels. In a second run the three Gaia ones matched exactly. The fourth (2 pixels, one colour step) was not repeated |
| Named places on the sky | Andromeda, Triangulum, both Magellanic Clouds, Omega Centauri, 47 Tucanae, Baade's Window and Carina all load from a 0.2 file |
| First picture, 50 Mbit/s and 50 ms | 760 to 845 ms in ten runs in a row. The two runs before them took 1.5 and 1.9 s; I did not look into why. The report says 794 to 1,039 ms |
| Zooming in 8 times on LMSys, same connection | 0.2: 68 new tiles within 1.0 s. 0.1: 11 new tiles after 6.1 s |
| Unknown lanes | Skipped, never downloaded, one warning. `talk` looks the same as `lmsys` |
| Clicking a dot | Same dot and same 34 fields as in 0.1 |
| Tests | Types pass, 55 of 55 unit tests. All browser tests I ran pass, including the three on the full 0.1 star file. I did not run the notebook (marimo) tests or their Python tests |

One worry of mine was wrong: joining downloads into larger ones does not hold tiles back. The longest wait between new tiles was 230 ms.

## To fix before step 2

### 1. A column that fails to load

When a user picks a new colour, only the new column is downloaded. If that fails:

- **The server answers with an error (500 or 404):** deepgraph asks again about 230 times a second, without a pause and without an end. A server that is already overloaded gets more load, and hosted storage may charge per request.
- **One piece is damaged:** 20 of 21 tiles have the new colour, but the picture keeps the old one for good. The failing work is repeated 120 to 240 times a second.
- **In both cases** deepgraph itself prints no message and sends no `error` event.

The 0.1 path does this well: up to four tries with growing pauses, a warning, and then the picture changes without the broken tile.

Cause: `ensureTileColumns` in `src/PMTilesClient.ts` has an empty `catch` (line 1772). Its `finally` asks for a new round at once.

**Done when:** a failing column is tried at most four times per tile with growing pauses; a warning names the tile and the column; the other tiles change colour; an `error` event is sent if no tile could load; and the column loads if the user picks it again later. Tests cover 500, 404 and one damaged piece.

### 2. Wrong answers about categories after zooming

A row filter also works out which categories still have dots, so that labels of empty groups can be hidden. On 0.2 this goes wrong when the row index is switched on first (for example by drawing a box), more tiles load, and a row filter follows.

Test: 300 rows, the same ones in both files. 84 of 105 tiles know only the coloured column.

| Column | Categories left, 0.1 | Categories left, 0.2 |
| --- | --- | --- |
| model | 21 | 0 |
| language | 1 | 0 |
| role | 2 | 0 |
| clusters_07 | 6 | 0 |
| clusters_14 (the colour) | 10 | 10 |
| clusters_28 | 21 | 0 |

0.2 answers "not there", not "unknown", so labels that carry these fields are hidden although their dots are visible. I tested the answer itself, not a picture with labels.

Cause: `loadLanes` in `src/PMTilesClient.ts` (line 1085) adds the category columns only while a row filter is on. Tiles indexed before that are never indexed again.

**Done when:** the table above is the same for 0.1 and 0.2 in this order of steps, with a test.

## Smaller points

3. **Hover gives fewer fields.** On 0.2 a hover event carries 2 fields where 0.1 gives 34. It saves downloads and makes sense, but an app with a hover card would lose its content. Clicking still gives all fields. `docs/API.md` says nothing about it. Describe it, and let the app name the fields it wants on hover.
4. **The size limit is used up.** The library is at 100,238 of 100,352 bytes, 114 bytes below the limit it set for itself. Names in the core look shortened to stay there (`sCnt`, `ds.k`, `pair2`), and about 1,770 lines of `TileGpuStore.ts` changed along with the loader. Step 2 will not fit. Raise the limit (110 KiB is my own guess) instead of shortening more code.
5. **The browser's cache costs about 100 ms at the start.** Chrome handles several downloads from the same address one after another, and cuts two of the seven off and starts them again. First picture: about 800 ms, or 700 ms without the cache. But the cache helps on a second visit, so this needs a decision, not a quick switch. The existing test cannot see it, because its data does not pass through the cache.
6. **One quote in the report is not from a real run.** It gives the kinds of the unknown lanes as `links` and `content`. The real warning says `by_row` for both. The code is right.
7. `TileGpuStore.ts` line 684 reads `return hasVisible ? false : false;`.

## Not tested

- The full 1.35 billion stars in format 0.2 (no such file yet)
- A real server on the internet
- The square patches in the sky views are still there. They are the same in 0.1 and are part of step 2

My test scripts are in `logs/assets/2026-12-27_loader_review_tests/` (not in git). They use files from my temporary folder for the 0.1 side.
