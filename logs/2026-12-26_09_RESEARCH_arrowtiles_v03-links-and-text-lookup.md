---
log_id: 2026-12-26_09
date: 2026-12-26
type: RESEARCH
status: executed
scope: [arrowtiles, deepgraph]
source_artifact: null
conversation_id: 7a2f9c44-9005-40d6-b278-3006b1b1b04c
---

# Links and Text for a Clicked Dot, Prototype for 0.3

Can one `.arrowtiles` file on a plain web server give a clicked dot's links and full text, without a server program? This is a throwaway prototype. No builder, reader or spec file was changed.

## Answer

**Yes.** On a slow connection (50 ms, 50 Mbit/s) a click takes about 60 ms in Chrome, for links, neighbour places and text together. Jumping on to a neighbour that is not loaded takes the same. The rules were written before measuring (`logs/assets/links_text_v03/RULES.md`), and all passed.

## How it works

1. **One running number per dot.** Dots are numbered through the whole file: tiles in order, rows in order inside each tile. A small list of rows per tile (583 bytes for LMSys) turns tile and row into this number and back.
2. **The directory of the file is the index.** Links and text are cut into pieces of about 64 kB before compression. A piece has the number of its first dot as its id, and its `run_length` is the number of dots in it. The normal PMTiles lookup then finds the right piece. No extra index is needed.
3. **A link** holds the neighbour's number, its exact stored place (`x_u16`, `y_u16` in its own tile) and a weight. The strongest links come first.
4. **A dot with more than 4,096 links** gets a piece of its own, made of several Zstd frames. A viewer sees the length in the directory, reads the first 64 kB and gets the strongest 4,096 links.

Pieces are ordinary Arrow tables with the packing of SPEC §7.2. The lookup code is 1.6 kB gzipped, on top of Arrow and Zstd, which deepgraph already has.

## Data

| Graph | Dots | Link entries | Kind |
| :-- | --: | --: | :-- |
| arXiv co-authors | 16,726 | 95,188 | real |
| LMSys, same conversation | 2,835,490 | 16,811,932 | real, from deepgraph's own example, with its 3,500 "tear" links |
| LMSys, 10 nearest in NCVis | 2,835,490 | 28,354,900 | calculated from the stored 2D places, not from the original embeddings |
| LMSys with hubs | 2,835,490 | 19,511,930 | the second one plus **artificial** hubs: 20 with 5,000 links, 5 with 50,000, 1 with 1,000,000 |

An entry is one line in one dot's list, so a link that both dots list counts twice.

## Correctness

All dots were checked, not a sample: every link, weight, neighbour place and text equals the source in all four files, and every 0.2 piece is unchanged. In Chrome, all clicks and hops also gave the right answer.

## Clicks

Slow connection, 100 random clicks and 100 hops per graph (arXiv 60 and 60). Times include decoding.

| Graph | Middle click | 95% under | Middle hop | Download | Requests |
| :-- | --: | --: | --: | --: | --: |
| arXiv | 65 ms | 67 ms | 65 ms | 91 kB | 2, at the same time |
| Same conversation | 61 ms | 62 ms | 61 ms | 58 kB | 2, at the same time |
| 10 nearest | 62 ms | 63 ms | 62 ms | 67 kB | 2, at the same time |

- About half of the download is links (33 to 42 kB) and the rest is text (24 kB; arXiv names 60 kB).
- **First click:** 121 ms if the directory (110 kB) is only read when needed, 68 ms if it is read when the file opens.
- As ordinary columns, the same click would download the whole tile: 4.7 MB, about 0.8 s (calculated).
- Of 980 clicks and hops, 15 took 164 to 525 ms. They were different dots each time, with normal sizes, so I take them for pauses on the test computer.
- 84 to 87% of the neighbours are in tiles below level 2 (arXiv 50%), so storing their places matters.

## Hubs

| Click on | Slow connection | Download, links and text |
| :-- | --: | --: |
| Hub with 5,000 links | 62 ms | 71 kB |
| Hub with 50,000 links | 65 ms | 89 kB |
| Hub with 1,000,000 links | 66 ms | 93 kB |
| Another dot in the same tile | 62 ms | 60 kB |

