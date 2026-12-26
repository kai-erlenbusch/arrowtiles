---
log_id: 2026-12-23_03
date: 2026-12-23
type: RESEARCH
status: draft
scope: [deepgraph, arrowtiles]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# `deepgraph` Core Graphics and Performance Study

**Goal set by the owner:** pause new features, improve core performance and graphics, move toward a cleaner look like cosmos.gl without losing `deepgraph`'s own character, and see what Embedding Atlas offers.

No source file was changed. Prototypes were text patches applied to a served copy of `dist/standalone.js`, which matches the current source including the uncommitted edits.

---

## 1. What Makes the Current Look Rough

All line numbers are in `src/core/` of the `deepgraph` checkout.

| # | Cause | Where |
| ---: | :--- | :--- |
| 1 | Points fade from centre to edge, with only 4 opacity steps, so they look soft and blocky | `ComputeRasterizer.ts:1497-1498` |
| 2 | Points under about 1.35 px snap to one whole pixel, which gives speckle | `ComputeRasterizer.ts:1478-1481` |
| 3 | Edges are drawn on top of points | draw order in `src/lib/RenderLoop.ts` |
| 4 | Default edges are bright cyan at 0.68 opacity, curved, and do not fade with length | `EdgeOverlay.ts:189-198` |
| 5 | Hover and selection rings have a fixed radius (6.5 and 8.5 px) whatever the point size | `HighlightOverlay.ts` `encodePass` |
| 6 | The library draws no text labels | no text drawing found outside the demo panel |

These apply to the general points mode. Gaia's optical mode has its own point code with the same soft falloff.

---

## 2. Performance Measurements

GPU timestamps, Intel `xe-lpg` integrated GPU, 1400 x 900 at 1x scale, median of about 30 or more frames. The RTX 5090 was not tested.

| View | Points | Point pass | Final pass | Edge pass |
| :--- | ---: | ---: | ---: | ---: |
| LMSys, full view | 458,389 | 1.7 ms | 0.25 ms | |
| LMSys, zoom 6 | 1,578,957 | 4.8 ms | 0.25 ms | 1.2 ms (13,500 edges) |
| Gaia, generic points, full view | 1,650,899 | 12.4 ms | 0.27 ms | |
| Gaia, generic points, zoom 6 | 5,985,605 | 19.0 ms | 0.27 ms | |

- **The viewer never rests.** With nothing changing it redrew 479 times in 2 seconds, once per display refresh. `RenderLoop.ts` runs the full frame on every tick with no check for changes.
- Nearly all GPU time is the point pass. CPU time per frame is about 0.2 ms.
- Gaia in the generic points view at zoom 6 is about 52 frames per second on this GPU. These two rows are not a Gaia mode; see `2026-12-23_04` for every mode.

---

## 3. What to Borrow

**cosmos.gl** (source defaults, read by a research agent):
- Points are solid discs with a one-pixel soft edge.
- Links are thin grey (`#666666`), straight by default. Opacity falls from full at 50 px on screen to 0.25 at 150 px.
- Unselected links drop to 0.1 opacity. Rings scale with the point (1.3x).

**Embedding Atlas** (source and paper, read by a research agent):
- Points use exact pixel coverage, so tiny points fade instead of flickering.
- Overlap is combined without depending on draw order.
- Opacity is set automatically from density and zoom, and a density map fades into points on zoom.
- Labels have fixed zoom ranges, so they do not jump, and a 4 px outline.
- Published speed: over 60 fps to 4M points on an M1 Pro.

---

## 4. Prototype Results

Comparison image: `logs/assets/2026-12-23_deepgraph_before_after.png` (local only).

| Change | Result |
| :--- | :--- |
| Solid discs with a one-pixel edge | Clear improvement |
| Edges under points, thin grey, long ones faded | Largest improvement |
| Opacity from overlap, rising with zoom | Good. Keeps dense and sparse areas distinct |
| Splitting tiny points across 4 pixels | Smoother, but the point pass rose from 4.8 to 11.1 ms |
| Density fill made from the points on screen | **Rejected.** It blobs in sparse areas and exposes square tile seams |

The rejected fill matters for `arrowtiles`: a smooth density layer needs true counts per area stored in the archive (the `tile_stats` grids planned for `v0.2`), because each tile's sample is capped separately.

---

## 5. Proposed Order

1. Draw only when something changes.
2. New point shape and opacity in the general mode, with a cheaper way to handle tiny points.
3. Edges under points, quieter defaults, length fade. Hovered and pinned edges stay on top.
4. Rings that scale with point size, and dimming of everything else on focus.
5. True density counts in `arrowtiles`, then a density layer that fades into points.
6. Labels with stable zoom ranges.

**To keep as `deepgraph`'s own:** brightness that follows density, the optical sky mode, smooth layout transitions, and streaming at Gaia scale.

---

## 6. Not Covered

- Hover picking time, the RTX 5090, high-density screens, and motion shimmer were not measured.
- Not read closely: `SelectionOverlay`, `mosaic.ts`, `workerCodec.ts` and most of `pydeepgraph`. `PickingLayer` was only skimmed. It must change along with point size.
- The prototype covers coloured categories only, not numeric colour or the Gaia mode.
