---
log_id: 2026-12-23_06
date: 2026-12-23
type: AUDIT
status: draft
scope: [deepgraph]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Deepgraph Shader Engine Review

Read-only review of every shader in `deepgraph` (branch `engine-app-split`, `991fca9`) and the code that runs them. No engine code was changed.

## Summary

The core design is sound: a compute shader adds stars into a pixel buffer, then one full-screen pass turns it into a picture. The second pass costs 0.2 ms, and finding the star under the cursor costs 0.1 to 0.3 ms of GPU time.

The largest problems are around the shader rather than in its core loop:

1. The engine draws frames nobody sees. On a slow GPU this halves the frame rate, and it makes clicks about 17 times slower.
2. The 3D motion view draws its lines in the wrong directions.
3. The sky view applies its tone curve to each star before adding, which causes much of the grain and clipping.
4. Averaged maps do locking work that changes nothing in the picture.

## How it was measured

- GPU: Intel integrated (xe-lpg), headless Chrome, GPU timestamps. **The RTX 5090 was not tested.**
- Data: the full 1.35-billion-star Gaia archive. 1280×720 unless stated.
- Experiments used patched copies of the built bundle from before the engine/app split, because it still contains the Gaia formulas.
- "Calculated" means the shader's maths was repeated in Python on the 1,650,899 real stars of the overview tiles, not read off the GPU.
- Line numbers are in `src/core/ComputeRasterizer.ts` unless another file is named.

## Findings: speed

### 1. Extra frames when the GPU is slow (measured)

`src/lib/RenderLoop.ts:318-353` has a backup timer that draws whenever the last frame is more than 24 ms old. It is meant for hidden windows, but it also fires during normal panning when frames are slow, which adds work at the worst time.

Panning at 2560×1440, galactic centre:

| View | Screen updates/s | Draws/s | Screen updates/s with the timer relaxed to 250 ms |
|---|---:|---:|---:|
| 3D motion | 14.2 | 28.2 | 27.0 |
| Averaged map (mode 2) | 23.7 | 38.9 | 37.2 |

At 1280×720, where frames are fast, the effect is small (78.8 updates against 79.8 draws for sky colour at the galactic centre).

### 2. Constant redrawing makes clicks slow (measured)

The engine redraws on every animation frame even when nothing changes (log `_03`). A click has to wait behind those frames.

| View | Click time now | Click time with redrawing stopped |
|---|---:|---:|
| Galactic centre | 128 ms | 7 ms |
| Large Magellanic Cloud | 141 ms | 8 ms |

### 3. Averaged maps do unnecessary locking (measured)

Each star does three atomic operations per pixel, one of which adds zero just to read a value (777-792). A row-order scramble (842) also costs time. Removing both changed **0 pixels** in the sky view and mode 2, at full sky and at the galactic centre.

| View | Now | Both removed |
|---|---:|---:|
| Mode 2, full sky | 5.7 ms | 3.7 ms |
| Mode 2, galactic centre | 22.7 ms | 14.8 ms |
| Sky colour, galactic centre | 11.3 ms | 10.1 ms |

Log `_04` found a separate saving from drawing one pixel per star (23.1 → 8.4 ms in mode 2). The two have not been measured together. The weight cap being removed guards against number overflow, so the real change needs a safe limit in its place.

### 4. One shader per view does not help (measured)

This was suggested earlier as a speed fix. **It is not one on this GPU.** Compiling a version for a single mode gave 12.3 ms against 12.3 for sky and 22.7 against 23.2 for mode 2. For 3D motion it was slower: 38.0 against 31.5 ms, repeated once with the same result. Splitting the shader is still worthwhile for readability.

### 5. Off-screen stars are processed at deep zoom (measured)

| Zoom | Stars processed | On screen |
|---:|---:|---:|
| 2.17 | 5,307,483 | 88% |
| 36 | 7,224,142 | 71% |
| 288 | 3,047,881 | 38% |
| 2000 | 1,004,929 | 3% |

Rows inside a tile are sorted by brightness, not position, so the shader cannot skip groups of off-screen rows. Fixing this needs a change to how ArrowTiles orders rows.

## Findings: accuracy

### 6. 3D motion lines point the wrong way (calculated)

Lines 1136-1149 use `pmdec` as galactic longitude motion and `-pmra` as latitude motion. Gaia's motions are in equatorial coordinates and need rotating first. The star trails view already does this correctly with `icrs_pm_to_gal_vel` (522).

- Median line error: 34° (random lines would give 45°). 57% of lines are off by more than 30°.
- The longitude step is also not divided by cos(latitude), which stretches the error away from the galactic plane.
- Each line follows one star, chosen by thread order (1130). That causes the flicker, and a single star is a poor guide to local flow: even with correct directions, the median difference from the average of its 5° area is 35°.

Fix all three together: rotate the motions, average them per area, then draw lines from the averages.

This corrects log `_04`, which listed 3D motion among the views using measured values. Its colour does; its lines do not.

