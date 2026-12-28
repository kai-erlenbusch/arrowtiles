---
log_id: 2026-12-28_02
date: 2026-12-28
type: AUDIT
status: draft
scope: [deepgraph, arrowtiles, facets]
source_artifact: concepts_brief.md, design_draft.md (Antigravity, session fe52eab7)
---

# Review of the SiftLabs concept

SiftLabs is the Facets successor. This reviews Antigravity's concept brief and design draft of 2026-12-28. Nothing was built.

**Decided by the owner on 2026-12-28:** SiftLabs is its own app, with marimo beside it. It is not built inside marimo.

**Verdict:** the concept is right. One canvas where the same dots move between map, bars, grid and network; files opened without converting them; a "Check & Prepare" step; export to `.arrowtiles` only for sharing. Five things should change before a build plan.

## What should change

### 1. Make the first version smaller

Stage 1a needs work in three repositories: four views, SQL, undo, export, background indexing, a browser converter and a data drift comparison. My proposal for the first version, on the user's own computer only:

- Open a Parquet, CSV or `.arrowtiles` file, with Check & Prepare
- Map and bars, with the same dots moving between them
- Circle, click or box to select
- "What makes these different?"
- The rows

The security rules for the local server (section 5 of the brief) stay, because even this version has a server. Then add the notebook, undo, search, export, the web version, the other views and the chat, one at a time.

### 2. The notebook comes before SQL

The owner rejected a SQL panel on 2026-12-27 ("i don't like it down there crunched with the data table") and asked for a notebook like the one in SQLRooms. The brief puts a DuckDB SQL drawer in stage 1a and marimo in stage 1b. Turn that around: no separate SQL drawer, and give the notebook a proper place. My suggestion is the right half of the window at full height, with the dots on the left. This should be sketched for the owner first.

Two reasons the brief gives against marimo are not correct. marimo can place cells in columns, and it can export a notebook as a web page that needs no server (`marimo export html-wasm`). The decision for an own app stands for other reasons: it has the whole window, and it can be shared without Python.

### 3. Take the quick sample from the whole file

The brief reads whole row groups, evenly spread over the file. If the file is sorted, each row group holds only one small part of the data.

Test: one Gaia source file, 47,469,348 rows in 385 row groups, sorted by place on the sky. Both samples hold about 1 million rows.

| | 8 whole row groups | Every 48th row |
| :-- | --: | --: |
| Time | 0.17 s | 0.53 s |
| One-degree strips with no rows, of 144 | 98 | 0 |
| Share of a strip compared with the truth | 0 to 9.2 times | 0.99 to 1.01 times |

Picture: `logs/assets/2026-12-28_siftlabs_sample_test.png`

LMSys is not sorted, and there both ways gave the right shares for models. So a test on LMSys alone would not have shown this.

*Done when:* the first picture of a sorted file and of the same file in random order have the same shares.

### 4. Do not store invented positions

For tables without a map, the brief writes a random position for every row. This is not needed, and it costs a lot:

- The 0.2 draft already covers these tables: `"tiling": "rows"` (SPEC §7.4). They have no positions, and their first blocks are a fair sample. Our reader and validator accept them. The builder does not write them yet, and deepgraph rejects them (`src/workerCodec.ts:705`).
- Random numbers do not compress. In a file with all 2,835,490 LMSys rows and six columns, positions took **11.4 of 27.7 MB (41%)**.
- They are not data.

The brief's reason is real: both drawing passes already use all 8 storage buffers. deepgraph's worker can fill the position buffer in memory when it loads a block, so the shaders need no change. I have not tried this.

*Done when:* a table without a map opens as bars from a `"rows"` file that holds no positions.

### 5. Add what the owner asked for

The two documents do not mention these:

- Wafer bars (round groups of dots). The owner prefers them to solid bars, and all LMSys rows flew into them at about 84 frames a second in our trial.
- Panels that collapse, full screen, and a full-screen table (the owner's notes in Onlook)
- Text search, which already works in the marimo prototype
- Linked charts, dragging columns to build a view, and saved views (our plan, `2026-12-26_03`)

## What I tested and can confirm

| Claim | Result |
| :-- | :-- |
| Exact totals straight from Parquet, without converting | Yes. Two columns at once: 47 million rows in 0.25 s, 127 million in 0.37 s |
| Every dot in a bar can be a real row, without converting | Yes. Count the groups per row group once (0.14 s). Then rows 1,200,000 to 1,205,000 of a bar are found by reading only the row groups that hold them: 12 to 32 ms. Same rows as a full scan in 5 of 5 cases, common and rare groups |
| Random positions for pieces served from memory | Slow. One such piece needs the whole file: about 0.43 s, against 0.09 s for one row group |
| DuckDB in the browser is a 35 MB download | 34.2 MB unpacked, but 7.6 MB compressed, and it can load only when needed |

So for local files, the row groups of the Parquet file can act as the blocks: every 48th row (or similar) for the first picture, and whole row groups when someone zooms into a bar.

## Not checked

- The speed promises: 55 frames a second in all four views, under 1 second to open, under 200 ms for Check & Prepare, under 250 ms for the explanation. The documents show no measurements for them.
- That DuckDB in the browser crashes on files of 200 to 450 MB.
- The list of changes for deepgraph 0.3 (section 3 of the brief). It should be checked again once the current work on `feat/arrowtiles-v02` is finished.

## Before work starts

- The brief says all questions are settled. Releasing `arrowtiles` 0.2.0 and `deepgraph` 0.3.0, merging `spec/0.2` and creating a new repository each still need the owner's own yes.
- Screens are sketched on the Onlook canvas first and built once the owner likes them.

Test scripts: `logs/assets/2026-12-28_siftlabs_concept_test/`. All times are from this laptop, plugged in, with the file partly in memory already.
