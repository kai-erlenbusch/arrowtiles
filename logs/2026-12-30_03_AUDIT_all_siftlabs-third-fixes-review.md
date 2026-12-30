---
log_id: 2026-12-30_03
date: 2026-12-30
type: AUDIT
status: completed
scope: [siftlabs, deepgraph, arrowtiles]
---

# Review of the third round of SiftLabs fixes (step 0)

Follow-up to `2026-12-30_02`. I ran my own copy of the prototype on other ports, with my own steps and tables, and compared the counts with DuckDB. Antigravity's folder and its running pages were not touched.

Picture (local only): `logs/assets/2026-12-30_siftlabs_missing_dots_in_bars.png`.

## Short answer

All four fixes work. While testing a larger table I found an older fault that matters more than what was fixed: the first click on Wafer Bars can leave out dots, while the page says that all rows are shown. It is not from this round. The previous version has the same line, and I missed it in the last review.

## The four fixes

| Point | Result |
| --- | --- |
| 1. Selection per tab and table | Fixed. 12 of 12 selections made at the same time in two tabs were right. Three tabs took the notebook in turn 7 times, and the notebook count matched the page each time. The full-screen table holds only the tab's own rows |
| 2. Refused selections | Fixed. 605 rapid selections from three tabs with the notebook open: none refused, none mixed up, slowest 0.11 s. When I forced a failure, the page said "Selection failed … Previous selection kept." and kept the old selection |
| 3. Missing selected dots on the map | Fixed. LMSys: every selected dot is lit after 2 to 3 s, on a slow network (150 ms delay, 2 MB/s) after 9 to 11 s. 9.8 million rows: 1.2 to 4.2 s. Costs below |
| 4. Infinite values, limits, years | Fixed. Infinite values are counted as "Not a number", limits are round, years have no comma. One small fault below |

Earlier checks repeated, all right: a box of 159,943 rows through ten changes of view, 13 cases of quick clicks, a circle in the bars shown on the map, the ring on a table row, tables without coordinates. First click on Wafer Bars with LMSys: 0.6 to 0.7 s.

## New: dots missing in the bars

| Table | Processor | Rows without a place in the bars |
| --- | --- | --- |
| 9.8 million rows (my test data) | normal | 1,332,849 to 1,351,787 (14%), 4 of 4 counted runs |
| LMSys | normal | 0 (1 run) |
| LMSys | slowed to 1/4 | 509,713 and 520,237 (18%), 2 of 2 runs |
| LMSys | slowed to 1/6 | 947,507 (33%); with a selection 428,526 (15%) |

The page still says "9,800,000 of 9,800,000 rows". The number at the end of each bar is right, but the bar has gaps. They do not close by themselves. Grouping by another column and back fills them.

**Cause.** `PMTilesClient.ts` (SiftLabs copy, line 4275) protects the loaded tiles for a fixed 300 ms after the dots have been placed. If switching to the bars takes longer, the map view is still active and removes tiles it does not need. The page loads them again, but does not place their dots again, so their position is empty (`NaN`). In one traced run all 258 affected tiles went through exactly this order, and none of the others did.

**Proof.** In my copy I changed only 300 to 8000: 0 rows missing with the 9.8 million rows and with LMSys at 1/4 and 1/6. My copy was then set back. A longer time is not the fix, since a slower computer would run into it again.

This code is only in the SiftLabs copy of the engine, not in deepgraph.

## Smaller points

- A chosen group always loads the whole map: 22.0 MB for LMSys (the report says about 15.5 MB), even for 6,076 rows. With 9.8 million rows it is 94.8 MB (the report calculated about 55 MB). The file already stores the number of rows per group for each tile, so tiles without the group could be skipped.
- The first selection on a fresh page sometimes freezes the picture for 0.8 to 1.9 s. It also happened once with the background loading switched off. I do not know the cause.
- In number columns with whole numbers the last small bar covers one value more. Evenly spread years give about 2,800 per bar, the last one 3,374.

## Suggested fixes

1. Keep the tiles until the bars are really the active view, not for a fixed time.
2. If a tile is loaded again while the bars are shown, place its dots again.
3. Count "… of … rows" from the dots that have a place, so the page cannot claim more than it shows.
4. Later: use the stored group counts to load only the tiles that hold the chosen group.
5. Give the last small bar the same width as the others.

**Done when** (my own proposals): after the first click on Wafer Bars, no row is without a place, with a table of about 10 million rows and with LMSys at normal, 1/4 and 1/6 processor speed, three runs each, with and without a selection.

## Not checked

- Tables above 10 million rows, and graphics memory.
- deepgraph `6c3dca1`. Its folder has uncommitted changes again, so work there is still going on.
