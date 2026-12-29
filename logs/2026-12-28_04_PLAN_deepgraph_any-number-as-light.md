---
log_id: 2026-12-28_04
date: 2026-12-28
type: PLAN
status: pending-approval
scope: [deepgraph, arrowtiles]
---

# Make the new look work for any data, not only for stars

The new look (step 2C) took a day and today only works for Gaia: it needs brightness on a logarithmic scale, as star magnitudes are. The owner wants a data agnostic engine. This plan turns the look into a general feature. **It is tested on LMSys in my own copy. Nothing in the deepgraph repository was changed.**

- Working patch against `2c65921`: `logs/assets/2026-12-28_any-number-as-light.patch` (9 files, +139 / -37 lines, applies cleanly).
- Test file: `logs/assets/v02_test_files/lmsys_light.arrowtiles` (2.8 million messages, 25 MB, no texts).
- Picture: `logs/assets/2026-12-28_lmsys_today_vs_new_look.png`.

The patch is a proof. Take over the ideas and tidy the code.

## What it becomes

One engine feature: **light adds up, and the brightness sets itself.** What counts as light is the app's choice:

| Light | Setting | Example |
| --- | --- | --- |
| Every row counts 1 | no `size` column | Where are most messages? |
| A plain number | `size` column, no `pow10` | Where is most of the text? |
| A number on a log scale | `size` column and `pow10` | Stars, as today |

The colour can be a number or a category.

## Results

**The amounts are right.** Light on screen in the LMSys overview against the file:

| | Rows loaded | On screen | File |
| --- | ---: | ---: | ---: |
| Every message counts 1, hidden ones as smooth cells | 25,000 | 2,835,508 | 2,835,490 |
| The same | 458,389 | 2,834,902 | 2,835,490 |
| Light is message length (tokens) | 25,000 | 335,002,692 | 335,010,137 |
| The same | 458,389 | 334,778,743 | 335,010,137 |
| Every message counts 1, loaded dots shine for hidden ones | 25,000 | 2,835,467 | 2,835,490 |
| The same | 458,389 | 2,839,340 | 2,835,490 |

**It is faster.** Best time for one frame, versions taken in turns, on battery:

| View | Today's look | New look now | New look with the patch |
| --- | ---: | ---: | ---: |
| Large Magellanic Cloud, 5.5 million stars | 15 ms | 45 ms | 31 ms |
| Omega Centauri, 1.05 million stars | 8 ms | 73 ms | 20 ms |
| LMSys topics, 0.46 million messages | 4 to 7 ms | does not work | 8 to 9 ms |

**Gaia looks the same.** Six places in the new look: on average at most 0.5 of 255 brightness steps different, and practically no pixel by more than 8. Temperature and radial velocity, two places: not one pixel changed. Unit tests 68 of 68, type check, and the browser tests for steps 2A.1 and 2C pass.

## What to change

1. **Read plain weights correctly (a fault today).** `listMode0SplitAreaMatches` treats a weight without `pow10` as `pow10: 1`, so tokens become "10 to the power of tokens". SPEC 7.5.6 says the weight is the value itself.
2. **Accept grids without `split`.** A plain sum needs no split, because nothing limits how bright a row may be.
3. **"Every row counts 1" needs nothing new in the file.** Use the row counts and sums of the colour column's ordinary grid, or of any grid when the colour is a category.
4. **Loaded dots shine for the hidden ones** (`sampleGain`). For each area: all light divided by loaded light, multiplied into the pixels of that area. This works for categories, keeps the grain of real dots and removes the squares in the topics view. **Only for files in random order** (`metadata.priority.kind == "random"`). Gaia is sorted by brightness, so it keeps the smooth cells. The engine should read this from the file; my patch has a switch.
5. **Faster adding.** Each addition first reads the pixel to prevent an overflow. Do that only for additions above 131,072; more than 4,000 smaller ones would have to hit one pixel at the same moment to overflow. With the lower scale for deep views (262,144 instead of 2,097,152) most faint dots skip the check.
6. **Narrower spread:** 2.2 times sigma instead of 3 times, rounded up. The spread is already corrected for what is cut off.
7. **Colours must match the legend.** The palette's screen colours are added up as if they were light, which washes them out. I used `saturation: 2.2` to undo that, judged by eye. Better: convert the palette to linear light first and use 1.
8. **Names.** `splat_linear_flux_star` and "PSF" in the engine should become neutral words. The star settings stay in `apps/gaia/`.
9. **Areas recover after a long server failure.** Not part of the look, but it helps every dataset: point 1 of [`2026-12-28_03`](2026-12-28_03_AUDIT_deepgraph_v02-area-fixes-and-new-sky-look.md).

