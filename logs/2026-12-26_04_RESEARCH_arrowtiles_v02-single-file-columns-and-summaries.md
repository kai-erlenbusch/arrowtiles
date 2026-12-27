---
log_id: 2026-12-26_04
date: 2026-12-26
type: RESEARCH
status: draft
scope: [arrowtiles, deepgraph]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# File Format 0.2: Separate Columns and Summaries in One File

Part 2 of Antigravity's work order of 26 December. These are tests with scratch scripts. The builder and deepgraph are unchanged. The draft is now section 7 of `docs/SPEC.md` on the branch `spec/0.2`, with a reader and a validator.

Antigravity reviewed this twice on the same day. Both reviews are answered below.

## Answer

All three ideas work, together, in one file.

1. **Store each column separately.** The first LMSys view needs 2.1 MB instead of 42.3 MB, and the file does not grow.
2. **A table without a map does not need made-up positions.** Store it as shuffled blocks of rows. The file is smaller and any first part of it is a fair sample.
3. **Store counts and sums of the rows below each tile.** Group counts become exact, and Gaia's missing light and wrong averages are nearly gone. For the full Gaia file this adds about 1% for light, colour and temperature.

Recommendation: build 0.2 this way, after 0.1.2 and `deepgraph@0.2.0` are out.

## Test data

| | Rows | Columns | Tiles | Size |
| :-- | --: | --: | --: | --: |
| LMSys, `samples/lmsys_d7_proportional_25k.arrowtiles` | 2,835,490 | 39 | 221 | 291.5 MB |
| Gaia, a box around the Large Magellanic Cloud, built with 0.1.2 | 16,375,266 | 11 | 379 | 406.8 MB |

The work order's 841 MB is an older file with 31,473 tiles and the full message texts. The numbers here use the 291.5 MB file.

## 1. Separate columns

Every tile keeps its number. Column 1 gets the same numbers plus 2^41, column 2 plus 2 x 2^41, and so on. I call each of these a lane. The normal PMTiles index then finds any column of any tile.

Four ways to store the same tiles were written as real files and read with the PMTiles JavaScript library. The connection was simulated: 50 ms delay, 50 megabits per second, 6 requests at a time.

**LMSys, first view (21 tiles)**

| | Open: map place and topic | Colour by model instead | Click one dot, all columns |
| :-- | --: | --: | --: |
| Whole tiles (today) | 42.33 MB, 6.83 s | already loaded | 0.46 MB, 0.13 s |
| One lane per column | 2.12 MB, 0.62 s | 0.21 MB, 0.25 s | 0.46 MB, 0.44 s |
| **One lane per column, neighbours read together** | **2.12 MB, 0.45 s** | **0.21 MB, 0.09 s** | **0.46 MB, 0.34 s** |
| Column groups (November design) | 2.12 MB, 0.40 s | 1.94 MB, 0.37 s | 0.46 MB, 0.14 s |
| Offset table inside each tile | 2.11 MB, 0.76 s | 0.21 MB, 0.44 s | 0.46 MB, 0.19 s |

**Every LMSys row, with place, topic, model, role and length:** 291.6 MB and 46.7 s today, 18.9 MB and 3.2 s with lanes read together, 25.1 MB and 5.8 s with groups. The target was under 30 MB.

**Gaia, first view (38 tiles), place, magnitude and colour:** 33.5 MB and 5.4 s today, 12.6 MB and 2.1 s with lanes. Gaia gains less because most of its columns are in use.

- **File size:** within 1% of today in every layout.
- **Neighbours read together:** in a file ordered by lane, one column's tiles for the first view lie side by side, so one request fetches all of them. Without this, 21 tiles and 2 columns take 42 requests.
- **Index size:** 18.5 kB for LMSys with 37 lanes. For full Gaia (36,931 tiles) with 9 lanes, about 0.8 MB, against 0.11 MB today. With 40 lanes, 3.3 MB. deepgraph loads the whole index when it is under 16 MiB.
- **Offset tables lose:** each new tile needs two trips, as Antigravity said.
- **Groups are a special case of lanes.** If a lane may hold one or more columns, both designs are the same format. The builder's default would be one column per lane, with x and y together.
- **The `z` column can go.** In all three files checked it always equals the tile's zoom level.

**Tile numbers.** Lane numbers written by the Rust library were read correctly in JavaScript and Python, up to lane 4,095. Three rules follow:

