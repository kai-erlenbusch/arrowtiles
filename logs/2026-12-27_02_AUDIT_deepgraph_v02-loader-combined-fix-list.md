---
log_id: 2026-12-27_02
date: 2026-12-27
type: AUDIT
status: draft
scope: [deepgraph]
source_artifact: arrowtiles_v02_step1_audit.md
---

# Check of Antigravity's audit of step 1, and one fix list

Antigravity's second reviewer audited the same commits as I did (`dfce659` to `a0e69e5`). I tested its claims on my own copy. Nothing in the deepgraph repository was changed.

**Verdict:** a good audit. It found a serious fault that I missed. Most of its findings are right, one of its fixes would cause a new fault, and two gradings should change. This list replaces the fix list in `2026-12-27_01`.

## Its findings, tested

| Finding | Result |
| --- | --- |
| Blocker 1: old columns stay on the request list | **Right, and I missed it.** LMSys, one colour change, then zoom in: about 6,300 worker jobs a second with nothing moving. The whole computer goes from about 14% to 34% busy. 0.1 files, and zooming without a colour change: 0 jobs. Its fix works: with one added line, 0 jobs. The Gaia app keeps all its columns, so it should not be affected (not tested) |
| Major 1: row ids loaded at the start, categories missing | **Right.** It is my point 2, but it goes further: the notebook widget switches the row index on by default, so there the answers are wrong from the start, without zooming. It also makes the first picture larger: LMSys 2.2 to 3.6 MB, 30 million stars 2.7 to 3.7 MB |
| Major 2: a failing column | **Right, the same as my point 1. The fix needs a change**, see below. One detail: after a server error, the colour does change once the server works again |
| Major 3: promises that never finish | **Low priority.** The queue is cleared when a plot is closed, or when no tiles are loaded. I closed a plot in the middle of four calls and all four finished |
| Major 4: a missing piece | **Right, but rare.** Without a colour piece the tile gets empty values; without a position piece it counts as empty and 25,000 dots are missing. No message either way. Our builder always writes every piece |
| Major 5: filter check during an axis change | **Right.** While the new axes load, 0.2 says a filter with two extra columns can run on the GPU. 0.1 correctly says no |
| Minor 1: rows counted twice | **Right, and more serious than "minor".** Two selection calls at once: 51,152 instead of 25,576, and later calls stay wrong. It also happens with 0.1 files (41,974) |
| Minor 2 to 4 | Not tested |
| Library size: 8.6 KiB can be saved | **Right, but not with the setting it names.** `build.minify: true` changed nothing in my build. `rollupOptions.output.minify: true` gives 91,803 instead of 100,238 bytes. This is better than my advice to raise the limit |

## Why the fix for a failing column needs a change

The audit wants to use `deadTiles`, as for whole tiles. But a tile on that list is skipped completely. I put one tile of 21 on it and picked a good colour, then the first colour again: 25,000 dots were missing both times. In 0.1 that is unavoidable, because the whole tile is broken. In 0.2 only one column is.

So count the tries per **tile and column**, not per tile.

## Fix list before step 2

1. **Request list.** Update it whenever a colour, an axis or a filter change is finished (the four places in the audit).
   **Done when:** 0 worker jobs a second at rest after each of these, followed by a zoom: a colour change, an axis change, a filter switched on and off. With a test.
2. **A column that fails to load.** At most four tries per tile and column, with growing pauses. A warning names the tile and the column. The other tiles change colour. An `error` event if no tile could load.
   **Done when:** tests cover 500, 404 and one damaged piece; the tile with the bad column still appears in all other colours; and the bad column is tried again when the user picks it later.
3. **Categories after a row filter.** As the audit suggests: index a tile again if its index has no categories, and load row ids only when they are needed.
   **Done when:** the same 300 rows give the same categories in 0.1 and 0.2, with the row index on from the start and when it is switched on later. The first picture downloads no row ids.
4. **Rows counted twice.** Two calls at once must not index the same tile twice.
   **Done when:** the count is right for calls at once and for calls after that, in 0.1 and 0.2.
5. **Filter check during an axis change.** As the audit suggests.
6. **Missing piece.** Treat it as a failed tile, with a warning.
7. **Library size.** Use the setting that works, check that the built library passes its tests, and give the shortened names in the core readable names again.
8. **Hover fields** (only in my review). On 0.2 a hover event has 2 fields, on 0.1 it has 34. Describe it in `docs/API.md` and let the app name the fields it wants.

Can wait: major 3, minor 2 to 4, and the browser cache (my point 5).