## Open points

- **Negative numbers** cannot be light. Offer only columns whose `min` in `stats` is 0 or more.
- **`unit`** (the value drawn as brightness 1) only affects number precision. The engine should derive it from `stats`; in my test it was 100 by hand. Check it on a billion rows.
- **`\0plain`** as a key in the list of matches is a shortcut of mine. Other code uses those keys as column names.
- **Row filters** switch the filling off, as today. For random files, the factor per area would still be a fair estimate under a filter. Worth a test later.
- **The ordinary average view stays.** It answers "how long are messages here?"; the new look answers "where are they, and how long?"
- **Not tested:** moving between axes, the library size, speed on mains power, and their other browser tests.
- A faint edge is still visible in the zoomed topics view, much weaker than today's.

## Added after Antigravity's review

Antigravity suggested three improvements. I tested them on LMSys in my copy, same day.

**1. A factor per cell instead of per area: yes, but keep the total.** My patch uses one factor for each part of a tile that is filled in. Zoomed in, 525,000 of 2.2 million messages loaded:

| | Total light | Typical error of a 20 pixel block | Largest false step between neighbouring columns |
| --- | ---: | ---: | ---: |
| One factor per area (my patch) | 100.0% | 3.5% | 3.5% |
| One factor per cell | 102.7% | 2.8% | 2.8% |
| Per cell, smoothed, then scaled to the exact total | 100.0% | 2.5% | 2.0% |

The plain version shows too much light: cells with hidden but no loaded rows give theirs to nobody, and blending between cells adds some. It would fail "Done when" 1. The third version adds up all and loaded light over 5 by 5 cells, pulls cells with few loaded rows towards the factor of the area, and scales the area to its exact total. Code: `sampleGain: 'local'` in `logs/assets/2026-12-28_light-factor-per-cell.patch`. The faint edge gets weaker but does not go away: one side has fewer, brighter dots.

**2. Selections are not brightened twice.** Each pass only touches its own side of the selection. With a rectangle and the rest dimmed, both passes together show 1,905,995 messages; without a selection it is 1,906,011. Keep this as a test, also for a lasso.

**3. Light background: it already draws colour on white, but faint dots turn grey.** The colour is darkened and then also mixed with white. Dividing the colour by its brightness before mixing keeps the hue (`srgbFg / lum`, mixed by `lum`). It then looks right but pale, so sparse dots need a little more strength. The dimmed and selected passes need the same change.

**4. Converting the palette to linear light works.** With `saturation: 1` the LMSys picture looks nearly the same as with my 2.2 by eye. Two cautions: Gaia uses the same colour function with 2.7, so its colours change unless the conversion is a setting or Gaia is tuned again. And the smooth filled cells get their colours in `evaluateWorkerColorRampRgb`, which needs the same conversion.

Picture for 3 and 4: `logs/assets/2026-12-28_legend-colours-and-light-background.png`.

**A limit to state in the docs:** counting rows works with every file built with `--area auto`. Light from a number column needs the sums of that column in the file, and `auto` only adds the colour column.

## Done when

1. LMSys in the new look shows the file's totals within 0.5%, with few and with many rows loaded, by count and by tokens.
2. The topics view shows no square at the overview.
3. The six Gaia places stay within 1 of 255 brightness steps on average.
4. A frame takes at most half the time of the present new look at Omega Centauri.
5. A single category fills an area with the same colour as in the legend.
6. The engine source has no star words, and the Gaia settings live only in the Gaia app.
7. A 6 second server failure ends with the same areas as a run without one.

The limits are my own proposals.
