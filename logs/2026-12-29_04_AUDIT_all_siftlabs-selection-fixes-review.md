---
log_id: 2026-12-29_04
date: 2026-12-29
type: AUDIT
status: completed
scope: [siftlabs, deepgraph, arrowtiles]
---

# Review of the five selection, marimo and speed fixes in SiftLabs (step 0)

Follow-up to `2026-12-29_01`. I ran my own copy of the prototype on other ports, used it in the browser with my own steps and tables, and compared the counts with DuckDB on the source tables. Antigravity's folder and its running pages were not touched.

Picture (local only): `logs/assets/2026-12-29_siftlabs_second_check.png`.

## Short answer

The five fixes work. Selections now survive every normal change of view, and every count I compared equals DuckDB. Five problems are left. Two of them put a wrong picture or wrong names on the screen, and both come from one cause: a second click before the first one has finished.

## The five points from the last review

| Point | Result |
| --- | --- |
| 1. Selection survives other views | Yes. A box of 159,943 rows (DuckDB: the same) stayed through bars, two other groupings, "Same length", back to the map, zoom, full-screen table and full-screen canvas. In the bars, exactly the selected dots are lit. After zooming in, newly loaded dots are lit too |
| 2. Marimo equals the page | Yes, with one tab. Music table 1,984; my CSV and Parquet tables with spaces, quotes, dates and missing values |
| 3. First click on Wafer Bars | Ready in 0.7 to 0.8 s, dots at rest after 2.7 s, 5 requests, 14 MB. Before: about 10 s and 1,600 requests. With a selection 1.0 to 1.4 s |
| 4. Two tabs | The pages are no longer mixed. Marimo still is, see problem 5 |
| 5. Table with only numbers | Opens. The ranges are in the wrong order, see problem 4 |

The small items also work: a click on a map name selects its rows, column roles can be changed (tested: a number as category, a column left out), and files outside the page's folder are not handed out.

## What is still wrong

**1. A second click before the first has finished gives a wrong screen.** Two cases, both seen in the picture:

- First click on Wafer Bars, then Map at once (60 ms in my test): "Map" is active, but the bars stay on screen with map names on top. A box drawn there finds 0 rows, because it is read as map coordinates.
- Change "Group by" to Flagged and at once back to Topic (40 ms): the bars show topics, but are named "No" and "Yes" with the counts of Flagged.

It only happened when a view or grouping was loaded for the first time. Later switches, 60 to 600 ms apart, were all right. My clicks were faster than a person's, but the first load took about 0.8 s here, and a slow network makes that window longer.

Cause: `applyMapView` and `applyWaferBarsView` in `web/siftlabs.ts` run side by side, and the one that finishes last wins. Selections already have a counter that prevents this (`stateEpoch`); the views do not.

**2. A selection can be invisible on the map.** I circled 6,518 rows in the bars and went to the map: all grey, 0 lit. The zoomed-out map holds 458,389 of the 2,835,490 dots, and none of the selected rows were among them. The page says nothing about it.

**3. A click on a table row throws the selection away.** The table says "click a row to highlight its dot". With 159,943 rows selected, one click left 1 row selected. On the map its dot was not visible either, for the reason in problem 2.

**4. The small charts for number columns say nothing.** They cut every column at the same four points (20%, 50%, 60% and 80% of the rows). So nearly every column shows the same bars: 20, 30, 10, 20 and 20%. My test temperatures are spread evenly, and the chart still shows a peak. It was already like this in the earlier version; I missed it.

The new ranges for number-only tables have the same weakness: four ranges with 25% of the rows each, so always four equal bars. They are also sorted by count and name instead of by value ("14.9 – 22.3, 22.3+, 7.31 – 14.9, < 7.31").

**5. One notebook follows all tabs.** Antigravity said so itself. After a change in another tab, the first tab showed "selected = 30,847 messages" above a notebook that showed 4,027 earthquakes. This is acceptable in a prototype if the page says so.

## Suggested fixes

1. Give views the same counter as selections: after every wait, stop if a newer view was asked for. Set names, bars and encoding together, in one step.
2. On the map, load the tiles that hold selected rows. Until that works, write it down, for example "0 of 6,518 selected dots are loaded, zoom in to see them".
3. A row click only marks that dot (ring) and keeps the selection.
4. Small charts: ranges of equal width with round limits, at most about 20. Ranges for grouping: also equal width, sorted by value, with the outliers in the last range.
5. If the notebook belongs to another tab, show a short notice above it with a button "Use this tab".

## Done when

The limits are my own proposals.

- First Wafer Bars click followed by Map after 50, 200 and 500 ms, also with a slowed network: the active button, the picture and the names agree. The same for two new groupings in a row.
- 6,518 rows circled in the bars: on the map either their dots are lit, or the page says how many are missing.
- A row click leaves the selected count unchanged.
- For an evenly spread column all bars of the small chart are within 10% of each other. Ranges appear from low to high.

## Not checked

A slow network, tables larger than LMSys, frame rate on the graphics card (my browser had no screen), the invoices example, and one 2.2 s freeze on a first Wafer Bars click with a selection. It did not come back in five repeats.

## For the design talk

Seen while testing, not faults:

- Selected rows lie scattered along a bar. Gathering them at the start of each bar would show at a glance how much of the bar is selected.
- A wafer stands for 2,000 dots in LMSys, 87 in my earthquakes, 11 in my weather table and 6 in the music table. Below about 20 dots it no longer looks like a wafer (my impression).
- "Same length" stretches small groups into loose columns of dots. "Opera" has one track and is one dot in the middle.
- The top bar is too full: "Group by", "Same length" and "Wafer Bars" wrap onto two lines.
- Opening marimo folds away both side panels.
