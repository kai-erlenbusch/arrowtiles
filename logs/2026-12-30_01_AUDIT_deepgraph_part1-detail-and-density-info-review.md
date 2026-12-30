---
log_id: 2026-12-30_01
date: 2026-12-30
type: AUDIT
status: completed
scope: [deepgraph, arrowtiles]
---

# Review of dense places, number colours and `getDensityInfo()` in deepgraph (`0ec17e7`)

Follow-up to `2026-12-29_05` (review of `b9434ff`) and Part 1 of the plan `2026-12-29_03`. I ran the new version in my own copy, read the light per pixel back from the graphics card, and compared it with DuckDB on the source tables. All pictures 960 x 600 unless noted.

## In short

- **Both picture problems are fixed.** Dense places show their detail again, and number colours show the true average.
- **Nothing else changed for the worse:** equal rows, filters, chained actions and Gaia hold.
- **`getDensityInfo()` works in the normal cases, but can say "exact" when it is not.** If the counts cannot be downloaded, it still says "exact" while only 35% of the rows are on screen.
- **It is too careful with small tables:** all rows on screen, and it still says "loaded rows only".
- **Not checked:** speed, the memory tests on the full Gaia file, and marimo. The laptop ran on battery and was nearly empty.

Recommendation: fix the two points in `getDensityInfo()` first, then start Part 3.

## What holds

**Dense places.** All rows drawn in one white colour, the fullest tenth of the pixels from thin to dense:

| Table | Brightness, `b9434ff` | Brightness now | Pixels at the limit, before | Now |
| --- | --- | --- | --- | --- |
| Topic map | 1.00 to 1.00 | 0.90 to 1.00 | 18.4% (73% of the rows) | 2.0% (20%) |
| Zoomed in 8x | 1.00 to 1.00 | 0.83 to 1.00 | 11.3% (33%) | 2.4% (11%) |
| Zoomed in 30x | 1.00 to 1.00 | 0.89 to 1.00 | 16.5% (42%) | 4.1% (15%) |
| Shop sales | 1.00 to 1.00 | 0.81 to 1.00 | 10.0% (63%) | 0.8% (21%) |

These are the values of my trial. Zoomed in 30x it is slightly over my own limit of 3%. I see no need to act on that.

**Number colours.** For every block of 20 x 20 pixels, the place on the colour scale compared with the true average:

| Case | Off by, middle / 95% of the blocks, in colour steps of 255 |
| --- | --- |
| Shop sales by items, normal detail | 0 / 1 |
| The same with only 25,000 of 1.5 million rows loaded | 1 / 7 |
| The same, smooth version (`sampleGain: false`) | 0 / 1 |
| Items as colour, revenue as light | 4 / 18 |
| Half of the values empty | 0 / 8 |
| LMSys tokens and turns, three colour scales | 0 / 0 to 11 |

- The colour drawn matches the scale at that value within 1 step (turbo: 2, at most 6 for 99% of the pixels).
- Pixels with only empty values are neutral grey (107, 107, 117). Empty values do not shift the average of the others.
- Items with revenue as light is less exact, because a few large sales decide the average of a block. That is chance, not a fault.

**Equal rows** cover the same: 0.493 and 0.494 on dark, 0.493 and 0.492 on white. The nearest pixel is 0 to 1 step from the legend colour.

**Filters** give the same numbers as in `b9434ff`: totals 99.5 to 101.4% of DuckDB in 13 cases. Only revenue with a filter and 25,000 loaded rows is higher (105.3%, as before; 100.1% at normal detail).

**Several actions in a row** give exactly the same picture as going there directly, in 4 of 4 cases.

**Gaia:** 28 pictures (light, temperature and speed for the full sky and eight places, and the HR diagram). 26 are identical to `b9434ff`. Carina and the Large Magellanic Cloud in light differ by at most 2 of 255 steps.

**One shared rule:** `RenderLoop.ts`, `ViewerLayer.ts` and `ComputeRasterizer.ts` now all call `evaluateAreaDensityPlan`. One small copy is left: which `sampleGain` applies by default is written twice in `TileGpuStore.ts` (lines 662 and 724). They agree today.

**Their tests in my copy:** type check, 77 of 77 unit tests, 17 Python tests (1 skipped), package 339.2 KiB. Browser tests: 34 of 36 at the first try.
- The click test failed once while three test runs shared the graphics chip. Alone it passed 3 of 3 times, on both versions.
- One speed limit failed: Omega Centauri 47 ms against 40 ms. On a nearly empty battery that says nothing. It must be repeated plugged in.

## Problem 1. "exact" although the counts are missing

`getDensityInfo()` looks at what the file **could** offer, not at what is on screen. I let the server refuse the pieces with the counts:

| Case | It says | On screen |
| --- | --- | --- |
| Shop sales, normal | `exact` | 525,000 of 1,500,000 rows, no counts |
| Smooth version | `exact` | the same |
| Average view (`mean_field`) | `exact` | 25,000 rows, no counts |
| Table with a filter | `estimate` | 347,211 of 1,200,000 rows, not scaled up |

No event is sent either, so an app cannot notice. The engine itself knows it: it writes "Area piece failed" to the console and tries again later.

It is the same, for a shorter time, while the counts are still loading. With a slow connection (250 ms per request) it said "exact" for about 0.9 seconds before the counts were on screen, for part of that with no rows at all.

This matters because the point of `getDensityInfo()` is that people can trust it.

Possible fix: say `exact` or `estimate` only when the counts are really in use (`matchActiveAreaData` already finds that out for drawing). Otherwise `loaded_only` with a new reason, one for "still loading" and one for "could not be loaded", and send the event when it changes. I have not tried this.

## Problem 2. Too careful when every row is on screen

A table with 3,000 rows, all loaded and drawn:

| File | It says | True |
| --- | --- | --- |
| 0.1, or 0.2 without counts | `loaded_only` | every row is on screen |
| 0.2 with a filter | `estimate` | 679 rows, exactly the number DuckDB gives |

An app that shows a warning for these would warn on most small tables. My plan did not mention this case, so it is a gap in the plan, not a mistake by Antigravity.

Possible fix: if `loadedRows` equals `totalRows`, answer `exact` with a reason such as `all_rows_loaded`, also with a filter, other axes or the points view.

## Older point that belongs in Part 3

By default a number colour runs from the smallest to the largest value. For LMSys tokens that is 1 to 8,113, but 99% of the conversations have at most 606. The average is at 1.4% of the scale, so the whole map is one purple. The colours are right, but show nothing. "The good look by default" should choose a better range, for example up to the 99% value. The file does not store that value today, so this needs a small addition in ArrowTiles or an estimate from the loaded rows.

## Not checked

- Speed. Antigravity gives no frame times for ordinary tables in its walkthrough. `b9434ff` was 11 to 18% slower there than the version before.
- `gpu-vram-lifecycle` (needs the full Gaia file) and `marimo-anywidget`.
- Other computers and graphics cards.

## Order from here

1. `getDensityInfo()`: both problems above, with a test that refuses the counts.
2. Speed, memory and marimo tests, plugged in.
3. Then Part 3. Part 4 (splitting the large files) comes after that, as planned.

Picture: `logs/assets/2026-12-30_0ec17e7_before_after.png` (local).
