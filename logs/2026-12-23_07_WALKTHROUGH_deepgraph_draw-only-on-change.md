---
log_id: 2026-12-23_07
date: 2026-12-23
type: WALKTHROUGH
status: draft
scope: [deepgraph]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Deepgraph: Draw Only When Something Changes

Fixes findings 1 and 2 of `2026-12-23_06`. Local commit on `engine-app-split`, not pushed.

## What changed

- `src/lib/RenderLoop.ts` draws only when the camera, canvas size, tiles, options or overlays change, or while an animation runs.
- At most two frames wait on the GPU at once.
- The backup timer runs only when the browser has stopped sending animation frames for 250 ms, as in a hidden window.
- Telemetry still arrives every 250 ms while idle. `fps` now means the rate while drawing, and repeats the last value when idle.
- `src/lib/ViewerLayer.ts` marks a redraw when a tile is unloaded or late category names arrive.

## Results

Intel integrated GPU, full 1.35-billion-star archive, built bundles before and after. RTX 5090 not tested.

| Measure | Before | After |
|---|---:|---:|
| Draws in 2 s while idle, galactic centre | 162 | 0 |
| Click, galactic centre (median) | 141 ms | 8 ms |
| Click, Large Magellanic Cloud (median) | 141 ms | 33 ms |
| 3D motion while panning, 2560×1440 | 14.7 frames/s | 27.4 frames/s |
| Averaged colour map while panning, 2560×1440 | 26.2 frames/s | 37.5 frames/s |

The Large Magellanic Cloud figure includes fetching the clicked star's details; finding the star takes 6 ms. Panning in the 1280×720 sky view is unchanged at about 80 frames a second. "Before" counts screen updates and "after" counts draws, because the old code drew more often than the screen updated.

## Checks

- Unit tests 28/28 (4 new), browser suite 8/8 (1 new), memory suite 2/2.
- All 11 Gaia reference views match. 3D motion is allowed 12% variation because of its known flicker.
- Type checks, library, notebook widget and Gaia app builds pass.

## Limits

- 3D motion still flickers during movement, but holds still when idle. The direction error is unchanged.
- An app shader that animates with `u.globalTime` will not keep redrawing by itself.
- Click time during movement was not measured.