- In JavaScript, multiply by `2 ** 41`. `1 << 41` gives 512.
- Keep the real zoom level in the file header. deepgraph uses it. The library's normal `getZxy` then refuses lanes above 0, so the reader must look numbers up in the index itself. The test reader did this.
- Allow at most 2,048 lanes. The JavaScript library's own z/x/y functions stop at lane 2,730.

## 2. Tables without a map

LMSys was stored without its map, with 8 columns and the row number.

| | Size | Topics in the first 21 blocks, against their true share |
| :-- | --: | --: |
| With its map (today) | 43.3 MB | 0.64 to 4.80 times |
| Made-up random positions, today's builder | 46.1 MB | 0.99 to 1.01 times |
| **Shuffled blocks of 25,000 rows, no positions** | **26.2 MB** | **0.99 to 1.02 times** |

- Rows are shuffled once by a fixed rule, cut into blocks, and numbered 0, 1, 2 and so on. Loading more blocks gives a bigger fair sample.
- Inside a block the rows are sorted by their group columns. That saves 6.6 MB of 32.8 MB.
- The shuffle took 0.6 s and packing 0.3 s in Python. The real builder would also have to read and check the table.
- deepgraph cannot open such a file today. It expects a place for every dot.

## 3. Counts and sums of the rows below

For each tile, the file stores how many rows sit in deeper tiles, on a small grid, and the sums of chosen columns. A viewer adds these for every part of the screen where the deeper tile is not loaded.

**They are exact.** With 12 random sets of loaded tiles per dataset, loaded plus below always gave the true number of rows. Sums agreed to 12 digits before rounding, and to about 9 digits as 32-bit numbers in the file.

**Groups.** The first LMSys view shows topics at 0.62 to 4.80 times their true share. To correct this, the file stores how many rows of each group every tile holds, in one piece per column. The groups of any unloaded part are the sum over its tiles. For 69 groups in 4 columns this was exact in 12 random part-loaded views. It takes 31 kB with 221 tiles, and 2.1 MB with 59,399 tiles. It also tells the viewer which tiles hold a group, before it downloads any of them.

**Gaia light and temperature.** Large Magellanic Cloud, tiles up to zoom level 6 loaded, which is 7% of the stars in the picture and 59% of the light. The brightest stars are limited at magnitude 12, as in the earlier light test. Compared with all stars:

| | Typical light error | Worst 1% | Typical temperature error | Average shift | Full Gaia, 9 sums (estimate) |
| :-- | --: | --: | --: | --: | --: |
| Loaded stars only (today) | 40.5% | 74.0% | 328 K | +735 K | |
| With 8x8 | 2.1% | 16.6% | 80 K | +24 K | 18 MB |
| With 16x16 | 0.9% | 7.7% | 33 K | +10 K | 62 MB |
| **With 32x32** | **0.3%** | **3.0%** | **12 K** | **+3 K** | **233 MB, 0.7%** |
| With 128x128 | 0.0% | 0.3% | 2 K | 0 K | not measured |

Picture: `logs/assets/2026-12-26_v02_summary_grid_sizes_lmc.png`. 8x8 is visibly blurred. 16x16 has the shape. 32x32 is close to all stars, but the narrow dust lanes need 128x128 or the next tiles.

I recommend 32x32 for maps, not the 8x8 or 16x16 in the work order. The grid size is written in the file, so another table can use 16x16. Each sum is its own lane, so a viewer downloads only the sums it needs.

Only measured values and their sums are stored. For Gaia light, that is the sum of 10^(-0.4 x magnitude). Brightness curves and colours stay in the viewer.

## All in one file

Two files were built with lanes, counts and sums together, then read in JavaScript with the libraries deepgraph uses.

| | Before | One file | Summaries |
| :-- | --: | --: | --: |
| LMSys, 8 columns, 16x16 | 43.3 MB | 42.6 MB | 0.22 MB |
| Gaia box, 32x32, 3 sums | 406.8 MB | 410.9 MB | 1.37 MB |

These used my first version of the group counts, with every loaded tile at the same depth. From 21 tiles (LMSys) and 38 tiles (Gaia), the reader got the exact row counts and group counts, and sums right to 9 digits. Today's ArrowTiles reader refuses both files with a clear message, as it should.

## Draft of the format

The full text is section 7 of `docs/SPEC.md`. Changes since the draft that Antigravity reviewed:

- The numbers in `area` and `groups` point to lanes. The meaning of a lane no longer depends on its name.
- A grid stores `range`, `cell` and `n` once, and all sums of that grid share them.
- Weights are written as fields, not as text that a viewer would have to parse.
- Whole-table counts per group are in `stats`, next to the category names. `totals` is gone.
- The step of 2^41 between lanes is fixed by the spec, not written in each file.
- The checksum in every piece is required.

