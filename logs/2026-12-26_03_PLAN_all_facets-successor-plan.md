---
log_id: 2026-12-26_03
date: 2026-12-26
type: PLAN
status: draft
scope: [deepgraph, arrowtiles, facets]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Facets Successor: Plan

**Goal:** open any table, see every row as a dot, and explore it from every side.

This is a draft. No step has been approved to build.

## What it is

One app that brings together the best of four tools:

| From | We take |
| :-- | :-- |
| Google Facets | Every row is a dot that can be sorted into groups. A statistics page for the columns |
| SandDance | The same dots move between a scatter plot, bars and a grid. Saved views |
| Graphic Walker | Drag columns to build a view. Ask why a group looks unusual |
| Embedding Atlas | A map with linked charts, a table and search |

deepgraph adds many more dots, and one picture in which the map, the groups and the bars are the same dots moving.

**The screen:** dots in the middle, columns on the left, small charts on the right, the table below, search and saved views on top. A chat can be opened when wanted.

## Three rules

1. **deepgraph stays a general engine.** It gains grouped layouts for any table. Panels, charts and menus belong to the app.
2. **Every number comes from the whole table**, never from the dots that happen to be loaded.
3. **One data file.** Nothing extra is stored beside the `.arrowtiles` file.

**Correction, later the same day:** the app is not limited to `.arrowtiles` files. This plan reads as if every table must first become one. Rule 3 only applies when an `.arrowtiles` file is used, and which other files the app opens, and how, still has to be planned.

**Decided on 2026-12-28:** SiftLabs, as the app is called now, is its own app with marimo beside it. It is not built inside marimo. Antigravity's concept also leaves out SQLRooms, and I agree, so step 5 (the SQLRooms trial) would fall away. The owner has not confirmed that part. The review of Antigravity's concept, with a smaller first version, is in `2026-12-28_02`.

## What I tested today

I flew all 2,835,490 LMSys rows from the map into groups, in a copy of deepgraph (`a390bdb`) on the Intel graphics. The places were worked out beforehand and stored in the test file.

Picture: `logs/assets/2026-12-26_lmsys_map_to_bars.png`

| Question | Result | What it means |
| :-- | :-- | :-- |
| Can deepgraph move every row into groups? | Yes, at about 70 finished frames a second | The main idea works |
| Does it do that today? | No. Outside the map it stops at zoom 2 and draws 458,389 rows, 16% | It needs a way to load every row |
| Can those 16% stand in for the whole table? | No. Topics appear at 0.62 to 4.74 times their real share | Rule 2 matters |
| Can a new grouping be worked out on the spot? | Counting takes DuckDB 3 to 31 ms. A place for every row takes 380 to 637 ms | Let DuckDB count, and let the graphics card place the dots |
| Can you click a dot in a bar? | Yes | |
| Can you drag a box over the bars? | It returns no rows. The same drag on the map returned 104,036 | Must be added |
| Can you zoom in to single dots? | They separate, but stay one or two pixels wide with the default dots | Dots must grow as you zoom in |
| Does a grid of equal cells work? | Poorly. One model has over half the rows, so the other 24 become thin lines | Start with bars |

## What our earlier research adds

**From the projects we studied** (ideas only, our own code):

| Idea | From | Used in |
| :-- | :-- | :-- |
| Place rows by counting, not sorting: 6 to 19 ms for all of LMSys on a test page | Our Facets study | Step 2 |
| Write each dot's new place into two ordinary columns, so clicking and lines keep working | Antigravity's extension notes | Step 2 |
| Dot size worked out from how crowded the view is, so dots grow as you zoom in | Embedding Atlas | Step 2 |
| Blocks fade into dots at a set crowding level | Embedding Atlas | Step 2 |
| Missing values get their own group. Small groups go into "other", chosen by count | Facets, and a mistake seen in SandDance | Step 2 |
| Filtered dots fade out before the gaps close | Facets, SandDance | Step 2 |
| Rough counts while dragging a filter, exact counts on release | Mosaic | Step 5 |
| Run DuckDB in Python, not in the page. In the page it cost 6 MB and 1.3 s to start | Another project | Step 5 |
| Download only the columns in use | Our loaders.gl and mudm-tools studies | Step 4 |
| Limit memory by size, not by number of tiles | loaders.gl | Step 2 |
| At least 20 rows, and compare with all *other* rows, before explaining a group | Graphic Walker | Step 3 |
| Paint labels onto exact rows | Graphic Walker | Step 6 |
| Name the clumps on the map from their own words | Embedding Atlas | Step 6 |
| Two maps side by side that pan and zoom together | Another project | Step 6 |

**From the 485 DuckDB extensions:** the first version needs none of them. One of our own would help most.

