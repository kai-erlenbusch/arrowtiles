---
log_id: 2026-12-26_06
date: 2026-12-26
type: WALKTHROUGH
status: executed
scope: [arrowtiles]
source_artifact: null
conversation_id: 7a2f9c44-9005-40d6-b278-3006b1b1b04c
---

# The Builder Writes Format 0.2, With Better Packing

Local commits on the branch `spec/0.2`: `510c6b6` (builder) and the packing commit after it. Nothing is pushed or published. deepgraph cannot open 0.2 yet.

## Answer

`arrowtiles build ... --format 0.2` writes a complete 0.2 file: separate columns, rows per group, and counts and sums of the rows below each tile. With the new packing, the files are smaller than 0.1 although they hold more. 0.1 stays the default, and its files are byte for byte the same as those of version 0.1.2.

| | 0.1 | 0.2 before packing | **0.2 now** | Change from 0.1 |
| :-- | --: | --: | --: | --: |
| 30 million stars, part of the sky | 787.5 MB | 840.6 MB | **727.6 MB** | -7.6% |
| Nine dense star fields, 135 million stars | 3,390.5 MB | 3,448.3 MB | **2,926.4 MB** | -13.7% |
| Large Magellanic Cloud, 16.4 million stars | 406.8 MB | 413.6 MB | **349.9 MB** | -14.0% |
| LMSys, 4 columns | 29.4 MB | 29.0 MB | **25.8 MB** | -12.3% |
| LMSys, all default columns | 170.2 MB | 169.5 MB | **165.9 MB** | -2.5% |
| Gaia sample, 149,942 stars | 4.5 MB | 6.6 MB | **5.9 MB** | +32% |

Small Gaia files still grow, because the grids are large next to a few stars. `--area none` avoids that.

**Time and memory** on the 30 million stars, two runs each: 21.2 and 22.2 s against 19.1 and 20.0 s for 0.1, with a peak of 2.46 and 2.41 GB against 2.26 and 2.27 GB (limit set to 8 GB). The 135 million stars took 122 s against 104 s, one run each, both with a peak of 3.1 GB.

**Full Gaia, estimated from these files:** 29 to 31 GB instead of 34 GB.

## The 3% size limit

The plan said that a 0.2 file of the 30 million stars may be at most 3% larger than 0.1. That was my own rough guess. The first version was 6.7% larger: 0.75% for separate columns and 6.0% for the grids of 32 x 32 cells. Work stopped there. After the talk about it, the grids stayed at 32 x 32 and packing was added.

This file is an unfavourable case for grids, with few stars per tile. In the 135 million star file, the grids add 1.0% before packing and 0.8% after it.

## Packing

Each lane can say how its numbers were rearranged before Zstd (SPEC §7.2). Zstd and its level (3) are unchanged, and nothing is rounded.

| `"packing"` | What it does | Used for |
| :-- | :-- | :-- |
| `"shuffle"` | All first bytes together, then all second bytes, and so on | Row numbers, other number columns, sums |
| `"delta-shuffle"` | The same, on the step from the row before | The sorted column, grids, group counts |
| none | | Places, true/false, up to 256 categories |

Lane sizes on the 30 million stars:

| | Before | Now |
| :-- | --: | --: |
| Brightness (sorted) | 96.2 MB | 34.2 MB |
| Row numbers | 87.9 MB | 73.5 MB |
| Colour | 99.6 MB | 90.0 MB |
| Parallax | 110.3 MB | 104.7 MB |
| Motion (2 columns) | 223.1 MB | 214.5 MB |
| Temperature | 48.1 MB | 43.9 MB |
| Grids and sums | 47.3 MB | 38.5 MB |

**Tried and left out**

- **Higher Zstd levels:** level 9 saves almost nothing. Level 19 saves about 5% alone, or 2 to 3% on top of packing, but compresses about 30 times slower.
- **Packing places:** saves 0.6%.
- **Rounding:** the file would no longer hold exactly Gaia's numbers.
- **Pcodec, ALP, bit packing:** discussed, not tested. They need their own decoder in the browser.

