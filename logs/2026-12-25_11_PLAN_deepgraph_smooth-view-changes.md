---
log_id: 2026-12-25_11
date: 2026-12-25
type: PLAN
status: pending-approval
scope: [deepgraph]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Brief for Antigravity: Dots Must Not Jump When the View Changes Mid-Flight

**Goal:** if the user picks another view while dots are still flying, the dots carry on from where they are.

- **Where:** the deepgraph repo, branch `engine-app-split`. Line numbers are from commit `fd9384a`.
- **When:** after fix 4 of `2026-12-25_07` is committed. That fix is changing `TileGpuStore.ts` right now, and so does this one.
- **Background:** the Facets study, `2026-12-25_10`, test 3.
- **How this was tested:** I tried the fix on a separate copy, on the Intel graphics. Nothing in the repo was changed.
- **Trial code:** `logs/assets/2026-12-25_jump_trial_fix/` in the ArrowTiles repo. `trial.diff` changes two files, about 100 lines. It shows what worked. It is not finished code, so write your own version.

One commit is enough.

## The problem

`updateEncoding` (`src/core/TileGpuStore.ts:498`) always starts a move from the finished position of the last view. If that move is only half done, every dot first jumps to its end.

It happens in every view that moves dots, on LMSys and on Gaia. Labels and lines jump too, because they use the same two views and the same progress value.

Picture: `logs/assets/2026-12-25_jump_fix_before_after.png`.

## The change

The shaders know two views, the old one and the new one, and one progress value. Keep it that way. A third set of positions would need two more storage buffers in shaders that already bind many.

**1. Going back to the view the dots came from: turn the move around.**

Swap the two views and replace the progress `p` by `1 - p`. The easing curve is symmetric, so every dot keeps its exact place.

**2. Going on to a third view: finish quickly, then start.**

1. Keep the third view waiting.
2. Let the dots go to the nearer end of the current move. If less than half is done, turn around first.
3. This short part takes at most 250 ms. Then start the normal 2-second move to the third view.
4. If the user picks again during this time, the newest choice replaces the waiting one.

**3. Details that are easy to miss.** Only the axes wait. Colour and size change at once, as today.

| Where | What |
| --- | --- |
| `getActiveColumns` (`TileGpuStore.ts:465`) | Include the waiting view's columns, so that they load straight away |
| `updateFrameState` (`TileGpuStore.ts:579`) | When the short part ends, make the waiting axes current and hide tiles that lack their columns, as `updateEncoding` does now |
| `syncFilterExtraColumns` (`ViewerLayer.ts:612`) | Run it again at that moment, before the frame is drawn. A filter finds its column through the current axes, and without this it could miss for a moment |
| `buildProjectionContexts` (`ViewerLayer.ts:443`) | While a view waits, `viewState` already describes the waiting view. Take the up/down direction from the axes being drawn, or labels and lines may flip |
| Colour, size or category names change while a view waits | Keep it waiting |
| A new file is loaded (`ViewerLayer.ts:1451`) | Drop the waiting view |

## Result of the trial

**Random changes.** 871 view changes at random moments between four views of the LMSys sample file, with the clock moved in 4 ms steps:

| | Today | Trial |
| --- | ---: | ---: |
| Changes where dots jump | 425 | 0 |
| Largest distance in one 4 ms step, as a share of the map's width | 117.5% | 1.4% |
| Wrong view at the end | 0 | 0 |
| Longest time from the last change to rest | 2.00 s | 2.25 s |

**Pictures at the moment of the change**, in pixels that differ:

| | Today | Trial |
| --- | ---: | ---: |
| LMSys sample, back to the map or on to a third view | 188,335 to 235,797 | 0 to 25 |
| Gaia, back to the sky or on to a third view | 167,946 | 36 |

The few pixels left are rounding. On Gaia, only one of the 36 differs by more than 8 of 255 steps.

**At rest** nothing changes. The LMSys sample (three views) and Gaia (sky, colour-magnitude diagram, a third chart) match today's pictures exactly, before and after interrupted moves.

**With a filter on**, I changed to a third view and counted the drawn pixels at 10 moments of the move. Hidden dots never came back.

**Hovering and clicking.** At 24 places on the screen, the dot under the cursor was the same one just before and just after the change, both ways.

**Zoomed in on Gaia.** After an interrupted move, Andromeda, Triangulum and both Magellanic Clouds match today's pictures exactly.

**Existing tests on the copy.** The type check, all 35 unit tests and 14 browser tests pass.

## Done when

| Check | Pass |
| --- | --- |
| Change back to the old view at 25%, 45% and 65% of a move | Dots, labels, lines and rings stay where they are at that moment |
| Change to a third view at the same points | The same; the third view is reached within 2.3 s |
| Many quick changes in a row | The last choice wins, and no dot moves more than 5% of the map in one 4 ms step |
| Change colour while a third view waits | The third view still arrives |
| Filter on a column used as an axis, then change to a third view | No hidden dot appears in any frame |
| Hover and click while dots fly after a change | The dot under the cursor is the one selected |
| Every view at rest, Gaia included: full sky, Andromeda, Triangulum, both Magellanic Clouds | Pictures match today's exactly |

Add two tests: the random changes with a stepped clock (`num.mjs` shows how), and one picture comparison at the moment of a change.

Then run the usual checks: `npm run typecheck`, `npm run test:unit`, `npm run test:e2e`, `npm run test:e2e:heavy`, and the Python tests.

## Not tested in the trial

- The rings around hovered and selected dots.
- Colour changes while a third view waits, and category names or a new file arriving at that moment.
- The notebook and heavy memory tests.
- How the short finish feels to a person. If it looks hurried, 250 ms is the number to change.

## Not in this job

- **Views whose columns are not loaded yet.** Their dots are hidden until the data arrives. That belongs to `2026-12-25_05`.
- **Dots leaving one after another,** as in SandDance.
- **Grouped views.**

## If something does not fit

If the code does not match this brief, or a check fails for a reason not listed here, stop and say so before working around it. Do not push or publish. When it is done, report the numbers for each check, so that they can be measured again independently.
