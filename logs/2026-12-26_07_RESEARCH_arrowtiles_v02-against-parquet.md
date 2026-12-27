---
log_id: 2026-12-26_07
date: 2026-12-26
type: RESEARCH
status: executed
scope: [arrowtiles]
source_artifact: null
conversation_id: 7a2f9c44-9005-40d6-b278-3006b1b1b04c
---

# Format 0.2 Against Parquet

Is our own file format needed, or would a well-ordered Parquet file do the same? Parquet opens in almost every data tool. This matters because [COGP](https://github.com/Kanahiro/cloud-optimized-geoparquet) (Parquet with rows ordered from coarse to fine, May 2026) already does nearly what 0.1 does.

## Answer

**Close, on both datasets.** By the rules written before the test, 0.2 does not win clearly anywhere, and neither does Parquet.

| Slow connection (50 ms, 50 Mbit/s) | Parquet / 0.2, time | File size, 0.2 | File size, Parquet |
| :-- | --: | --: | --: |
| LMSys, 2.8 million rows | **0.95** (Parquet a little faster) | 165.9 MB | 159.1 MB |
| Gaia, nine dense places, 135 million stars | **1.15** (0.2 a little faster) | 2,926 MB | 2,976 MB |
| Gaia, part of the sky, 30 million stars | **1.08** | 728 MB | 755 MB |
| Full Gaia, first picture only (index of the right size) | **1.27** | not built | not built |

**Correction, later the same day:** the Gaia value 1.15 holds only if the viewer reads Parquet's page indexes ahead of time, while the user looks at the first picture. I had left that time out. If it is counted, the value is **1.42**, still "close" but near the limit. LMSys does not change. A better Parquet layout was also found. See "Second round".

Above 1 means 0.2 is faster. 1.5 or more would have been a clear win for 0.2, below 0.67 a clear win for Parquet. These limits are my own guess of what a person would notice.

Our counts and sums of hidden rows also fit inside a normal Parquet file. DuckDB and PyArrow read the same rows from it as before. So it could still be one file.

## Times

Middle value of 2 to 5 runs, slow connection. Nearly all runs differed by less than 3%.

| Step | 0.2 | Parquet, better layout | Parquet, other layout |
| :-- | --: | --: | --: |
| **LMSys** | | COGP order | tile order |
| Open and first picture | 505 ms | **415 ms** | 577 ms |
| Other colour | **78 ms** | 82 ms | 86 ms |
| Zoom in, middle of three places | 272 ms | **269 ms** | 323 ms |
| Load all rows, with positions and model | 2,099 ms | **1,820 ms** | 2,533 ms |
| Add a column for all rows | **565 ms** | 578 ms | 607 ms |
| **Gaia, 135 million stars** | | COGP order | tile order |
| Open and first picture | **207 ms** | 263 ms | 272 ms |
| Other colour | 61 ms | 59 ms | **58 ms** |
| Zoom in, middle of nine places | **3,000 ms** | 3,689 ms | 3,743 ms |

| Zoom, Gaia | 0.2 | Parquet, COGP order | Download, 0.2 | Download, Parquet |
| :-- | --: | --: | --: | --: |
| Triangulum | **0.16 s** | 0.22 s | 0.8 MB | 1.1 MB |
| Omega Centauri | **1.35 s** | 1.69 s | 8.1 MB | 9.9 MB |
| Andromeda | **1.62 s** | 2.04 s | 9.8 MB | 12.1 MB |
| 47 Tucanae | **2.73 s** | 3.41 s | 16.7 MB | 20.6 MB |
| Small Magellanic Cloud | **3.00 s** | 3.69 s | 18.4 MB | 22.3 MB |
| Large Magellanic Cloud, close | **5.82 s** | 7.42 s | 36.0 MB | 45.5 MB |
| Large Magellanic Cloud, wide | **7.20 s** | 8.92 s | 44.4 MB | 54.7 MB |
| Baade's Window | **9.40 s** | 11.82 s | 58.3 MB | 72.8 MB |
| Carina | **11.23 s** | 13.77 s | 69.5 MB | 84.9 MB |

The Gaia value for HTTP/1.1 in the next table is less certain: one of its two runs opened slowly.

These zooms download every star of the needed levels at once, so they are the longest case. A viewer shows the coarse levels while the rest arrives.

**Other connections**, Parquet / 0.2, COGP order:

| | LMSys | Gaia, 3 or 4 places |
| :-- | --: | --: |
| 20 ms, 250 Mbit/s | 0.96 | 1.17 |
| No limits | 1.09 | 1.28 |
| Slow, HTTP/1.1 | 0.99 | 1.03 |

## Why Gaia differs

In the nine places, the three columns needed for a picture take 1,011 MB in 0.2, 1,185 MB in Parquet with COGP order and 1,188 MB with tile order.

- **Brightness.** 0.2 sorts the stars of a tile by brightness and stores the differences: 96 MB. COGP order sorts by place, so brightness takes 377 MB, but positions only 406 MB against 540 MB.
- **Tile order in Parquet** keeps most of the gain for brightness (154 MB), but its positions take 634 MB. 0.2 stores them as 16-bit steps inside a tile, Parquet as real coordinates that any tool can read.

LMSys has no such sorted column, so there Parquet's cheaper positions win.

## Full Gaia

There is no 0.2 or Parquet file of all stars. I built files with real rows for zoom levels 0 to 2 and an index as large as for the 1.35 billion stars and 36,931 tiles of our full file.

| | First picture | Index to read first |
| :-- | --: | --: |
| **0.2** | **0.61 s** | 33 kB, then only the needed parts |
| Parquet, 4 million rows per group | 0.77 s | 213 kB |
| Parquet, 1 million rows per group | 0.94 s | 848 kB |
| Parquet, tile order, 1 million rows per group | 1.02 s | 955 kB |
| Parquet, 262,144 rows per group (COGP's default) | 1.53 s | 3,390 kB |

Parquet reads its whole index first, so large files need large row groups. Zooming with groups of 4 million rows was timed in the second round and is not slower.

## Counts and sums inside Parquet

Parquet readers find everything through the index at the end of the file. Bytes that the index does not mention are ignored. I put our stored counts and sums between the last page index and the footer:

| | Added | DuckDB | PyArrow |
| :-- | --: | :-- | :-- |
| LMSys, rows per group | 0.01 MB | same rows | same rows |
| 30 million stars, light, colour and counts | 38.5 MB | same rows | same rows |

Not tested: other tools, and programs that rewrite Parquet files. A rewrite would drop our part.

## Second round

A review of this test raised five objections. I checked those that can be measured, with new rules written first (12 to 16 below).

| Objection | Result |
| :-- | :-- |
| COGP pages do not match our tiles, so counts and sums of hidden rows cannot be used | **Right about that layout.** A new layout avoids it: the tiles of 0.2 in the same order, sorted by place inside each tile. A tile is always loaded whole and exactly |
| Tile order in Parquet is slower than 0.2 everywhere | Only when rows are sorted by brightness inside a tile, as in the first round. Sorted by place it beats 0.2 on LMSys |
| Row groups of 4 million rows only move the cost into every zoom | **No.** The middle zoom takes 3,690 ms, against 3,681 ms with 1 million |
| apache-arrow made 0.2 slow on LMSys | **No.** With the Arrow library deepgraph uses, the first picture takes 501 ms instead of 505 ms. Parquet needs about 1.6 MB of data for it, 0.2 about 2.0 MB |
| Parquet read its page indexes off the clock | **Right, and it matters on Gaia:** 1.42 instead of 1.15. No change on LMSys |
| My Parquet decoder cannot read 64-bit numbers or text | True. The columns in this test did not need it. A real reader needs more code |

| Parquet / 0.2, slow connection | COGP order | **Whole tiles, sorted by place** |
| :-- | --: | --: |
| LMSys | 0.95 | **0.93** |
| Gaia, 135 million stars, indexes read ahead | 1.13 | **1.15** |
| Gaia, 135 million stars, all time counted | 1.41 | **1.42** |
| Gaia, 30 million stars, indexes read ahead | 1.06 | **1.07** |
| Gaia, 30 million stars, all time counted | 1.20 | **1.23** |
| Full Gaia, first picture | 1.27 | **1.42** |

Gaia files with 4 million rows per group. The new layout takes 159.0 MB for LMSys (0.2: 165.9), 2,962 MB for the 135 million stars (0.2: 2,926) and 721 MB for the 30 million (0.2: 728). The 0.2 files include the counts and sums, which would add 38.5 MB to the 30 million stars in Parquet.

The own code of my test readers is about 9.6 kB for Parquet and 2.7 kB for 0.2, compressed, without Zstd and the Arrow library.

**Also true, and against Parquet:** a copy of the file saved by another tool loses our counts and sums. deepgraph already reads the container that 0.2 uses, because 0.1 uses it too. The Rust builder has no Parquet writer yet.

## What I conclude

**Changed later the same day: I now recommend keeping 0.2.** My strongest reason for Parquet was that the Facets successor could use one file for its charts and its dots. The owner pointed out that it is not limited to `.arrowtiles`, so that reason is gone. What is left is that other tools could open the file directly, which does not outweigh slower Gaia views and the rework. The decision is the owner's.

My first recommendation was to put the rows in Parquet and our counts and sums inside the same file, instead of finishing 0.2 as a format of its own.

- **For it:** the data opens directly in DuckDB, Python, R and others. Speed and size are about the same. The part that looks new, the stored counts and sums, stays.
- **Against it:** dense Gaia zooms take about 25% longer on a slow connection, the start of full Gaia about 0.9 instead of 0.6 seconds, and the first change of colour 0.11 instead of 0.06 seconds unless the indexes are read ahead.
- **What it costs:** the 0.2 container and its packing would be replaced. Row order, counting, summing and most tests stay. deepgraph needs a Parquet reader instead of a 0.2 reader. It has neither today.
- **Row order:** settled by the second round. Keep whole tiles, and sort by place inside a tile.

## How it was measured

Chrome without a window, a local server that delays and limits the answers, a fresh page for each run, six workers started before the clock. Both readers are my own, with the same download planner, the same Zstd code and the same workers. A general Parquet library would be slower than this reader. Loaded row counts and column sums were equal in all formats wherever the same tiles were loaded. Positions were compared by row count only: the Parquet files were written from the positions stored in 0.2.

Parts with a limited connection ran side by side. A trial that ran alone gave the same times (Andromeda 1,621 and 1,623 ms). Runs without limits ran one after another.

**Not measured:** drawing, the stored counts and sums in the browser, a real server on the internet, phones, more than one user.

**Changed along the way:**

- I had planned zooms in the 30 million star file too, but picked places with almost no stars. They are left out.
- The first runs without limits on Gaia failed because of a memory limit in my test server. I raised it and ran them again.
- Settings were chosen on LMSys first: join requests less than 16 kB apart in both readers, and read the last 256 kB of a Parquet file first.

The scripts and raw numbers are in `logs/assets/parquet_test/`, which is not in git.

## The rules, as written down

1. Same rows, same columns, same zoom levels, same values. Checked with sums over all loaded values.
2. Two Parquet layouts, each with the best encodings I can find, Zstd level 3 like 0.2:
   - COGP: levels from coarse to fine, inside a level sorted by place, pruned with page statistics.
   - Tiles: the row order of 0.2 in a normal Parquet file, with a small table of tiles in the file's metadata.
   Real x and y, readable by any tool. Row group and page sizes are tuned in favour of Parquet before the timing.
3. Both sides get the same care in the reader: one planner that joins nearby requests, same Zstd code, same number of workers.
4. Main number: time until all requested columns are in memory as plain number arrays. Slow connection: 50 ms, 50 Mbit/s, HTTP/2. Median of the runs. Drawing is not included.
5. For each dataset, Parquet is represented by its better layout (one file has to serve all steps).
6. Verdict per dataset from the average (geometric mean) of the time ratios Parquet / 0.2:
   1.5 or more: 0.2 clearly wins. 0.67 to 1.5: close. Below 0.67: Parquet clearly wins.
   These limits are my own guess of what a person would notice.
7. File size is reported. It changes the verdict only if one side is more than 20% larger.
8. The start of a full Gaia file (1.8 billion stars) is tested with an index of the right size, because no 0.2 file of it exists.
9. Kinds of steps: open and first picture, zoom in (middle value over the places), change the colour column, load all rows (LMSys only), add a column for all rows (LMSys only). Each kind counts once in the average. Written before any timing.
10. After the tuning round on LMSys, before the final runs: requests closer than 16 kB are joined (both), Parquet reads the last 256 kB first. Full Gaia means the 1.35 billion stars of our full file, not 1.8 billion.
11. After the first trial, in favour of Parquet: after the first picture, its reader looks up where all other columns are, outside the measured time.

Rules 1 to 8 were written before any measurement, 9 before any timing, 10 and 11 where they say.

### Second round

12. The 0.2 reader uses @uwdata/flechette, as deepgraph does, instead of apache-arrow.
13. Everything is timed twice: with Parquet reading its page indexes off the clock (rule 11), and without that.
14. New Parquet layout "place": the tiles of 0.2 in the same order, but inside a tile sorted by place. A tile is then always loaded whole and exactly, as our counts and sums need.
15. Gaia with groups of 4 million rows is also timed for zooming. The same file layout must be used for the zooms and for the start of full Gaia.
16. The limits of rule 6 stay.