**Undoing it in JavaScript** (Node 24, same engine as Chrome, computer busy with other work), on the 12 largest tiles of the Magellanic Cloud file: 0.6 ms per 100,000 rows for `shuffle`, 0.7 ms for `delta-shuffle`, 1.1 ms for 64-bit row numbers. All 96 columns came out equal to the 0.1 file. Zstd alone took 1.4 ms on made-up numbers, in a native version that is probably faster than the one in deepgraph. The script is `unpack_real.mjs`; its loops can be used in the loader.

## Hidden light and colour in real views

135 million stars from the Gaia source in nine views. "Every star" is compared with "loaded stars plus the stored sums", read from the file that the builder wrote. Typical error, worst 1% in brackets.

| Same levels loaded as in the earlier test (`_04`) | Loaded | Light: loaded only | Light: with sums | Colour: loaded only | Colour: with sums |
| :-- | --: | --: | --: | --: | --: |
| Large Magellanic Cloud, zoom 36 | 30% | 17.4% (79.5%) | **0.0% (1.3%)** | 0.068 (0.391) | **0.001 (0.008)** |
| Large Magellanic Cloud, zoom 114 | 49% | 40.5% (69.3%) | **1.0% (1.7%)** | 0.137 (0.300) | **0.005 (0.027)** |
| Small Magellanic Cloud, zoom 80 | 78% | 0.0% (51.2%) | **0.0% (1.5%)** | 0.000 (0.194) | **0.000 (0.007)** |
| 47 Tucanae, zoom 80 | 75% | 0.0% (51.2%) | **0.0% (1.5%)** | 0.000 (0.194) | **0.000 (0.007)** |
| Baade's Window, zoom 36 | 10% | 80.9% (87.4%) | **1.5% (2.4%)** | 0.236 (0.570) | **0.005 (0.028)** |
| Carina, zoom 36 | 21% | 50.8% (70.1%) | **0.5% (1.4%)** | 0.109 (0.304) | **0.002 (0.012)** |

Andromeda, Triangulum and Omega Centauri have all their stars loaded here. With two levels fewer loaded, Andromeda goes from 60.9% to 4.9% and Omega Centauri from 66.8% to 2.1%. All other views stay at or below 2.1%. The number of hidden stars was right in every cell of every view.

The results match the earlier test, which used simulated sums. The views were computed, not drawn in deepgraph.

## Group counts

| Column on LMSys (2.8 million rows, 221 tiles) | Size |
| :-- | --: |
| 4,096 groups, spread at random | 0.42 MB |
| 4,096 groups, a few large ones | 0.43 MB |
| 2,583 groups, one per map area | 0.02 MB |

So every category column keeps its counts. The piece grows with tiles times groups, though, and a billion-row table could pass the 64 MiB limit of one piece at the very end of a build. Now the builder leaves out the counts per tile above 8.4 million entries, with a warning. The counts for the whole table are always stored.

## How it was checked

- **Tests:** 170 pass, 30 of them new. The builder's files equal those of the slow plain-Python writer in every row, cell, count and group. Sums agree within the rounding of a 32-bit number.
- **Always the same file** for other region sizes, memory limits, thread counts and input orders, and after `--resume`.
- **0.1 unchanged:** the SHA-256 of seven builds is the same as with 0.1.2, up to 30 million stars.
- **Validator:** passes on all LMSys, Magellanic Cloud, Gaia patch and 30 million star files. It recounts every sum up to 20 million rows, so not in the last one.
- **Packing:** 54,556 pieces hold exactly the same values with and without it. A test also undoes it one number at a time, following only the text of the spec.
- **LMSys groups** (`model`, `role`, `language`) equal DuckDB's counts.

## Different from the plan

- **Sums** are added as 64-bit numbers in the fixed order of the tiles, not as 128-bit whole numbers. Order still cannot change the file.
- **Commits:** separate columns, group counts and sums are one commit, not three.
- **Packing** was not in the plan.
- **Wide tables:** the test with 300 columns gets its statistics handed in. The builder's statistics query is slow for hundreds of columns, also in 0.1.2: more than 25 s for 300 columns and 1,500 rows. Not changed here.

## Not done

- Opening 0.2 in deepgraph. Its loader must also undo the packing.
- Tables without a map.
- A full Gaia build.
- Speed of unpacking in a real browser.

Scripts: `logs/assets/v02_builder/` (not in git).
