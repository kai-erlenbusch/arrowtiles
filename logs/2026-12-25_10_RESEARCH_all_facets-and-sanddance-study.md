---
log_id: 2026-12-25_10
date: 2026-12-25
type: RESEARCH
status: draft
scope: [deepgraph, arrowtiles, facets]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Facets and SandDance: Grouping Millions of Rows

Two tools that let people sort rows of any table into groups, with one dot per row, and watch the dots fly there.

- **Google Facets**, https://github.com/PAIR-code/facets, read at `44d9b60` (2023-05-24). Apache-2.0. The project is archived.
- **Microsoft SandDance**, https://github.com/microsoft/SandDance, read at `9391e3b` (2026-12-09). MIT. Still active.

I read the code that places, moves, filters and colours the dots. For the Facets Overview (its column statistics page) I read only the README. I did not read the core of MorphCharts, the library SandDance draws with. I ran Facets' own layout code, but neither full program. Nothing here is approved work.

## The short answer

1. **deepgraph can do this for far more rows.** Facets says it is made for "tens of thousands" of rows. A test page moved all 2,835,490 LMSys rows from the map into groups in 0.2 ms a frame on the NVIDIA card and about 4 ms on the Intel one.
2. **Placing the rows needs counting, not sorting.** It takes about 20 ms for all of LMSys. This corrects my earlier log `2026-12-23_12`, which said it needs sorting on the graphics card.
3. **deepgraph has a visible bug here today.** If the user changes the view while dots are still flying, the dots jump. Facets solved this.
4. **Group sizes must come from the whole table, not from the loaded rows.** Otherwise some groups look almost twice their real size.

## How they work

**Placing the dots.** Both give each row a group and a number inside that group, then fill the group row by row: `column = number % width`, `row = floor(number / width)`. All dots are the same size, so the area of a group is its true count. Facets tries up to 20 cell shapes to fill the screen best (`grid.ts`). SandDance sets the dot size from the largest group (`square.ts`).

**Moving the dots.** Facets stores a start and an end for every dot, and the graphics card blends between them in 0.6 s (`sprite-material.ts`). If the user changes their mind halfway, `rebase()` makes the current place the new start, so nothing jumps. SandDance can also let dots leave one after another, by order, by a column or by position (`transition.ts`).

**Filtering.** Facets fades the removed dots, then closes the gaps. SandDance shrinks them to nothing first, then moves the rest (`animator.ts`). Either way the user sees what left before the picture changes.

**Too many groups.** Facets keeps the most common values and puts the rest in "OTHER". SandDance keeps up to 19 values, but its code never sorts them by count (`top.ts`). As I read it, it keeps the first ones it meets, so a large group could end up in "other".

**Missing values.** Facets gives rows with a missing value their own group. I did not check SandDance.

**Where they slow down.** Every row is a JavaScript object, and the layout runs again on the processor each time. Facets also needs 296 bytes of graphics memory per dot, counted from `sprite-mesh.ts`.

## Test 1: placing the rows

LMSys, grouped by model (25) and role (2).

| Rows | Facets' layout code | Counting |
| ---: | ---: | ---: |
| 100,000 | 20 ms | not run |
| 1,000,000 | 235 ms | not run |
| 2,835,490 | 645 ms | 6 ms |
| 28,354,900 (LMSys ten times) | not run | 194 ms |
| 56,709,800 (LMSys twenty times) | not run | 386 ms |

With coloured bands inside each group, counting takes 19 ms for LMSys. I checked that every row got a place of its own.

For all LMSys rows, Facets' layout also used 564 MB of page memory, and its graphics memory would be 839 MB. The test page used 20 bytes per dot, 57 MB in total.

## Test 2: moving the rows

My own WebGPU page, 1200 x 800, not deepgraph itself. Median time on the graphics card to work out and add up all the dots, while they fly from the map to blocks:

| Rows | NVIDIA | Intel |
| ---: | ---: | ---: |
| 2,835,490 | 0.2 ms | 3.8 ms |
| 11,341,960 (LMSys four times) | 0.9 ms | 15.2 ms |

A screen that refreshes 60 times a second leaves 16.7 ms per frame. So about 10 million moving rows is the limit on this Intel chip. The page counted the dots it drew, and none were lost.

Picture: `logs/assets/2026-12-25_facets_all_lmsys_rows_grouped.png`.

## Test 3: changing your mind halfway

| | What happens |
| --- | --- |
| deepgraph (`0efddc7`, sample file) | The dots jump to the end of the first move, then start the second |
| Test page, start position saved first | Not one pixel changes at the moment of the switch |

The cause is `updateEncoding` in `TileGpuStore.ts:508-527`. It starts the new move from the previous view's final position, not from where the dots are. The same lines are still there in the newer commit `2af4cf0`. Gaia views jump in the same way; I tested that later the same day. The fix is described in `2026-12-25_11`.

Picture: `logs/assets/2026-12-25_facets_change_of_mind_jump.png`.

## Test 4: counting only the loaded rows

deepgraph loads the coarse tiles first. If group sizes came from those rows alone:

| Loaded | Share of rows | Most over-counted | Most under-counted |
| --- | ---: | --- | --- |
| Zoom 0 to 1 | 2.7% | claude-1, 1.85 times | gpt4all-13b-snoozy, 0.78 times |
| Zoom 0 to 2 | 7.7% | claude-1, 1.85 times | alpaca-13b, 0.72 times |
| Zoom 0 to 3 | 21.2% | claude-1, 1.44 times | alpaca-13b, 0.77 times |

So the coarse tiles are not a fair sample of the table. The likely reason is that they are chosen to cover the map evenly, not to match the groups.

## Test 5: more rows than pixels

With all LMSys rows on a 1200 x 800 screen, a dot is 0.45 pixels wide. Nobody can see single dots at that size.

I worked out the same picture from 700 numbers, the count of each topic in each model. Away from the edges between colour bands it matches the picture made from all the dots in 99.996% of pixels. With the edges included it is 92%, because there one pixel covers two bands.

So the zoomed-out picture can come from totals alone, and real dots are needed only after zooming in. That is what would make grouping possible for 1.35 billion Gaia stars.

## What this means

**For the engine (any data)**

1. Fix the jump. It is small and affects today's views.
2. Add a grouped layout: a row's position comes from its group and its number in the group. deepgraph can already move dots between any two columns, so the new part is the number.
3. Take group totals from the whole table.
4. Draw blocks from totals while dots are smaller than a pixel, then real dots.
5. Let removed dots fade before the rest closes up.
6. Give missing values their own group, and choose the top groups by count.

**For the Gaia app.** Stars could fly from the sky into groups, for example by star type or distance. Every block would show the true count. For the full file this needs points 3 and 4, because only a part of the stars is ever loaded.

**For a Facets successor.** Up to about 10 million rows, one real dot per row looks possible even on Intel graphics. Such a view needs few columns: map place, model, role, topic and length together are 18.2 MB for all of LMSys, compressed in random order. Today's file is 841 MB and cannot hand over single columns. That is the column layout idea from log `2026-12-25_02`, which is still untested as a file.

## What not to copy

- A JavaScript object per row, and working out the layout again for every row on every change.
- SandDance's way of choosing the top values.
- Ten equal-width number ranges as the only default. Facets does this, and skewed data piles up in one range.

## Not tested

- Grouping inside deepgraph itself, with tiles arriving one by one. One idea is to store each tile's count per group, so a tile can place its rows without waiting for the others.
- Gaia data in groups.
- Speed including download, or on a phone.
- Labels, clicking and selecting in the grouped view.