| Job | Finding | Decision |
| :-- | :-- | :-- |
| "Why is this group different?" | Tested without an extension: 17 columns compared in about 0.18 s on all of LMSys. It gave a clear reason for a circled clump, and found nothing for 100,000 random rows | Plain DuckDB. `stats_duck` and `duckboost` are not needed for this |
| Search all 2.8 million messages | Tested. Plain DuckDB: 0.54 to 0.60 s. `fts`: 0.06 to 0.18 s, after 21 s of preparation and 715 MB more disk space | Start plain. Add `fts` for larger text |
| Open any table | Our own test extension turns any DuckDB query into an `.arrowtiles` file and counts rows from that same file: 24 ms by model (log `2026-12-24_02`) | Strongest candidate. The real version is the owner's decision |
| Recognise what a column holds, such as dates, links or IDs | `finetype` claims 251 kinds. Not tested | Test in step 4 |
| Find clumps in data that has none marked | `hdbscan`, version 0.1. Not tested | Test in step 6 |
| Make a map for a table that has none | I found no extension made for this | Do it in Python, as Embedding Atlas does. Without a map, open as bars |

**Left out on purpose:** `sirius` (needs Linux and an NVIDIA card), `lance` and `vortex` (a second file), `datasketches` and `lindel` (need another download source, and exact counts are fast enough), `semantic_profile` (sends sample rows to an outside service).

## After Antigravity's review

Antigravity reviewed this plan on 2026-12-26. I checked its main points in a copy of deepgraph (`a390bdb`) and on real files.

| Its point | What I found | Result |
| :-- | :-- | :-- |
| Do the file format before the app | Right, but for another reason. deepgraph has no 512 MB graphics memory limit, and LMSys would need about 45 MB there. The real limit is **250 tiles**. LMSys built today has 221, but 11 million rows have 977 | Order changed: format is now step 4, the app step 5 |
| A lean LMSys file is about 18 MB | 18 MB was the columns alone. A real file with map place, model, role, topic and length is **28.6 MB**, 221 tiles, today | Use it for steps 2 and 3 |
| Every row as a dot up to 10 million rows | It works, but slowly on the Intel graphics (table below). My own earlier figure was too hopeful as well | Switch to blocks by measured speed, not at a fixed 10 million |
| For larger tables, blocks fade into the loaded dots | Not as written. The loaded dots are the ones the **map** needs, not the ones in that bar | See step 4 |
| "Why is this group different?" in the marimo trial | Agreed | Moved to step 3 |
| Use a p-value below 0.01 | Of little use here: with millions of rows, almost every difference passes | Rank by size of difference, with at least 20 rows. The trial script has no minimum yet |
| Keep the SQLRooms trial short | Agreed | Step 5 |

**Correction:** the 841 MB LMSys file quoted in earlier logs is an old one from July. It has 31,473 small tiles and includes the full message texts. Today's builder makes the same rows, with 39 columns and no texts, into 292 MB and 221 tiles.

**Moving every row from one set of bars to another** (1200 × 800, one run each):

| Rows | Intel | NVIDIA |
| --: | --: | --: |
| 2.8 million (LMSys) | about 70 frames a second | not run |
| 3.8 million | 53 | not run |
| 11.3 million (LMSys four times, slightly shifted) | 18 | 105 |

With the 250-tile limit, only 3.8 of those 11.3 million rows were drawn, and nothing said so. Picture: `logs/assets/2026-12-26_tile_limit_250_vs_all.png`

## The chat

Added on 2026-12-27. The owner approved adding this to the plan. Nothing has been built or tested.

You can ask in plain words, and the picture answers. "Show me what makes Koala different" selects those dots, moves them and opens the explanation. It does not just write a paragraph.

**One list of actions for the buttons and the chat:** group by, colour by, select, explain, show rows, run SQL, undo. We write them once, in the app. deepgraph gets no chat and no AI code (rule 1).

**Base: the Vercel AI SDK.** This is not a choice against SQLRooms, because SQLRooms' chat is built on it.

| Part | What it is | Use |
| :-- | :-- | :-- |
| Vercel AI SDK (`ai`, Apache-2.0) | Talks to the AI model and lets it call our actions. Works with many models | The base of the app's chat, with or without SQLRooms |
| SQLRooms chat (`@sqlrooms/ai`, MIT) | A finished chat panel on that SDK, with tools to look up tables and run SQL | If step 5 chooses SQLRooms. It needs SQLRooms' own store and interface parts, so it is hard to take alone. It is on version 6 of the SDK, while version 7 is out. Three of the owner's other apps include it |
| marimo's chat (`mo.ui.chat`) | A chat box in the notebook, run from Python | For the trial in step 3b |
| MCP | Lets outside assistants, such as Claude Code, use the same actions. Embedding Atlas offers this | Later |

**Four rules for the chat** (my proposal):

