---
log_id: 2026-12-28_05
date: 2026-12-28
type: AUDIT
status: completed
scope: [siftlabs, deepgraph, arrowtiles]
---

# Review of Antigravity's SiftLabs prototype (step 0)

I read the code, used the prototype in the browser and compared its numbers with the source table. Nothing was changed in the prototype, deepgraph or arrowtiles.

- **The idea works.** 2.8 million real dots form round wafer bars, and a table without a map can be shown from a file half the size.
- **Several numbers on the screen are wrong**, and the page presents them as exact. Fix these before anyone judges the design or the code is moved.
- **The marimo panel is a drawing.** No notebook runs there.

Picture: `logs/assets/2026-12-28_siftlabs_step0_wrong_numbers.png`.

## What holds

| Claim | Check |
| --- | --- |
| File without a map: 14.99 MB against 29.17 MB | True, both pass our validator |
| It opens all 2,835,490 rows as bars | True: 2,835,490 rows in the bars, 163 ms (they report 137 ms) |
| deepgraph and arrowtiles untouched | True |

Not checked: 67 frames a second, the security tests and single dots at deep zoom.

## What is wrong

### 1. Colours in the bars lie on top of each other

Coloured by model, "General questions" needs 61 columns of wafers and shows 31. That is the length of its largest colour alone. In all bars together, 1,339,291 of 2,835,490 dots (47%) share the places of another colour. The number beside the bar sits where the bar should end.

Cause: `synthesizeWaferBars` in `PMTilesClient.ts` starts `runningCursor` at 0 for every colour. The comment above it promises separate places.
**Fix:** start each colour where the colours before it in the same group end.
**Done when:** no two rows of a group have the same place, and each bar ends at its number, for every pair of group and colour.

### 2. The first click on Wafer Bars counts only the loaded rows

Three out of three times from a fresh start: 458,389 rows in the bars, "Sentence tasks 80,698" on top. Right is "General questions 609,773". Changing the colour repairs it. The message on the page before the click promises all 2,835,490.

Cause: the wait ends when no tile is loading at that moment. Their test did not catch it, because it checks the loaded rows and not the sum of the bars in this view.
**Done when:** the bars of the first click add up to the row count of the file. If rows are missing, the page says how many.

### 3. Selections report wrong counts

| Box on the map | Page | Source table |
| --- | ---: | ---: |
| Nearly everything | 250,000 (8.8%) | 2,778,089 (98.0%) |
| A small group | 5,349 (0.2%) | 59,230 (2.1%) |

There are two causes. The page asks for at most 250,000 rows and ignores the engine's `rowIdsTruncated`. And the map only knows its loaded dots, 16% of the table here. "What makes these different?" then counts the missing rows as "others", while the page says "Every row counted". The box around two whole bars in the walkthrough also shows 250,000; the two bars hold 1,058,663.

**Fix:** for the map, send the shape and let DuckDB find the rows by their coordinates. For the bars, send all row numbers in binary form.
**Done when:** boxes and circles of any size give the same count as DuckDB on the source table.

### 4. Legend and dots differ when the map opens

"Code & files" is teal in the list and red on the map (a box on the red dots is 75% "Code & files").

### 5. Panels that only look finished

- **Marimo:** the Python cell is fixed text in `index.html`. The "SQL cell" is a text box with its own server route. So "41.8 ms marimo query" is a plain DuckDB query. The owner has said twice that a SQL box is not what they want. A working link between real marimo cells and our dots exists in `logs/assets/2026-12-27_marimo_prototype/`.
- **Check & Prepare:** the columns, their roles and the warnings are a fixed list for LMSys in `server.py`. The topic labels on the map are fixed too. It cannot open another table yet.

## The two questions

**1. Does the design feel right?** That is the owner's call, best made after points 1 to 4. One layout note: with the notebook open, the bars get about a third of the window.

**2. Move it into deepgraph and start a siftlabs repository?** Yes to the direction, not yet to this code.

- deepgraph should get one general feature: **the app gives every row a place.** The wafer layout belongs in SiftLabs, as other apps will want other layouts.
- The copy is based on an older state of deepgraph and differs in ten files. Port the idea after the current branch is finished; do not copy the files.
- Tables without a map (`"tiling": "rows"`) are worth supporting in the builder. That is our side.
- The siftlabs repository starts when the owner says so.

## Order I suggest

1. Fix points 1 to 4 in the prototype, with a test that compares the page with DuckDB.
2. The owner tries it.
3. Put in the real marimo, and open a second, ordinary table.
4. Then move it into deepgraph, arrowtiles and a siftlabs repository.
