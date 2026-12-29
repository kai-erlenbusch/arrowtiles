---
log_id: 2026-12-29_02
date: 2026-12-29
type: AUDIT
status: completed
scope: [deepgraph, arrowtiles]
---

# Review of "any number as light" (deepgraph `2130c30`)

Antigravity carried out plan `2026-12-28_04`. I read the commit, ran it in my own copy and compared it with DuckDB on the source tables. The deepgraph folder was only read. Besides LMSys and Gaia I used made-up ordinary tables: 1.5 million shop sales, a filled map, a survey with whole numbers, 3,000 rows, and rows stacked on five exact places.

- **The plan is carried out and the numbers hold.** Six of its seven points pass in my checks.
- **Colours still mislead.** Two areas with the same number of rows look different if one legend colour is lighter. On a white background dark legend colours come out pale.
- **Row filters switch the correction off.** So does a number column without sums in the file. Nothing on screen says so.

A trial in my copy fixes both problems: `logs/assets/2026-12-29_brightness-from-count-colour-from-legend.patch` (64 changed lines, local only). Picture: `logs/assets/2026-12-29_equal_rows_look_equal.png`.

## The seven points

| Point | My result |
| --- | --- |
| 1. Totals within 0.5% | Holds. LMSys rows -0.01% and +0.15%, tokens -0.02% and +0.31% (few and many rows loaded). Shop sales 0.00% and +0.06%, revenue with empty values and outliers -0.03% and +0.06% |
| 2. No square in the topics overview | Holds, and none when zoomed in. The old look shows one |
| 3. Gaia within 1 of 255 steps | Holds. Seven places and the full sky: 0.00 to 0.41 on average. Triangulum, which they did not test: 0.52; its brightest dots lose a one-pixel rim, no dot disappears. Temperature, speed and the colour-brightness diagram: no pixel changed |
| 4. Omega Centauri in half the time | Holds. 52 ms before, 17 to 19 ms now. Large Magellanic Cloud 45 to 47 ms before, 28 ms now |
| 5. A category reaches its legend colour | **Only on dark, for one colour.** See problem 1 |
| 6. No star words in the engine | Holds |
| 7. Recovery after a 6 s failure | Holds on Gaia (56 areas), LMSys and the filled map: about 15 s later the picture is the same as without a failure |

Also fine:

- Two halves of a box selection add up to the whole (1,906,025 rows).
- Changing colour, background or selection and going back gives the same picture. After changing the axes and back, single pixels differ by at most 2 of 255, because the automatic brightness keeps its last value when the new one is within 5%.
- Lone rows at the edge stay visible.
- Type check passes, 74 of 74 unit tests, and 31 of 31 browser tests. Test "Step 2A.1 Hardening Proof" failed once while three test groups ran side by side and passed twice alone.

## Problems, most important first

### 1. Equal numbers of rows do not look equal

A row's light is the lightness of its legend colour. I made a map with 600,000 blue rows on the left and 600,000 orange rows on the right, evenly spread. "Cover" is how far the area moves from the background to the legend colour.

| | Blue covers | Orange covers |
| --- | --- | --- |
| `2130c30`, dark | 0.47 | 0.73 |
| `2130c30`, white | 0.28 | 0.76 |
| My trial, dark and white | 0.44 | 0.44 |

On white the strongest blue is `130, 191, 255`; the legend says `78, 121, 167`. In the topics map on white, the blue and green topics turn pale. The old look did not have this problem.

Their test looks for the best-matching pixel of a single category on dark, with fixed brightness. That cannot show it. My point 5 in the plan was too loose to ask for more.

**Trial:** keep a fourth number per pixel, the weight. Brightness comes from the weight, colour from the average legend colour. Gaia does not use it: four places stay within 0.06 of 255 steps on average. Omega Centauri takes 17.9 ms against 17.6, the Large Magellanic Cloud 28.8 against 28.0. It needs 16 instead of 12 bytes per pixel. How strong the brightness should be (exponent 0.55) is my own guess and a matter of taste.

### 2. A row filter or a missing sum switches the correction off

| View | Light drawn, of the true total | Light in the wrong place | With my trial |
| --- | --- | --- | --- |
| Shop sales, items 1 to 3 | 8.3% | 9.5% | 99.9%, 1.4% |
| LMSys, turns 1 to 3 | 19.3% | 13.6% | 99.8%, 2.3% |
| Items as light, no sums in the file | 8.3% | 9.7% | 100.2%, 1.4% |

"In the wrong place" compares 1,440 blocks of the screen with the true counts. Automatic brightness hides the low total, but single blocks are up to 4.7 times too bright. With `--area auto` a file has sums for one column only, so most number columns are affected. Without `--area` a 0.2 file has no counts or sums at all, and that is the default outside the Gaia preset.

**Trial:** use the row counts, which are in every file built with `--area auto`, as the factor. This is an estimate: it is fair because rows are in random order, which the engine already checks for.

The plan left filters open. This closes that point.

### 3. Many rows on one exact place

With 45% of the rows on five exact places, the light in the wrong place is 21.5% (few rows loaded). A few neighbours of such a place shine up to 53 times too bright. Only one row per zoom level is loaded for such a place, and its light goes to whatever lies nearby. With many rows loaded a stacked pixel is also full, so 15% of the total is missing; that cannot be seen. I have no tested fix.

**Corrected the same day:** I first wrote that maps with addresses rounded to a city centre look like this. I had not tested that, and it is wrong for two realistic made-up tables of 1.2 million rows with 300 cities of very different sizes. The totals there are within 0.1% to 0.3%:

| Table | Light in the wrong place, few rows loaded | Many rows loaded | Worst place |
| :-- | --: | --: | :-- |
| 60% of the rows on city centres, the rest spread around them | 2.7% | 1.2% | about 1.5 times too bright |
| 45% on city centres, the rest evenly over the country | 6.0% | 1.2% | about 4.5 times too bright |

So only extreme tables are clearly wrong. Giving each busy cell its own factor hardly helped (6.0% became 5.7%), and in the extreme table it made the total 45% too bright.

### 4. The size limit

The package is 166 bytes under its own limit of 98 KiB. To get there, many `private` markers were removed. The trial will not fit. Raise the limit instead of squeezing the code further.

## Not checked

Screens with double resolution, their marimo test and their heavy memory test, and the claimed 4.8 ms for LMSys. The trial was not tested with the smooth version of a number colour (`sampleGain: false`).

## Proposed next step for deepgraph

Problems 1 and 2, with these checks:

1. Two halves with equal rows and different legend colours cover the same, within 0.02, on dark and white. Test at least blue and orange.
2. On white, a full area reaches the legend colour, not a lighter one.
3. With a row filter, and with a number column without sums, the total is within 1% of DuckDB.
4. Gaia pictures and times stay as they are.

The limits are my own proposals.
