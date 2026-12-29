---
log_id: 2026-12-29_05
date: 2026-12-29
type: AUDIT
status: completed
scope: [deepgraph, arrowtiles]
---

# Review of equal colours and filtered light in deepgraph (`b9434ff`)

Follow-up to `2026-12-29_02` (review of `2130c30`) and Part 1 of the plan `2026-12-29_03`. I ran old and new in my own copies, read the light per pixel back from the graphics card, and compared it with DuckDB on the source tables. All pictures 960 x 600 unless noted.

## In short

- **The three problems it set out to fix are fixed.** Equal rows look equal, colours match the legend on white and dark, and filters keep the right density.
- **Gaia is unchanged** in every mode and place.
- **One new problem: dense places lost their detail.** On the topic map 18% of the drawn pixels, with 73% of the rows, now have exactly the same brightness. In the old look it was 0.2% and 5%. One factor causes most of it.
- **One older problem is now easier to see:** a number colour can turn grey, a colour the scale does not have.
- Two points of Part 1 are still open: `getDensityInfo()` and one shared rule.

Recommendation: fix the brightness factor before anyone judges the look by eye.

## What holds

| Check | Before (`2130c30`) | Now (`b9434ff`) |
| --- | --- | --- |
| Equal rows, blue and orange, dark | cover 0.47 and 0.73 | 0.60 and 0.60 |
| Equal rows, blue and orange, white | 0.28 and 0.76 | 0.60 and 0.60 |
| Number colour (viridis), dark purple to yellow, dark | 0.24 to 0.47 | 0.58 to 0.60 |
| Closest pixel to the legend colour on white | 88 steps away (blue) | 0 to 1 step |
| Shop sales, items 1 to 3: total against DuckDB, light in the wrong block | 8.3%, 9.5% | 99.9%, 1.4% |
| LMSys, turns 1 to 3 | 19.3%, 13.6% | 99.8%, 2.3% |
| Items as light, without stored sums | 8.3%, 9.7% | 100.2%, 1.4% |

- **More filters**, at normal detail: revenue as light with a filter 100.4% (1.8% in the wrong block), tokens as light with a filter 100.1% (1.6%), rare rows 99.8% (1.4%), a list of row numbers 100.1% in total.
- **With only 25,000 rows loaded** the total stays within 0.5%, but 2 to 6% of the light is in the wrong block. Revenue with a filter was 5.3% too high. That is within what chance allows: with so few rows the typical error is about 3%, because a few sales are very large.
- **Two zoomed-in cases miss the plan's 3% limit:** sales above 200 (total 101.4%, 4.5% in the wrong block, 125,000 rows loaded) and a country map with uneven towns (100.5%, 4.5%, 225,000 rows). The factor comes from all rows, so it is only an estimate where the filtered rows are spread differently. That is no fault, but it is what `getDensityInfo()` should say.
- **Several actions in a row** give exactly the same picture as going there directly, to the pixel: filter on and off, filter, zoom away and back, four quick filters, change of number column, row list on and off.
- **Gaia:** 28 pictures: light, temperature and speed for the full sky and eight places (among them Andromeda, Triangulum, both Magellanic Clouds, Omega Centauri and 47 Tucanae), and the HR diagram. 24 are identical; the largest average difference is 0.46 of 255 steps (Large Magellanic Cloud).
- **Speed**, best frame, versions taken in turns: Large Magellanic Cloud 27.3 ms (before 27.4), Omega Centauri 17.3 (17.5), topic map 8.2 (7.2), zoomed in 17.3 (14.7), with a filter 14.1 (12.7). So ordinary tables take 11 to 18% longer per frame. The likely reason is the fourth number per pixel; I did not measure the parts separately. It still allows more than 50 frames per second here.
- **Double and larger screens** (up to 3840 x 2400) give the same total within 0.03%.
- **Their own tests pass in my copy:** type check, 75 of 75 unit tests, 37 of 37 browser tests including marimo, 3 of 3 memory tests on the full Gaia file. The package is 332.0 KiB, 98.8 KiB compressed.

## Problem 1. Dense places lost their detail (new)

