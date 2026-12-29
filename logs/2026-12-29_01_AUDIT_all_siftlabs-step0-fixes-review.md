---
log_id: 2026-12-29_01
date: 2026-12-29
type: AUDIT
status: completed
scope: [siftlabs, deepgraph, arrowtiles]
---

# Review of the fixes to Antigravity's SiftLabs prototype (step 0)

Follow-up to `2026-12-28_05`. I ran my own copy of the prototype on other ports, used it in the browser and compared it with DuckDB on the source tables. Antigravity's folder, deepgraph and arrowtiles were only read.

- **The four wrong numbers are fixed.** Marimo is real now, and other tables open.
- **A selection does not survive the next step.** After a change of view, grouping or table, the lit dots and the numbers beside them describe different rows.
- **Marimo shows 0 rows, or an error, for ordinary tables** in three cases that are easy to hit.

Picture: `logs/assets/2026-12-29_siftlabs_fixes_and_lost_selection.png`.

## What holds

| Fix | My check |
| --- | --- |
| 1. Colours side by side | No shared places in 4 more pairs, including the `language` column their test leaves out. Every bar ends at its number |
| 2. First click counts everything | 2,835,490 rows, "General questions 609,773" on top, 3 of 3 times |
| 3. Exact selections | Three map boxes, one after zooming in: 2,835,490, 161,294 and 2,370,897, all equal to DuckDB. Box on two bars: 1,058,663 |
| 4. Same colours in list and map | True from the first picture |
| 5. Real marimo | A real notebook; it follows a box on the bars (1,058,663). The SQL box is gone |
| 5. Other tables | Their music table, a CSV of people, a table with longitude and latitude (opens as a map, box equals DuckDB: 4,228), and 500,000 LMSys rows as an ordinary file with 38 columns (9.7 s) |

Their test does ask DuckDB on the source file. It tests each action from a clean state, so it misses what happens when one action follows another. My first review missed this too.

## What is wrong

### 1. Selections break at the next step

| Steps | Dots | Panel |
| --- | --- | --- |
| Box on the map, then Wafer Bars | None lit; the box floats in a corner | Still 161,294 |
| Box on "General questions", then group by model | 609,773 rows' worth of vicuna-13b | Still the 609,773 "General questions" |
| Box, then "Full-screen table" | Box still there | Whole table; "Clear selection" is gone |
| Box, then open another table | The old box covers bars of the new table | Whole table |
| Click a category name while in Wafer Bars | None dimmed (it works on the map) | Right count |

Picking a clump on the map and seeing it in the bars is the main reason to have both views.

Cause: the engine keeps the box as coordinates and applies them to whatever is drawn next. The page keeps the old numbers. I did not look for the cause of the last line of the table.

**Fix:** a selection is a set of rows, not a box. Keep the rows, light them in the new view and remove the outline. Clear the selection when another table opens.
**Done when:** after each step above, the lit dots are exactly the rows the panel counts.

### 2. Marimo gets other rows than the page

| Case | Page | Marimo |
| --- | ---: | --- |
| Their music table, Purchased = Yes | 1,984 | 0 |
| A CSV opened after a Parquet file (LMSys always opens first) | 5,000 | Error: "base_table" is a view |
| First group column has a space in its name ("Marital status") | 5,000 | Error in the summary cell |

Cause: `sift_bridge.py` rebuilds the selection itself from the source file. The server turned true/false into Yes/No, the bridge did not.

**Fix:** hand marimo the table and rows the server already has, in one place, instead of building them twice. Quote column names.
**Done when:** marimo's count equals the page for every kind of column, for CSV and Parquet, and for names with spaces.

### 3. The first click on Wafer Bars takes about 10 seconds

9.8 and 10.6 s alone, 10.1 to 10.6 s with other tests running. The page says "ready in 386 ms", which covers only the last step. The rows arrive after about 1.2 s; then the page makes about 1,600 more small requests. The file without a map needs 213 requests in all and opens in 1.9 s. Later changes of colour take 0.5 s.

My first review repeated this partial number (163 ms) without saying so.

**Fix:** ask only for the columns in use, and join neighbouring requests. Show the time from the click.
**Done when:** the first click takes under 2 seconds. That limit is my own suggestion.

### 4. One table for all tabs

The server holds one open table. With LMSys in one tab and the music table in another, a box on the LMSys map reports "3,503 tracks, 100%". **Done when:** each request names its table, and the server answers for that one.

### 5. A table with only numbers does not open

It gives "Internal Server Error". The server always expects a column to group by. **Done when:** it opens, with number columns split into ranges, or says plainly what is missing.

## Smaller points

- The labels on the map still say "Click to filter", but clicks no longer reach them.
- The roles in Check & Prepare cannot be changed. For the ordinary LMSys file, `clusters_14` became a number and `conversation_id` the text preview.
- "Same length" stretches the round wafers into long ovals. That is a design question for the owner.
- The page server hands out other files on this computer to local programs without the key (`fs.strict: false` in `vite.config.ts`). I read another project's README that way. Set it to true.

Not checked: frames a second, other machines, tables larger than LMSys.

## Order I suggest

1. Points 1 and 2, with a test that chains actions: select, change view, change grouping, change table, and compare dots, panel and marimo each time.
2. Point 3, then 4 and 5.
3. The owner tries it and judges the design.
4. Only then move it into deepgraph, arrowtiles and a siftlabs repository. The split from `2026-12-28_05` stays: deepgraph learns "the app gives every row a place", the wafer layout stays in SiftLabs.
