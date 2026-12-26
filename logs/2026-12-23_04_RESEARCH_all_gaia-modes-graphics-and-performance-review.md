---
log_id: 2026-12-23_04
date: 2026-12-23
type: RESEARCH
status: draft
scope: [deepgraph, arrowtiles]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Gaia: Graphics and Performance Review of Every Mode

Extends `2026-12-23_03`, which looked mainly at LMSys. That study's two Gaia timings used the generic points view, not a Gaia mode.

**Method:** the ten sky modes and the HR diagram from `src/demo/gaiaPreset.ts`, with their own settings, on `public/gaia_full.arrowtiles` (1,348,176,623 stars). Sky modes were rendered at five views, the HR diagram at two. 1280x720, Intel `xe-lpg`, headless Chrome. The RTX 5090 was not tested. No source file was changed: prototypes were text patches on a served copy of `dist/standalone.js`.

Images (gitignored): `assets/2026-12-23_gaia_all_modes_today.png`, `assets/2026-12-23_gaia_modes_before_after.png`.

## 1. Square seams across dense regions (regression)

- Visible at the Large Magellanic Cloud (LMC), zoom 36, in sky, trails, dust, variable stars, extinction and chemical.
- The November comparison image of the same view (`assets/2026-11-21_05_pair_lmc_z7_zoom36.png`) has no seams. It was made on the older v0.0 archive, which was replaced on 2026-11-23/24.
- **Likely cause:** inner tiles in the current archive stop at 100,000 stars from level 7 down. In the sampled inner tiles the median was exactly 100,000. The older archive's first 50 tiles averaged about 213,000 rows (`docs/PROGRESS_2026-11.md`). The older file is gone, so the two could not be rendered side by side.
- At level 7 the densest LMC tile holds back 13 stars for every one it draws. Neighbouring tiles hold back none.
- Loading one level deeper (`detailOffset: 3`) removes most outer seams, still leaves a box, blows out the core, and costs 27.9 ms instead of 12.4 ms.

| LMC edge brightness, inside / outside | Left | Right | Inner |
| :--- | ---: | ---: | ---: |
| Today | 0.45 | 0.62 | 0.67 |
| Prototype: per-tile 8x8 light grid | 0.97 | 0.93 | 1.07 |

The light grid cost about 0.5 ms. It fixes brightness, but corrected tiles stay visibly grainier. Spreading the extra light around each star removed the grain, but was about 30% too bright and cost 19.7 ms.

A light correction cannot fix the averaged maps. Their seams come from averaging only the brightest stars in dense tiles.

**Recommendation:** store a small grid per tile in the archive with total count, light and mean values. This matches the `tile_stats` and density grid idea in `2026-11-21_07`. It could probably be computed from the existing archive without a full rebuild; not tested.

## 2. GPU time per mode

Splat pass median in ms. The resolve pass adds 0.2 to 0.3 ms.

| Mode | Full sky (1.65M) | Core (5.3M to 6.7M) | LMC (7.2M) | Core, prototype |
| :--- | ---: | ---: | ---: | ---: |
| 10 Sky in colour | 5.0 | 11.0 | 12.4 | 12.6 |
| 1 Star trails | 9.5 | 21.4 | 12.3 | 29.2 |
| 2 Stellar age | 5.8 | 22.8 | 17.9 | 9.3 |
| 3 Dust | 5.9 | 23.1 | 18.2 | 8.4 |
| 4 Variable stars | 1.5 | 6.2 | 7.1 | |
| 5 Extinction | 5.8 | 23.1 | 18.3 | 8.5 |
| 6 Interstellar | 9.9 | 39.7 | 29.0 | 8.5 (+1.6 resolve) |
| 7 Radial velocity | 8.1 | 27.4 | 6.4 | 10.4 |
| 8 Chemical | 6.2 | 24.2 | 19.5 | not timed |
| 9 3D motion | 9.1 | 30.6 | 13.5 | 16.1 |
| HR diagram | 3.6 | | | |

- **Averaged maps:** each star writes 5 to 9 pixels to smooth the map. Writing one pixel and smoothing in the resolve pass gave **zero changed pixels** in modes 2, 3, 5, 6 and 7 at full sky and core. The same change applies to mode 8, which was not compared.
- **Star trails** got slower in the prototype because every trail step is drawn on two pixels for smooth edges.

## 3. Findings by mode

| Mode | Finding |
| :--- | :--- |
| 10 Sky | Heavy pixel grain at overview. A 3x3 filter in the resolve pass cut it from 0.59 to 0.23 (full sky) with the same mean brightness. Highlights clip per channel; a soft roll-off keeps the gold colour. |
| 1 Trails | 38,610 trails in near-white saturate the full sky at 1280x720. Better at 2400x1350, but still colourless and it hides the Milky Way. Brightness needs to depend on window size and trail density. |
| 9 3D motion | **Flickers.** 1.3% (full sky) and 4.1% (core) of pixels change between still frames. The first star to reach a seed pixel draws the line, which depends on thread order. Drawing a fixed share of stars instead gave 0 changed pixels. The existing flicker checks cover modes 0, 1 and 2 only. |
| HR diagram | Plots apparent brightness, so no main sequence appears. The older archive had `abs_m`; the current one does not. Computing it in the shader from `parallax` shows the main sequence and giant branch. Outliers also squeeze the default axis to about a third of the width. |
| 2, 3, 5, 7 | Clean at full sky and core. Sparse and noisy at M31 and deep zoom. |
| 6 Interstellar | Cells are fixed in size, so deep zoom shows a few flat diamonds. |

Modes 10, 1 and 2 did not flicker.

## 4. Modes that do not show measured values

This matters because the labels name real Gaia products.

| Mode | What the shader computes |
| :--- | :--- |
| 4 Variable stars | Stars are picked by random hash, with higher odds inside a fixed box and three fixed ovals. The metallicity colour comes from sky position plus random noise. No variable-star data is used. |
| 8 Chemical | A formula with a fixed disc and two fixed lobes. With all star measurements removed, the image still correlates 0.95 (full sky) and 0.97 (core) with the original. |
| 6 Interstellar | Based on the dust estimate from mode 3, plus a latitude term, randomly blanked cells and random colour offsets. |
| 3 Dust and 5 Extinction | The same estimate from colour and temperature, drawn with different palettes and ranges. |
| 2 Stellar age | Mean temperature with the colour scale inverted, not an age. |

Modes 1, 7 and 10 use measured columns. Mode 9's colour does too, but its lines point in the wrong directions (corrected by `2026-12-23_06`, finding 6).

## 5. Suggested order

1. Averaged map smoothing in the resolve pass (faster, identical output).
2. 3D motion flicker, with modes 3 and 4 added to the flicker test.
3. HR diagram with absolute magnitude and sensible axis limits.
4. Sky grain filter and highlight roll-off, then trails. These change the look and need the owner's eye.
5. Archive grid for seams.
6. Give modes 2 to 6 and 8 real Gaia data. The owner decided all modes stay; see `2026-12-23_05`.

## 6. Limits

- One GPU and one window size for timing. Trails, sky and HR were also viewed at 2400x1350.
- Frames were still. Panning and zoom transitions were not checked.
- The light grid was built for the LMC view only.
- `ComputeRasterizer.ts` has uncommitted Gaia tuning by the owner. All "today" results include it.
