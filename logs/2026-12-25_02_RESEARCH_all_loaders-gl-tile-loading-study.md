---
log_id: 2026-12-25_02
date: 2026-12-25
type: RESEARCH
status: draft
scope: [deepgraph, arrowtiles]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# loaders.gl: What Its Tile Loading Teaches Us

loaders.gl loads 3D tiles, point clouds and PMTiles in the browser. Code: https://github.com/visgl/loaders.gl (MIT, read at commit `14b2914`, 2026-12-25). Some of the 3D tile files are derived from Cesium (Apache 2.0).

I read how it chooses tiles, orders downloads, limits memory and reads one big file. I did not read its mesh, terrain or map-tile decoding. I then tested its ideas on our real Gaia and LMSys files. Nothing here is approved work.

## The short answer

1. **Its main loading ideas do not make our current files load faster.** I expected joined reads to help. They did not.
2. **The tests showed our real cost: we download columns we do not draw.** The first whole-sky Gaia view is 52 MB. The four drawn columns need 17 MB, or 14 MB with the byte-split trick from mudm-tools.
3. **Three smaller ideas are worth taking**, mostly for 3D: a memory limit in bytes, "biggest on screen first", and loading the list of boxes in pages.

## How it works

**Joining reads** (`range-request-scheduler.ts`). It collects reads, sorts them by position in the file, and joins two when the gap is 64 KB or less and the result is 8 MB or less. Six run at once.
- Sorting by file position loses the "centre first" order.
- A joined read is only cancelled when every tile in it is unwanted.
- No tile in it can be drawn until the whole read has arrived.

**Choosing tiles** (`tileset-traverser.ts`, `tiles-3d-lod.ts`). It works out how many pixels of detail a box is missing, from the box's own detail size, its distance and the screen height. It opens the box if that is above a limit.

**Order** (`tiles-3d-request-priority.ts`). Rough tiles first, then the centre of the view, then the largest missing detail. The order is worked out again whenever a download slot opens. Edge tiles wait until the camera has been still for 0.2 s.

**Memory** (`tileset-cache.ts`, `adjustScreenSpaceError` in `tileset-3d.ts`). The limit is 512 MB plus 512 MB of slack. Above that it lowers detail 2% at a time until it fits.

**Point clouds** (`point-cloud-tileset.ts`). A separate, simpler class: biggest box on screen first, stopping at 2 million points. It never cancels a download or frees a tile, so Skymap's code is the better model for stars.

**One-file point clouds** (`copc/`). The list of boxes is itself stored in pages and loaded as needed.

## What deepgraph already does

Read in `src/PMTilesClient.ts` and `src/lib/RenderLoop.ts` (at `06a6f39`):

| Idea | deepgraph today |
| --- | --- |
| Rough tiles first, then the centre | Yes |
| Cancel tiles that left the view | Yes. loaders.gl only drops tiles still waiting in its queue |
| Tile list kept in memory | Yes |
| Reorder waiting tiles when the view changes | No, a tile keeps its first place |
| Join nearby reads | No. Its queue passes on six reads at a time, so joining would have to happen before the queue |
| Memory limit | 250 tiles, whatever their size |

## Test 1: joining reads

I used deepgraph's own rule for picking tiles on the real files, in 19 views: the whole sky, and Andromeda, Triangulum, both Magellanic Clouds, Omega Centauri, the Pleiades and the Galactic centre at 16x and 64x, plus four LMSys views. "Kept in order" is my variant: joined reads up to 2 MB, sorted by importance, with tiles handed out as they arrive.

Over a real connection (local server, 40 ms wait, 100 Mbit, Node, six at a time):

