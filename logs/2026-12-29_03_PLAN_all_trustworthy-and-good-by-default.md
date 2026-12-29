---
log_id: 2026-12-29_03
date: 2026-12-29
type: PLAN
status: approved
scope: [deepgraph, arrowtiles]
---

# Plan: make deepgraph and ArrowTiles trustworthy, good by default, and ready to release

## Context

You asked for a plan for the weak points I named. The core works: totals are within 0.31% of the real numbers, also on ordinary tables. What is left:

1. The picture can mislead without saying so.
2. New users do not get our best version.
3. deepgraph's code is hard to change safely.

**Goal:** someone opens an ordinary table with no settings, gets the good picture, and can trust it. Then we release both together.

I tested the open points before writing this. Three things changed:

| Point | Test | Effect on the plan |
| --- | --- | --- |
| Counts in the file | LMSys, 166 MB: counts add 0.07 MB. Sums for 8 number columns add 1.4 MB (0.8%). No measurable extra time | Switch them on by default |
| "You must make a file first" | The Python package already builds the file from a table. LMSys (2.8 million rows) takes 19 s, 1.5 million sales take 5 s | Smaller problem than I said. Only the defaults need work |
| Many rows on one spot | On two realistic city tables, 1.2% of the light is misplaced at normal detail. Only my extreme example was bad, and a simple fix hardly helped | No fix now. Keep it as a test and state the limit |

## Who does what

- **Antigravity** builds the deepgraph parts on `feat/arrowtiles-v02`.
- **I** build the ArrowTiles parts on `spec/0.2`, and review Antigravity's work after each part.
- Parts 1 and 2 can run at the same time. Everything stays local until you approve the release.

## Part 1. Correct picture (deepgraph)

Guide: `logs/assets/2026-12-29_brightness-from-count-colour-from-legend.patch`. It is tested, but not finished code.

- **Equal rows look equal.** Keep the weight as a fourth number per pixel. Brightness comes from the weight, colour from the average legend colour. File: `src/core/ComputeRasterizer.ts`.
- **Filters keep the right density.** Use the row counts as the factor when rows are filtered, or when a number column has no sums. Files: `src/lib/RenderLoop.ts`, `src/core/ComputeRasterizer.ts`.
- **One rule, one place.** `RenderLoop.ts`, `ComputeRasterizer.ts` and `ViewerLayer.ts` each decide whether the correction applies. Move that into one function that all three call. This belongs here, because the filter fix changes that rule.
- **Say how exact the picture is.** Add `plot.getDensityInfo()` and an event when it changes:
  - `exact`: the file's counts are used
  - `estimate`: a row filter, or a column without sums
  - `loaded rows only`: no counts in the file, or a view that cannot use them

  It also gives the reason. The engine shows nothing itself; apps such as Gaia and SiftLabs show it.
- **Raise the package limit** from 98 to 110 KiB in `scripts/emit_dts.mjs`.

**You look at pictures before we go on.** How bright the new version should be is a matter of taste, and 0.55 in my trial is my own guess.

## Part 2. Counts by default (ArrowTiles)

In `arrowtiles/builder.py` and `arrowtiles/__main__.py`:

- A 0.2 build of an ordinary table stores counts unless you pass `--area none`. This changes the default in `_area_option` for `build_generic`.
- `auto` adds sums for all number columns, the colour column first, up to 16. Today it adds only the colour column. Reuse `_SUMMABLE_TYPES` and the existing `auto` block.
- Check time and memory on the 30 million star file before fixing the number 16.
- Update `docs/SPEC.md` §7.5 (advice only, the format does not change), the help text and `AGENTS.md`.
- 0.1 files must stay identical, byte for byte.

## Part 3. The good look by default (deepgraph)

- In `src/lib/ViewState.ts`, start in the new look if the file has counts, its rows are in random order, and the user set no `pipeline`, `aggregation` or `size`. Otherwise nothing changes. `size` is excluded because today it means dot size, as in the README example.
- `exposure` stays the one brightness setting to know. Move the other 20 or so in `docs/API.md` to a section "Advanced".
- Without WebGPU: a new option `fallbackImage` shows a still picture and a short message instead of only an error (`ViewerLayer.create`).

## Part 4. Tidy up (deepgraph)

No change in behaviour, one file per commit, after Parts 1 and 3 are approved.

- Split the four files over 3,000 lines by topic: `workerCodec.ts`, `PMTilesClient.ts`, `ComputeRasterizer.ts`, `ViewerLayer.ts`.
- Put back the roughly 70 `private` markers.
- Split `tests/arrowtiles-v02.spec.ts` (6,126 lines) by topic.
- **Better tests:** a shared helper compares the light in every block of the screen with the real counts, instead of looking for the best pixel. Use it on ordinary tables, and after one action follows another.

## Part 5. Release both (only after your yes)

1. deepgraph 0.3.0, which reads 0.1 and 0.2 files.
2. ArrowTiles 0.2.0, which writes 0.2 by default. The format is then no longer a draft.
3. `pydeepgraph` 0.3.0, which builds 0.2 files with counts (`python/pydeepgraph/_ingest.py`). Its saved files must not be mixed up with old 0.1 ones.
4. Both READMEs: a small table of which version reads what, and an honest comparison with Parquet using our own numbers.

deepgraph goes first, because released versions cannot read 0.2 files. Before any push I search the logs for private details.

**Until then this work is only on this laptop, as far as I know.** Pushing the branches early would be a backup, but needs your separate yes.

## Done when

The limits are my own proposals.

1. Two areas with equal rows but blue and orange legend colours cover the same, within 0.02, on dark and white.
2. On white, a full area reaches its legend colour, not a paler one.
3. With a row filter, or a number column without sums, the total is within 1% of DuckDB, and at most 3% of the light is in the wrong block.
4. `getDensityInfo()` gives the right answer for: counts, filter, missing sums, a 0.1 file, and other axes.
5. A 0.2 build with no other options has counts. LMSys grows by less than 2% in size and 10% in build time.
6. `Deepgraph.create({ url })` on that file shows the new look. A 0.1 file looks exactly as before.
7. Gaia: every mode and all eight places within 1 of 255 steps on average, and no slower.
8. After Part 4, no pixel changes in any reference picture.

## How it is checked

- **ArrowTiles:** the full pytest suite, `arrowtiles validate` on every new file, and new cases in `tests/test_v02_builder.py` for the defaults, the 16 columns and `--area none`.
- **deepgraph:** type check, unit tests and browser tests. "Step 2A.1 Hardening Proof" runs alone, because it failed once when the laptop was busy.
- **My review after each part:** my own copy, DuckDB as the truth. Tables: LMSys, shop sales, the filled map, the survey, both city tables and Gaia. Also what I missed this time: screens with double resolution, their marimo test and their memory test.

## Not in this plan

SiftLabs, marimo, 3D, links and text lookup, tables without a map, changing single rows in a file, and the full Gaia file in 0.2. Links and text lookup would be my next step after the release.

## Order

1. I save this plan in `logs/` and commit it locally.
2. I give you the text to paste to Antigravity for Part 1.
3. I start Part 2.