The dots beside hubs download 35.3 kB of links on average instead of 33.1 kB. The full list of the largest hub is 8.4 MB. A viewer reads only its start.

## Size

| | LMSys, 0.2 file | Links | Text | Whole file |
| :-- | --: | --: | --: | --: |
| Same conversation | 166 MB | 136 MB | 554 MB | 857 MB |
| 10 nearest | 166 MB | 294 MB | 554 MB | 1,014 MB |

- **Links and text are larger than the map itself.** They cost nothing until someone clicks, but they should be an option of the builder, not the default.
- Much of the links' size is the neighbours' places: without them 64 MB and not 136, or 178 MB and not 294.
- Smaller pieces: 2,048 links per piece halve a click's links to 17 to 21 kB, for less than 2% more file.
- Text takes 554 MB and not the 496 MB in log `2026-12-26_08`. That estimate used texts in source order, where a conversation's messages lie together.

**Against the reviewed proposal** (tile and row in tile, and a 16-bit place on the whole map): the size is the same (298 against 294 MB). One running number is simpler, and the places are exact. A 16-bit place on the whole map is off by several pixels at deep zoom (calculated).

## Links between areas and groups

Real counts and weight sums only, no curves. Every link is counted once, and all totals match.

| | Same conversation | 10 nearest |
| :-- | --: | --: |
| Areas 16 x 16 | 0.10 MB | 0.22 MB |
| Areas 32 x 32 | 0.49 MB | 1.34 MB |
| Areas 64 x 64 | 1.56 MB | 5.51 MB |
| Topic to topic (28) | 0.003 MB | 0.008 MB |

- At 16 x 16, the 1,000 largest pairs hold 80% and 70% of the links between different areas. At 32 x 32 it is 46% and 40%. So about 16 x 16 suits an overview, and finer grids are for zooming in.
- 30 to 39% of the links stay inside one area at these two sizes.

## Open before this can go in the spec

- **Unknown lanes: solved on 2026-12-27, see below.** Our 0.2 reader refused a file with a lane kind it did not know.
- Whether links have a direction, and whether a dot can have more than one kind of link.
- The running number needs 8 bytes instead of 4 above 4.29 billion dots.

## Follow-up on 2026-12-27

**0.2 viewers now skip lanes they do not know** (SPEC §7.2 and §7.7, reader and validator). A skipped lane keeps its position, and its schema, packing and pieces are not checked. The validator warns. Links and text can therefore be added to a `"0.2"` file.

- Both test files open in the reader, with every tile equal to the plain 0.2 file. The validator accepts them with three warnings.
- The validator first refused them, and rightly so: the prototype had left out the end marker that SPEC §2 requires in every piece. Both files were rebuilt and checked again.
- The rebuilt files hold up to **2,048 links per piece**. LMSys: 41 kB and 58 ms per click instead of 58 kB and 61 ms. Links take 137.8 MB instead of 135.8, and the directory 122 kB instead of 111.

**Optional extra columns on links** were suggested in review, so that deepgraph can colour and name neighbours that are not loaded. Sizes with 2,048 links per piece:

| Extra column | Graph | Links without | Links with |
| :-- | :-- | --: | --: |
| Topic of the neighbour | same conversation | 138 MB | 149 MB (+8%) |
| Topic of the neighbour | 10 nearest | 295 MB | 316 MB (+7%) |
| Place in a second layout | same conversation | 138 MB | 205 MB (+49%) |
| Place in a second layout | 10 nearest | 295 MB | 375 MB (+27%) |
| Name of the neighbour | arXiv | 0.73 MB | 1.53 MB (+110%) |

- A group column is cheap. A second layout and names are not, so each needs its own switch in the builder.
- A stored group only helps while the map is coloured by that column.
- A direction column was not measured.

## Not tested

Drawing the arcs in deepgraph, a graph on a file as large as full Gaia, and building the links with bounded memory. The prototype held each graph in memory.

## Files

Scripts, answers and the two test files `arxiv.arrowtiles` and `talk.arrowtiles` are in `logs/assets/links_text_v03/` (not in git).