| View | Way of asking | Reads | Middle ready | All ready |
| --- | --- | ---: | ---: | ---: |
| Gaia whole sky | today | 21 | 1.27 s | 4.24 s |
| | loaders.gl | 8 | 3.35 s | 4.19 s |
| | kept in order | 21 | 1.24 s | 4.20 s |
| LMSys 16x | today | 56 | 4.45 s | 4.45 s |
| | loaders.gl | 13 | 4.47 s | 4.47 s |
| | kept in order | 18 | 4.47 s | 4.47 s |
| LMSys 64x | today | 43 | 4.24 s | 4.54 s |
| | loaders.gl | 16 | 4.30 s | 4.54 s |
| | kept in order | 20 | 4.25 s | 4.53 s |

All tiles matched the file byte for byte. A simple model gave the same times to within about 0.1 s, so I used it for the other views. Across all 19 views, at 100 Mbit and at 25 Mbit with an 80 ms wait, joining changed the total by 0.1 s or less.

**Why:** the line is full the whole time. Gaia tiles are about 2.5 MB each down to zoom 5, so a 40 ms wait is small, and six downloads at once hide it. LMSys has many tiny tiles, but a few large ones take most of the time.

## Test 2: holding back edges while moving

Model only: a 1.5 s zoom from the whole map to 64x, into the Large Magellanic Cloud, Andromeda, the Galactic centre and LMSys.

- Reordering waiting tiles: the middle is ready 0 to 0.6 s sooner.
- Also holding back edges for 0.2 s: at most another 0.1 s, and at most 0.6 MB less wasted than today.

Reordering is cheap and safe. Holding back edges is not worth adding.

## Test 3: what we download but do not draw

A Gaia tile holds ten columns. The default colour view draws four: x, y, brightness and colour. The whole tile is downloaded anyway. I compressed each column on its own, on real tiles:

| Tiles | Today | Only the 4 drawn columns | Same, bytes split |
| --- | ---: | ---: | ---: |
| Whole sky, all 21 tiles | 52.2 MB | 17.3 MB (33%) | 13.7 MB (26%) |
| Large Magellanic Cloud 64x, 16 tiles | 40.8 MB | 15.4 MB (38%) | 12.2 MB (30%) |
| Andromeda 64x, 16 tiles | 27.8 MB | 10.1 MB (36%) | 8.0 MB (29%) |

What that does to loading, from the model with the byte-split sizes at 100 Mbit:

| View | All ready today | Only drawn columns |
| --- | ---: | ---: |
| Whole sky | 4.2 s | 1.2 s |
| Large Magellanic Cloud 64x | 11.0 s | 3.3 s |
| Andromeda 64x | 2.3 s | 0.7 s |

**How it could work:** store each column as its own compressed piece inside the tile, with a small table saying where each piece starts. All data stays in the one file. A view reads the pieces it needs. Changing the view to motion or distance reads only the extra pieces. Here joined reads do become useful, because pieces next to each other can be fetched together.

**Correction after Antigravity's review:** giving each column its own tile ID is better than a table inside each tile, because a new tile then needs one step instead of two. See `2026-12-25_04`.

**What it needs:** a format change, so v0.2 at the earliest, with `docs/SPEC.md`, both readers, the validator and tests changed together.

**Not tested:** a real file in this layout, browser decoding time, the other Gaia views (each needs other columns), and clicking a star, which needs its ID column and so one more small read.

## What to use, in order

1. **Read only the columns being drawn.** By far the largest gain, in 2D and 3D. Next step: a small test file, with every Gaia view checked.
2. **Limit memory in bytes, not tiles**, and lower detail slightly when it is full. Needed before 3D.
3. **Reorder waiting tiles when the view changes.** A small gain and a small change.
4. **For 3D: biggest box on screen first**, within Skymap's star limit, with the list of boxes loaded in pages.
5. **Do not copy** its joined reads as they are, or its 0.2 s wait for edges.

## Limits of these tests

The connection test used Node and a local server, not a browser and a real host. The model ignores the slow start of a new connection. Drawing and decoding time are not included. The star file is the current one, with the known repeated rows.