### 7. Distant stars are counted four times (calculated)

In 3D motion, stars with parallax under 0.8, or with no parallax, get 4× weight in the velocity average (1101-1108). The Gaia app's radial velocity view has a similar rule (`apps/gaia/gaiaShaders.ts:136`). With the 4× rule, the average shifts by a median of 3.8 km/s per 5° area, against a typical value of 13.1 km/s.

### 8. Sky brightness does not follow real brightness (calculated)

Full sky at 1280×720:

- Stars from magnitude 5 to 9 all add the same light. Their true brightness differs by about 40 times.
- Magnitude 13 and fainter add nothing visible.
- 42% of pixel writes are randomly skipped, and 25% of stars draw nothing at all.

Some compression is needed to show the sky on a screen. The issue is that it happens per star, through caps and random skipping, rather than once at the end.

### 9. Colour scales are approximations (calculated)

Each scale is five colours joined by eased steps (376-462), not the published scale. A reader matching colour to value would be off as follows:

| Scale | Average error | Worst error |
|---|---:|---:|
| viridis | 1.8% | 3.7% |
| plasma | 1.9% | 5.2% |
| magma | 1.6% | 3.7% |
| inferno | 2.1% | 6.0% |
| red-blue | 3.4% | 8.7% |
| coolwarm | 1.9% | 5.5% |
| jet | 4.5% | 13.3% |

Category colours are rounded to 12 levels per channel (746-748), so points can differ from their legend colour by up to 10 of 255 levels.

### 10. Bright stars drift at deep zoom (calculated)

Positions are stored as 16-bit steps within a tile, and the brightest stars sit in the single whole-sky tile. One step there is 0.4 pixels at zoom 36, 3.2 pixels at zoom 288 and 22 pixels at zoom 2000. It equals about 20 arcseconds of longitude at the equator. The shader adds random jitter to hide it (898-901). A true fix needs more precise positions in the ArrowTiles format.

## Findings: look

### 11. The tone curve is applied before adding (prototyped)

Line 687 converts each star to screen colour, and the results are then added. Light should be added first and converted once.

| | Grain now | Prototype | Clipped now | Prototype |
|---|---:|---:|---:|---:|
| Full sky | 0.32 | 0.20 | 3.2% | 0.0% |
| Galactic centre | 0.23 | 0.13 | 6.8% | 0.0% |

- The prototype also draws every faint star instead of skipping some at random, so the gain comes from both changes.
- It is flatter and greyer than today's picture, and part of the lower grain comes from that lower contrast. Contrast and colour would need retuning.
- GPU time rises: 5.1 → 7.5 ms at full sky, 11.3 → 14.7 ms at the galactic centre.

Comparison image: `logs/assets/2026-12-23_gaia_sky_linear_light.png` (not in git).

## Findings: reliability and upkeep

12. **A broken app shader fails badly (tested).** One typo in a `shaderExtension` gave a blank canvas and 834 error events in 2.5 seconds, labelled "WebGPU VRAM Crash", while `create()` reported success. Shaders should be checked at start-up, with one clear error.
13. **Start-up can block (from code).** All pipelines are created synchronously (1781-1873).
14. **Picking repeats the main shader (from code).** 316 of 970 substantial lines in `PickingLayer.ts` are copies. The size formula has already drifted apart (`PickingLayer.ts:822-833`), so the clickable area may not match the drawn star.
15. **Dataset rules remain in the engine (from code).** Examples are "a size value over 30 means LMSys tokens" (891, 1218), Gaia's parallax and motion limits, and the sky projection. These conflict with the agnostic-engine goal.
16. **No GPU timing (from code).** The panel's "Render" figure is CPU time only.
17. **Smaller items (from code).** There is no limit on device pixel ratio, wheel zoom is a fixed 10% per event, and points vanish as soon as their centre leaves the screen (1037).

## Checked and cleared

- Sky projection edge test (354) is looser than it should be, but every overview star falls inside the map, so it has no effect.
- Reversed `smoothstep` limits are allowed by the current WGSL specification.
- The blank strip at the bottom of very large canvases needs a canvas beyond the GPU's own maximum buffer size, because the engine requests that maximum.
- Filter, lasso and edge shaders: read, with no faults found. They were not timed.

## Suggested order

1. **Drawing only when needed** (1, 2). Small change, largest gain, same picture.
2. **Cheaper averaged maps** (3, plus one pixel per star from log `_04`). Checked against the reference images.
3. **3D motion** (6, 7), fixing direction and flicker together.
4. **Sky light and look** (8, 11). Changes the picture, so it needs the owner's eye.
5. **Exact colour scales and category colours** (9).
6. **Clear shader errors, shared projection code, dataset rules moved out** (12, 14, 15).
7. **Format changes** (5, 10), planned with the DR4 build because the archive must be rebuilt anyway.

## Not covered

RTX 5090, Mac and AMD GPUs; LMSys timings in this round; edge, filter and selection shader timings; combined effect of the proposed fixes.