1. Numbers come from DuckDB, never from the model, and the SQL can always be seen.
2. Everything the chat does can be undone.
3. It sends as little as possible. With an online model, the question, the column names and the query results leave the computer. Text from the rows stays out unless the user allows it. A model on the user's own computer must be possible too.
4. The app works fully without the chat.

## The steps

Each step ends with something you can try, and with a choice to go on or change course.

**1. Finish smooth view changes in deepgraph.** Antigravity is working on this now (`2026-12-25_11` and `2026-12-25_05`).
*Done when:* the checks in those briefs pass.

**2. Add grouped layouts to deepgraph,** using the lean LMSys file.
- Start with bars, coloured by a second column. Group by any column, without storing places in the file.
- DuckDB gives the true counts. Each tile then gets its own range of places in every group, so two tiles never use the same spot. The new places go into two ordinary columns.
- Limit loading by memory, not by 250 tiles. If rows are missing, say so on screen.
- When there are too many rows to move smoothly, draw blocks from the true totals.
- Box and lasso selection return rows in every layout.
- Dots grow as you zoom in, and groups have names. Missing values and "other" are groups too.

*Done when:* LMSys flies between the map and bars for model, topic and role; each bar's count equals DuckDB's; every row is drawn; it stays above 60 frames a second on the Intel graphics; and every Gaia view looks exactly as before.

**3. Try it in a marimo notebook.** LMSys, with a column picker, two linked charts, the table, and "why is this group different?" for a bar or a circled clump.
*Done when:* you have used it and said whether it feels right. This is the cheapest place to change the idea.

**3b. Add the chat to that notebook.** Only after circling, grouping and "why is this group different?" work, because the chat can only use what is there.
- Write the list of actions so that the buttons and the chat call the same ones.
- Try it on about 20 questions with known answers (20 is my own guess), some of which the table cannot answer.

*Done when:* the dots move to the right view for those questions; every number matches DuckDB; it says so when the table has no answer; undo works; and we have a record of exactly what was sent to the model.

**4. The next file format (0.2), for any table, small or large.** It needs the owner's approval first. Everything stays in one file.
- Download only the columns in use. With 39 columns, LMSys is 292 MB today, and a grouped view needs under 30 MB of it.
- Accept anything DuckDB can read, and tables without a map, which open as bars.
- Store how many rows of each group every tile holds. Then a zoomed-in bar knows which tiles to fetch. On LMSys, one screen of 5,000 dots came from 7 tiles for a typical topic, but from 183 tiles for the worst model. Rare groups need another way, such as asking DuckDB for just those rows.

*Done when:* a table we have never used opens with one command; grouping the full LMSys data downloads under 30 MB; and zooming into a Gaia bar shows the stars that belong there.

**5. Put deepgraph inside a tiny SQLRooms app.** A short trial. SQLRooms already has file opening, panels, linked charts and AI chat.
*Done when:* a chart filters the dots, the dots filter a chart, and we know the download size and start time. If it is too heavy or awkward, we build our own small app and borrow single pieces. In that case the chat uses the Vercel AI SDK directly, with our own panel.

**6. Build the app, one panel at a time:**
1. Columns: drag one to group, colour or sort
2. Linked charts, the table with the selected rows, and "why is this group different?"
3. Statistics for every column, with warnings for missing or odd values
4. Search, saved views and names for the clumps
5. Compare two sets, such as training and test data
6. Paint labels
7. The chat panel, using the actions from step 3b. Then the same actions for outside assistants, through MCP

## Not tested yet

- deepgraph inside SQLRooms.
- Any chat: whether a notebook chat can move the dots, how well a model picks the right action, what it costs, and models on this computer.
- Working out a new grouping live inside deepgraph.
- The file with separate columns, and fetching tiles for a zoomed-in bar. The tile counts above are worked out, not loaded.
- Giving each tile its own range of places, inside deepgraph.
- Grouping Gaia.
- Other computers. Speeds are from this laptop, plugged in.

## For whoever builds step 2

- Zoom limit outside the map: `getVisibleTiles`, `src/PMTilesClient.ts:1810`.
- Tile limit: `maxTileCache`, 250 by default, `src/lib/ViewerLayer.ts:199`. My test set it to 1,100.
- Rows from a box: only looked up when both axes are the map, `src/lib/ViewerLayer.ts:954`.
- Trial scripts: `logs/assets/2026-12-26_grouping_trial/`. They use folders on this computer and are not finished code. `why.py` holds the group comparison, `fts.py` the search test, `big.mjs` the 11 million row test and `patch.py` the tile count for a zoomed-in bar.
- Background: `2026-12-25_10` (Facets and SandDance), `2026-12-26_01` (Graphic Walker), `2026-12-26_02` (SQLRooms), `2026-12-24_01` (DuckDB extensions), `2026-12-23_12` (Embedding Atlas and others), `2026-12-25_02` (loaders.gl).
