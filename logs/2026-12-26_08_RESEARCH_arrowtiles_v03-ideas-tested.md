---
log_id: 2026-12-26_08
date: 2026-12-26
type: RESEARCH
status: executed
scope: [arrowtiles, deepgraph]
source_artifact: null
conversation_id: 7a2f9c44-9005-40d6-b278-3006b1b1b04c
---

# Ideas for Format 0.3, Tested

Antigravity's research report of 2026-12-26 lists ideas for the format after 0.2. This log checks its main numbers on our own files. Nothing was built.

## Answer

| Idea | Result |
| :-- | :-- |
| Links and text for one clicked dot | Good. One lookup method can serve both. |
| Histograms per tile | Good and cheap. Exact inside whole tiles, an estimate where a lasso cuts a tile. |
| 16-bit numbers on the GPU | Works for parallax. Needs no format change. |
| White dwarfs missing from the overview | True. A small count map plus a few reserved places fixes it, but reserved places break a rule of the 0.2 spec. |
| Skipping tiles while filtering | Saves almost nothing for common filters. |
| FSST for text | Larger than Zstd in pieces of 64 kB. |

## Skipping tiles

Share of the rows in tiles at level 3 and deeper that would not be downloaded, LMSys in format 0.2 (200 such tiles):

| Filter | Matching rows in these tiles | Rows saved |
| :-- | --: | --: |
| `clusters_14 = 3` (1% of all rows, the report's best case) | 6,893 | 37% |
| `num_of_tokens >= 2048` | 237 | 42% |
| `flagged` | 89,959 | 1.1% |
| `clusters_28 = 12` | 212,542 | 0.2% |
| Middle one of the 14 topics | | 0% |
| Middle one of the 25 models | | 0% |

- The report looked at 60 tiles of the old 0.1 file, which has 31,452 small tiles at these levels. Even there, `flagged` saves 21% of the rows and `clusters_28 = 12` saves 14%.
- Its Spanish example cannot match anything: all 2,835,490 rows are English.
- The `groups` lanes of our 0.2 file cover `language`, `model` and `role`. The topics and `flagged` are numbers and have none.
- Gaia, 30 million stars: `parallax > 5` saves 0.2% of the rows, `|pmra| > 100` 5%, `parallax > 20` 31%.

## Text

- The mean text is 529 bytes (median 207, 99% under 2,605), not 1,572.
- Zstd in pieces of 64 kB: 33% of the raw size, about 496 MB for all of LMSys, 21 kB per click. **Corrected in log `2026-12-26_09`:** in the order of the tiles it is 554 MB and 24 kB per click.
- FSST: 58%, about 879 MB. Measured with DuckDB's FSST, which refuses long texts, so they were cut into pieces of 500 letters.

## White dwarfs and the HR diagram

- Levels 0 to 2 of the full Gaia file: 1,650,899 stars, 13 in the report's white dwarf box. Confirmed.
- That box is not only white dwarfs. In the 30 million star file it holds 211,211 stars, and only about 14% have a trustworthy distance (parallax above 5 times its error). **The errors are typical values for each brightness, from memory.** Our files have no `parallax_error`, and neither do the source files we kept.
- One star for each cell of a 256 x 256 grid can never need more than 65,536 places, 4% of the overview and not 10%. The 30 million stars fill 37,737 cells.
- One star per cell shows where stars exist, not how many. The picture needs real counts as well. A 1024 x 1024 count map of the 30 million stars takes 0.34 MB, and at most 4.2 MB for any number of stars. It cannot be filtered.
- Reserved places break SPEC §5.2: every row of a full tile must have higher priority than the rows below it. Our validator does not check that rule, so it would accept the file. This needs a spec change.

## Histograms under a lasso

16 steps of brightness, a round lasso, tiles loaded as at that zoom. For tiles cut by the lasso, the stored bars were scaled by the share of the tile's stars inside it. That share was exact here, so a real viewer would do a little worse.

| Lasso | Stars inside | Error over all bars | Worst bar |
| :-- | --: | --: | --: |
| 30 million star file, large | 2,847,810 | 0.21% | 1.2% |
| 30 million star file, small | 841,034 | 0.03% | 0.1% |
| Large Magellanic Cloud, large | 3,922,957 | 0.35% | 1.2% |
| Large Magellanic Cloud, small | 708,623 | 3.0% | 7.1% |

## 16 bits on the GPU

Parallax squeezed to 16 bits between the lowest and highest value of its tile: of 8.6 million stars with a trustworthy distance, 0.0% change brightness by more than 0.02 magnitudes. Exact values must still come from the file on a click. Other columns were not tested.

## Correction to earlier logs

`2026-12-26_06` and `2026-12-26_07` called the 30 million star file "whole sky". It is the first source file and covers only part of the sky. Both tables now say so. The measured numbers do not change.

## Not tested

Links on a graph of millions of dots, drawing speed with 16-bit numbers, and the 3D and GPU unpacking ideas.
