---
log_id: 2026-12-30_05
date: 2026-12-30
type: AUDIT
status: completed
scope: [siftlabs, deepgraph, arrowtiles]
---

# Review of the fourth round of SiftLabs fixes (step 0)

Follow-up to `2026-12-30_03`. I ran my own copy of the prototype on other ports, with my own steps and tables. Antigravity's folder and its running pages were not touched.

This time I did not trust the page's own counter. I read the position of every dot back from the graphics card and checked three things: does every row have a place, do two dots share one place, and does each bar hold as many dots as its number says.

## Short answer

All four fixes work. No dots are missing in the bars any more, up to 9.8 million rows. I found two older faults that are still open, and the limit is now at about 20 million rows.

## The four fixes

| Point | Result |
| --- | --- |
| 1. All dots after the first click on Wafer Bars | Fixed. 20 of 20 first clicks complete: 9.8 million rows at normal and 1/4 processor speed, LMSys at normal, 1/4 and 1/6, with and without a selection. No two dots on one place, all bar numbers right |
| 2. Tiles loaded again while the bars are shown | Fixed. I removed 40 tiles, the first tile and all tiles of zoom 1 and 2, with both tables. All dots came back in the right bar and colour |
| 3. "… of … rows" counts dots with a place | Fixed. The counter matched the graphics card every time, also when I spoiled 25,000 rows on purpose. It costs 0.03 to 0.15 ms per frame |
| 4. Same width for the last small bar | Fixed. 20 kinds of whole-number columns, among them negative numbers, gaps, one very large value and large ids: all counts as in DuckDB. Only the very large ids (9 quadrillion) have bars of 100 and 101 values. But see the height below |

Interrupting also works. 11 chains such as bars, map after 0.3 s, bars again, or another group while loading, all ended complete.

Earlier checks repeated, all right: a box of 159,943 rows through ten changes of view, 10 cases of quick clicks, a circle in the bars shown on the map, the ring on a table row, 282 rapid selections from three tabs (none refused, none mixed up). Selected dots on the map are all lit after 2.6 to 2.8 s with LMSys and about 4.1 s with 9.8 million rows.

## Speed and memory

Time from click to "ready", old and new version in turns:

| Table | Processor | Before | Now |
| --- | --- | --- | --- |
| LMSys | normal | 0.60 to 0.77 s | 0.74 to 0.85 s |
| LMSys | 1/4 | 2.1 to 2.3 s | 4.4 to 5.0 s |
| 9.8 million rows | normal | 2.4 to 2.8 s | 3.1 to 3.5 s |

The old version was faster partly because it dropped tiles. At 1/4 speed the 9.8 million rows need 25 to 30 s, measured while a second test was running.

Graphics memory stays level when switching back and forth: at most 74 MB with LMSys and 241 MB with 9.8 million rows.

## Still open

**1. One failed request, and the page says "Loading …" for good.** I answered a single request with an error (503) right after the click on Wafer Bars. The page kept saying "Loading & placing all 2,835,490 messages …", the button Wafer Bars was on, but the map was still shown. No message, no second attempt. After clicking Map and then Wafer Bars again it works. The previous version does the same, and I had not tested it.

**2. The last small bar is drawn too high.** With years from 1971 to 2020 the last bar holds 562 rows, the others 2,810, but all have the same height. With numbers from 1 to 100 it is 281 against 2,810. The code (`cov` in `server.py`) divides by the part of the bar that has values. The number in the tooltip is right, the picture is not. This also affects columns with decimals, and the previous version did it too. Picture (local): `logs/assets/2026-12-30_siftlabs_last_small_bar.png`.

**3. Limit at about 20 million rows.** The page keeps at most 2,048 tiles. My table with 24 million rows needs 2,180:

- Two of three first clicks took 65 s before anything appeared, the third 21 s. Changing the group took 61 s.
- 3.3 to 3.4% of the rows are missing. The page says so, which is good.
- The numbers at the bars count only part of the rows: 6,885,638 for "Food", in truth 7,186,894.
- About 90,000 dots share a place with another dot in the first grouping.

The number of tiles is known from the file before loading. The limit could follow it, or the page could say at once that the table is too large.

**Small:** a column of years without "year" in its name, such as "Founded", shows 1,971 with a comma.

## Suggested fixes

1. Try a failed request again a few times. If it still fails, say so, go back to the map and set the button back.
2. Draw the small bars by their number of rows.
3. Set the tile limit from the number of tiles in the file. If the table is too large for it, say so at once instead of waiting 60 s, and take the bar numbers from the stored counts.

**Done when** (my own proposals): after one failed request the bars still appear, and with a server that stays down a message appears within 10 s and the map stays usable; a bar with a fifth of the rows is a fifth as high; 24 million rows are shown completely, or the page says within 2 s that it cannot.

## Not checked

- Tables above 24 million rows, and other computers.
- Failed requests while changing the group inside the bars.
