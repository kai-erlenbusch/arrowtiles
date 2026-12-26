---
log_id: 2026-12-25_04
date: 2026-12-25
type: AUDIT
status: draft
scope: [deepgraph, arrowtiles]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Checking Antigravity's Review of the loaders.gl Study

Antigravity named five things the loaders.gl study (`2026-12-25_02`) missed. I checked each in deepgraph (`0efddc7`), loaders.gl (`14b2914`) and the PMTiles library (4.5.0), and tested them on the current Gaia file. No code was changed.

| # | Point | Verdict |
| --- | --- | --- |
| 1 | Switching views reloads everything | **Right, and the most useful.** Part of it can be fixed without a new file format. |
| 2 | Give each column its own tile ID | **Right, better than my sketch.** The time gain is small and the index gets bigger. |
| 3 | PMTiles already loads its index in pages | **Right about PMTiles, but it does not solve the 3D box list.** |
| 4a | Replace `p-queue` to reorder downloads | **Not needed.** The installed version can already do it. |
| 4b | Add a guard against a server sending the whole file | **Wrong.** The guard is already there. |
| 5 | Time the byte split first | **Fair.** Timed below: cheap, but it can wait. |

## 1. Switching views

`setRequestedColumns` in `src/PMTilesClient.ts` drops every tile when the new view needs a column that is not loaded. Measured in the running app, whole sky:

| Switch | Tiles dropped | Downloaded again |
| --- | ---: | ---: |
| Colour to distance | 21 of 21 | 52.3 MB |
| Distance to motion | 21 of 21 | 52.3 MB |
| Motion back to colour | 21 of 21 | 52.3 MB |

At 100 Mbit that is about 4.2 s each time (model).

**A fix that works with today's file.** Each downloaded tile already contains every column; the app throws most of them away. I asked the running app to keep all seven Gaia value columns:

| | Today | Columns kept |
| --- | ---: | ---: |
| Downloads when switching | 21 | 0 |
| Graphics memory, 21 tiles | 19.8 MB | 52.8 MB |

The distance view looked the same both ways. Conditions:
- Memory needs a limit in bytes first. After visiting eight places, about 240 tiles used 537 MB instead of 176 MB (measured).
- Files with many columns, such as LMSys, should keep only the columns that the app lists.

Fetching only the missing column needs the v0.2 layout.

## 2. Where the columns go in the file

My report put a small table inside each tile. Antigravity is right that a new tile would then need two steps. I also overlooked that the November notes (`2026-11-21_07`) already planned column groups with their own IDs.

Same loading model as before, 100 Mbit and 40 ms wait, four drawn columns, no byte split:

| View | Today | Table in each tile | Own ID per column |
| --- | ---: | ---: | ---: |
| Whole sky | 4.22 s | 1.86 s | 1.73 s |
| Andromeda 64x | 2.34 s | 1.07 s | 1.03 s |
| Large Magellanic Cloud 64x | 11.00 s | 4.58 s | 4.57 s |
| Omega Centauri 64x | 5.91 s | 2.63 s | 2.49 s |
| Galactic centre 64x | 15.48 s | 6.45 s | 6.37 s |

The own-ID layout saves 0 to 0.14 s over the table across nine views. Almost all of the gain comes from separate columns.

**The index is not free.** It has one entry for each column of each tile:

| Layout | Index size |
| --- | ---: |
| Today | 110 KB |
| Own ID, all of one column stored together | 854 KB |
| Own ID, each tile's columns stored together | 2,457 KB |

- With these IDs, a tile's columns are only next to each other in the third layout. The spec's rule that data follows ID order gives the second.
- The second is the better one. The index is smaller, and neighbouring tiles of one column can be joined: adding a column to the whole sky takes 4 reads instead of 21.
- Putting the default columns in one group, as in the November plan, makes the index smaller again.
- The PMTiles library refuses these IDs in its normal call, so deepgraph needs a small lookup function (`2026-11-23_02`).

## 3. Index pages

PMTiles does split its index into pages. Today's file has 36,931 tiles and a 110 KB index; the review's "193,000 tiles, 367 KB" comes from an old code comment. At 3 bytes a tile, the 16 MiB limit is reached at about 5.6 million tiles.

But in a Skymap-style file, many small boxes share one download. The PMTiles index lists downloads, not boxes. The boxes and their light totals still need their own place in the format.

## 4. Queue and guard

- `p-queue` 9.3.5 has `setPriority(id, priority)`. I tested it on waiting jobs and it reorders them. deepgraph only needs to give each download an ID.
- deepgraph's loader wraps the PMTiles `FetchSource`, which already refuses a full-file reply. With a test server that ignored the requested range, it stopped with a clear error after 3 MB. One small gap: the connection stays open, because deepgraph passes its own cancel signal.

## 5. Byte split

Undoing it for the four drawn columns of a 77,000-star tile takes 1.1 ms (Node, Core Ultra 9 275HX). It saves about 0.17 MB per tile, or 14 ms at 100 Mbit. It is worth it on a normal connection even if a laptop is several times slower. On a very fast one it gains nothing.

Antigravity is right that a split tile is no longer plain Arrow. Separate columns give 91% of the saving, so do those first and treat the split as optional.

## Order I suggest

1. Keep columns when switching views, together with a memory limit in bytes. Works with today's file.
2. Reorder waiting downloads with `setPriority`.
3. A small test file with separate columns, own IDs, one column stored together.
4. Byte split later, if still wanted.

A byte limit must never drop tiles that are on screen, or they would be dropped and reloaded forever. Today's code already protects them.

Not tested: a real file in the new layout, a real internet connection and a slow laptop.