Brightness is now `1.22 * T^0.55`, cut off at 1. `T` is the stretched row count, so everything above `T = 0.70` gets the same full colour. The factor 1.22 was added as "Vibrant Coverage Curve"; my trial in `2026-12-29_02` did not have it.

I drew all rows in one white colour and looked at the fullest tenth of the pixels:

| Table | Differences in rows per pixel there | Old look: brightness | Before | Now | Trial: 1.0 instead of 1.22 |
| --- | --- | --- | --- | --- | --- |
| Topic map | x6 | 0.60 to 0.79 | 0.69 to 0.94 | 1.00 to 1.00 | 0.90 to 1.00 |
| Zoomed in | x4 | 0.69 to 0.89 | 0.60 to 0.99 | 1.00 to 1.00 | 0.83 to 1.00 |
| Zoomed in deeper | x3 | 0.38 to 0.86 | 0.67 to 0.98 | 1.00 to 1.00 | 0.89 to 1.00 |
| Shop sales | x21 | 0.83 to 1.00 | 0.57 to 0.94 | 1.00 to 1.00 | 0.81 to 1.00 |

Pixels at the limit, and the rows they hold:

| Table | Old look | Now | Trial |
| --- | --- | --- | --- |
| Topic map | 0.2% (5% of rows) | 18.4% (73%) | 2.0% (20%) |
| Zoomed in | 0.1% (1%) | 11.3% (33%) | 2.4% (11%) |
| Shop sales | 1.5% (23%) | 10.0% (63%) | 0.8% (21%) |

With 1.0 equal rows still cover the same (0.49 and 0.49), a full area still reaches its legend colour, and the pictures show folds and cores again. The picture is a little paler; that is a matter of taste for the owner. The 1.0 is the value I tried, not a proven best value, and I did not run their tests with it.

Picture: `logs/assets/2026-12-29_b9434ff_trial_dense_places.png` (local).

## Problem 2. A number colour can turn grey (older)

Where many rows share a pixel, the new look averages their **colours**. With a colour scale from dark purple over green to yellow, the average is grey. The shop sales, coloured by items (1 to 9, average 2.9), show grey (93, 109, 103). The old look averages the **values** and then looks up the colour: blue (55, 76, 129), which is right for 2.9.

So one cannot read the value from the legend. This was already so in `2130c30`; there the picture was only paler.

Possible fix: for number columns, store the sum of the position on the scale instead of three colour channels, and look up the colour of the average at the end. There is room, because the four numbers per pixel exist now. The old look already does it this way. I have not tried this in the new look.

## Limit: the smooth version with a filter (older)

With `sampleGain: false` a filter still shows only the loaded rows: 8.3% of the light for shop items 1 to 3, 19.3% for LMSys turns 1 to 3, with 10 to 14% in the wrong block. Ordinary tables use the corrected version by default, so this only concerns those who switch it off, and files sorted by a column, where the correction cannot work. Equal colours do hold there (0.50 and 0.50). `getDensityInfo()` should answer `loaded rows only` in this case.

## Still open from Part 1

- **`plot.getDensityInfo()` and its event** do not exist yet. Without them an app cannot say whether a picture is exact, an estimate, or only the loaded rows.
- **One rule in one place:** whether the correction applies is still decided separately in `RenderLoop.ts`, `ViewerLayer.ts` and `ComputeRasterizer.ts`.

Antigravity worked from the review `_02`, which did not ask for these two. They are open, not forgotten.

## Not checked

- Other computers and graphics cards: everything ran on this laptop's Intel graphics.
- Text categories with a palette of one's own: my test found no setting for it, so the colour pair is always the default blue and orange.
- Their test on the 1.35 billion star file for speed and picking (`crucible-1b`). It needs the full file and is not part of their normal run.

## Proposed next step

For Antigravity, in this order: the brightness factor, the average of values for number colours, then `getDensityInfo()` and the shared rule. Then the owner looks at the pictures.

Checks for it: in the table above, the brightness of the fullest tenth must again rise clearly from thin to dense, and at most 3% of the pixels may sit at the limit (my own proposal). Shop sales coloured by items must show the colour of the average value, within 10 steps (my own proposal). Equal rows, filters and Gaia as now.