## After Antigravity's review

I tested its main claims again instead of taking them over.

| Claim | Result |
| :-- | :-- |
| My `below.groups` counts rows twice when only some child tiles are loaded | True. Up to 4.65 times the real number in random part-loaded views. Replaced by `groups.<column>` |
| Missing groups were added to group 0 | True for my test script. The builder itself keeps them as missing |
| Dividing weighted sums by all the light is wrong when colours are missing | True. With 15% made-up gaps, the average colour was off by 0.12, and up to 0.36. Our Gaia source has no missing colours, so today's results are not affected. The complete DR3 has many, and DR4 probably will too |
| Tile borders do not need blending at 32x32 | True. At borders between zoom levels the false step is 0.7%, against 0.5% elsewhere and 17% with loaded stars only. At 16x16 it does need blending: 4.0% without, 1.7% with |
| Rows inside a tile must stay in priority order | True. The spec already requires it, and picking in deepgraph uses it to choose the brightest star. My idea of sorting by row number is dropped |
| Bright stars sit in deeper tiles of the full Gaia file | True. Stars brighter than magnitude 12 make up 11% of all light and are not in the first three levels. Spread over a grid cell they would be soft blobs, not points |
| Never turn a lane number into z/x/y | Good rule, but nothing broke: 600,000 random numbers up to lane 2,729 came back right |

Picture of the borders: `logs/assets/2026-12-26_v02_tile_borders_lmc.png`.

**Bright stars** were the open question. They are tested in the next section.

For deepgraph's loader, I checked these in its code and agree:

- Reading neighbours together needs a limit of 8 MiB per request. The local servers refuse more than 64 MiB, and my test made requests of 83 MB.
- On hover, fetch only the row number and the columns shown.
- Asking for a new column that is not loaded clears every tile today. It must add the column to the loaded tiles instead.
- The sky view brightens each star before adding them up. Stored light can only be added correctly if the brightening happens once, at the end.

## Bright stars

**The question:** some bright stars sit in tiles that are not loaded in the first view. Does one stored sum of light per cell still give the right picture?

**Answer:** on the full sky yes, zoomed in no. Store the light split by magnitude, in steps of 2. That is still only counts and sums, and the viewer can then apply any brightness limit.

Each view was compared with drawing every star, using the brightness rule from December (`2026-12-23_08`). In that rule each star has a brightness limit that depends on the zoom. "Loaded" means the tiles deepgraph would load at that zoom.

**Full sky, all 1,348,176,623 stars, levels 0 to 2 loaded:** 59% of the drawn light is in stars that are not loaded, but only 497 of those stars are brighter than the limit. One sum brings the typical error from 42% to 0.3%. Splitting by magnitude changes nothing here. With a stricter limit (magnitude 12), one sum is off by 8.1% and the split by 0.4%.

**Zoomed in, typical error after a wide blur (worst 1% in brackets):**

| | Stars loaded | Loaded only | One sum | Split at magnitude 12 | **Steps of 2 magnitudes** |
| :-- | --: | --: | --: | --: | --: |
| Large Magellanic Cloud, zoom 36 | 30% | 17.4% (79.5%) | 0.0% (3.7%) | 0.0% (3.7%) | **0.0% (1.3%)** |
| Large Magellanic Cloud, zoom 114 | 48% | 40.5% (69.3%) | 10.1% (66.8%) | 2.1% (6.0%) | **1.0% (1.5%)** |
| Small Magellanic Cloud, zoom 80 | 78% | 0.0% (51.2%) | 0.0% (22.4%) | 0.0% (4.6%) | **0.0% (1.3%)** |
| 47 Tucanae, zoom 80 | 75% | 0.0% (51.2%) | 0.0% (22.4%) | 0.0% (4.6%) | **0.0% (1.3%)** |
| Baade's Window, zoom 36 | 10% | 80.9% (87.4%) | 32.4% (128.3%) | 23.7% (47.4%) | **1.5% (2.4%)** |
| Carina, zoom 36 | 21% | 50.9% (70.1%) | 0.7% (18.5%) | 0.7% (18.5%) | **0.5% (1.4%)** |

Andromeda (zoom 48), Triangulum (150) and Omega Centauri (114) have all their stars loaded already, so nothing changes there. The 47 Tucanae view includes part of the Small Magellanic Cloud, and its errors come from there.

- **One sum fails when zoomed in** because the limit is then fainter than many of the stars not loaded. It leaves bright rectangles in the picture.
- **Steps of 1 magnitude** are no better in practice (1.3% instead of 1.5% in Baade's Window).
- **Size for full Gaia, estimated from the Large Magellanic Cloud:** one sum 51 MB, steps of 2 magnitudes 84 MB, steps of 1 magnitude 104 MB.

**Sums of all rows, not only the rows below.** If the sums cover every row in a tile's area, the viewer subtracts the stars it has loaded. It can then use sums from deeper levels than the stars. On the Large Magellanic Cloud, counts were exact in every cell, and light was right to 0.0005% or better.

| Full sky, stars of levels 0 to 2, one sum | Download for the sums | Typical fine error at the Galactic centre (worst 1%) |
| :-- | --: | --: |
| Sums of level 2 | 0.11 MB | 4.9% (59%) |
| Sums of level 3 | 0.41 MB | 3.1% (31%) |
| **Sums of level 4** | **1.53 MB** | **1.6% (13%)** |
| Sums of level 5 | 5.82 MB | 0.6% (4%) |

This brings back the dust lanes. It costs about 180 MB instead of 84 MB for full Gaia with steps of 2 magnitudes, or 0.5% of the file. I recommend it, and the draft uses it. It is new since Antigravity's review.

**Two rules came out of the test:**

- **A row's cell must come from the rounded place stored in its tile,** not from the original coordinates. My first run mixed the two, counted bright stars twice, and was wrong by more than 100 times in places. The numbers above are from the corrected run.
- **The viewer must smooth the stored light inside each tile, not across tile borders.** Smoothing across leaves a visible thin line, up to 17% wrong for about three pixels on each side. Kept inside, only the pixel on the border itself is wrong, by up to 20%, because my script gives that whole pixel to one tile.

**Other options, not needed now:**

- Loading level 3 as well makes the full sky sharper (typical fine error 3.1% to 1.2%), but the finer sums do that with a smaller download.
- Filling tiles by brightness alone would leave 17,005 stars brighter than magnitude 12 below level 3, instead of 614,884. But the first tiles would then hold only bright stars, which is a poor sample for the other Gaia views.

Pictures: `logs/assets/2026-12-26_v02_bright_stars_full_sky.png`, `logs/assets/2026-12-26_v02_bright_stars_zoomed_in.png`, `logs/assets/2026-12-26_v02_bright_stars_tile_lines.png`.

## Antigravity's second review

It agreed with the split, the sums over all rows and smoothing inside tiles, and asked for four rules. I tested each one.

| Its point | Result |
| :-- | :-- |
| Split colour by magnitude too | **Yes, a clear gain where it is dense.** See the table below |
| One sum loses faint stars to 32-bit rounding | True on paper, but not visible: 64-bit sums gave the same colour error in all 5 views and on the full sky. A star that bright decides the colour of its cell anyway |
| Fix the cell formula to 65535 | **Yes, with one change.** Its formula puts a row at exactly 65535 into the neighbouring tile: 269 of 16,375,266 rows in the Magellanic Cloud test. The totals stay right, but single areas are wrong. The spec uses whole numbers and keeps every row in its own tile: 0 rows wrong |
| A rule for branches that stop early | **Yes.** Use the coarser cells there. Exact in every random part-loaded view tested. One addition: an area without a child tile can still hold rows of the tile above it |
| Brighten once at the end, and share the pixel on a tile border | Agreed. This is for deepgraph, and the spec says to add light before any brightness curve |

**Colour (bp_rp) of the drawn light, typical error in magnitudes (worst 1% in brackets):**

| | Loaded only | Light split, colour in one sum | **Both in steps of 2 magnitudes** |
| :-- | --: | --: | --: |
| Large Magellanic Cloud, zoom 114 | 0.137 (0.300) | 0.007 (0.052) | **0.005 (0.027)** |
| Small Magellanic Cloud, zoom 80 | 0.000 (0.194) | 0.000 (0.022) | **0.000 (0.007)** |
| Baade's Window, zoom 36 | 0.236 (0.570) | 0.017 (0.064) | **0.005 (0.028)** |
| Carina, zoom 36 | 0.110 (0.304) | 0.002 (0.023) | **0.002 (0.012)** |

- **What stays:** the viewer turns the average bp_rp of hidden stars into a colour, instead of averaging the colours of single stars. With a test colour scale this shifts colours by up to 6 of 255 in the Large Magellanic Cloud, split or not.
- **Size for full Gaia (estimates):** cells and counts 57 MB, light 118 MB, colour 119 MB, all split; temperature 63 MB, not split. Together about 360 MB, or 1% of the file. Colour in one sum would save about 90 MB.

**Checked with the new reader and validator:** 40 new tests, 137 in all. They include 25 random part-loaded views and 37 deliberately broken files, each reported with the right message. The Gaia sample (149,942 rows) and the LMSys sample (100,000 rows) were turned into 0.2 and are valid.

## Antigravity's third review

It approved section 7 of the spec for the next step and raised small points:

| Its point | Result |
| :-- | :-- |
| Find a `split.step` that is too small without reading rows | **Done.** The validator now compares the column's `min` and `max` with the Int16 limits. Before, archives above 20 million rows passed |
| Does the Rust `pmtiles` crate store identical pieces once? | **Yes** (0.23.0). Directory entries can then point back in the file or cover several ids. In the LMSys sample, 646 pieces have 595 different contents; in the Gaia sample, 3,904 have 3,861. It saves less than 0.5% of the bytes, but readers must not assume that pieces follow each other. The spec now says so, and a new test reads such a file |
| Rebase onto the public 0.1.2 commit | To do after 0.1.2 is on `main`. Only `logs/README.md` conflicts |
| Two spaces at the end of line 3 of the spec | Kept. They are Markdown line breaks; without them, Status and License run together on one line |

140 tests pass, 3 of them new.

## Check of Antigravity's plans for deepgraph

Its plans of 27 December for reading 0.2 fit the spec. Five points to change:

| Point | Why |
| :-- | :-- |
| Keep light in 32-bit floats, not `rgba16float` | 16-bit floats turn a star fainter than about magnitude 18.8 into 0. That is 78% of the 16.4 million stars in the Magellanic Cloud test. With cells 8 pixels wide, the faint light vanishes in 74% of cells at zoom level 8 and in all of them at level 10. Scaling it up does not solve it: with a scale that keeps the faint light, the brightest cell at level 6 reaches 369,616, above the 16-bit limit of 65,504 |
| Use `n` to see that nothing is hidden | In the Gaia sample, all 125,878 cells with nothing hidden kept a small rounding leftover. Dividing two leftovers gives a random colour |
| Load only the index parts of the lanes in use | With 15 to 20 lanes the full Gaia index grows from 0.1 MiB to an estimated 1.3 to 1.7 MiB. One lane needs about 0.09 MiB, and its parts lie next to each other |
| Fetch `row_id` only for picked rows, row lists and neighbours | It is 12% of the Gaia sample, twice an ordinary column. Range filters on a column do not need it |
| Read the cell count and the step from the file | 32 cells and 2 magnitudes are only what fits Gaia |

The first two are now in the spec.

## Limits

- **Filters.** Stored counts are exact for the whole table and for whole tiles, one column at a time. With a filter over several columns, the viewer must count rows. For LMSys it can load every row. For Gaia, a filtered view stays an estimate.
- **Two columns at once.** Counts for every pair of 4 LMSys columns are 1,464 numbers, so whole-table pairs are cheap. They are not in the draft.

## Not tested

- Drawing in deepgraph, and a real network. The connection was simulated.
- Temperature outside the Large Magellanic Cloud.
- The real full-Gaia sizes. They are estimates from the Large Magellanic Cloud.
- Build time and memory in the Rust builder.
- The official `pmtiles verify` tool. It is not installed here, and it may complain about lane numbers above the header's zoom level.

## Also found

- `ArrowTilesReader.list_tiles()` reads every tile in the file, not only the index. On the 34 GB Gaia file it nearly filled the memory. Fixed on the branch `spec/0.2` (0.18 s for 36,931 tiles). 0.1.2 still has it.
- LMSys message texts, which the default build drops, would add about 440 to 540 MB as their own lane. Nothing is downloaded until a click, and with small pieces a click then loads about 22 kB. (Corrected later the same day. This line first said 242 MB and up to 3.6 MB per click, estimated from only six tiles.) This would let the Facets successor show the full message.

## Suggested order

1. Write 0.2 into `docs/SPEC.md`, with the reader and validator. **Done** on the branch `spec/0.2`.
2. Lanes in the builder, then in deepgraph's loader.
3. Tables without a map.
4. Counts and sums in the builder, then in deepgraph.

Scripts: `logs/assets/v02_prototype/` (not in git, like the pictures).
