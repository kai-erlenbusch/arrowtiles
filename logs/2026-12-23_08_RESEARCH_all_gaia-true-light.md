---
log_id: 2026-12-23_08
date: 2026-12-23
type: RESEARCH
status: draft
scope: [deepgraph, arrowtiles]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Gaia Picture Quality: Adding the Light of Stars Not Drawn

Offline prototype, two rounds. No engine, format or archive change was made.

## Cause

At overview the engine draws 1.65 million of 1.35 billion stars. The light of the rest is missing. In crowded squares capped at 100,000 rows this shows as dark patches; at full sky it flattens the real structure. Hidden light, assuming light proportional to Gaia flux:

| View | Light missing today |
|---|---:|
| Full sky | 46% |
| Galactic centre, zoom 2.17 | 34% |
| Large Magellanic Cloud, zoom 36 | 10% |

## Method

1. For every tile, sum the flux and colour of all stars in deeper tiles, on a 128x128 grid (64x64 from level 8). All 1,348,176,623 stars were accounted for. It took 329 s on 6 processes and only reads the archive.
2. Draw stars with light proportional to flux, and add the hidden light as a smooth layer.
3. Apply one brightness curve at the end. Only the brightest stars are limited, so they do not become speckle.

## Result

The square patches disappear, grain drops, and the bulge, dust lanes and both Magellanic Clouds appear. Image: `assets/2026-12-23_gaia_true_light_prototype.png`. Scripts: `assets/true_light_prototype/` (both gitignored).

## Limits

- First round only: three still views. See the second round below for zoom, movement and speed.
- The bright-star limit (magnitude 9, 10 and 16) and the brightness curve were set per view. The engine needs one rule that changes smoothly with zoom.
- Colours use the engine's existing colour ramp, not measured star spectra.
- Averaged maps have the same patches and need sums of their measured values.

## Proposed build

1. ArrowTiles writes the light grids to an optional companion file, so the 32 GB archive is not rebuilt. Raw grids are 1.9 GB as 32-bit floats; one quarter of that or less is expected with 8-bit shared-exponent colour. Update `docs/SPEC.md`.
2. Deepgraph loads the grids with the tiles and adds them in the sky view. Without the file it draws as it does now.
3. Later, store the grids in the archive when DR4 is built.

## Second round: every zoom, movement and speed

Still offline; no engine, format or archive change. 26 views at zoom 1.6 to 500: full sky, core, both Magellanic Clouds, Andromeda, Triangulum, Omega Centauri, 47 Tucanae, M54, Carina, Pleiades, Baade's Window. Images: `assets/2026-12-23_gaia_zoom_vs_november.png`, `assets/2026-12-23_gaia_zoom_all_objects.png`.

**Where zoom detail goes today.** Share of the stars in view that are loaded:

| View | Today | One level deeper |
|---|---:|---:|
| LMC, zoom 12 | 11% | 31% |
| LMC, zoom 36 | 30% | 73% |
| LMC, zoom 114 | 48% | 100% |
| Carina, zoom 36 | 21% | 76% |
| Baade's Window, zoom 36 | 10% | 40% |
| Andromeda, zoom 24 | 66% | 100% |

At zoom 150 and closer, every star in the tested views is loaded, but faint stars are drawn too dim to see. That hides Andromeda and Triangulum.

**Rule tested (one set of values for all views).** A magnitude limit that rises with zoom (6.5 + 7.6 log10 zoom, at most 20.3). Light is proportional to flux below it and flux^0.4 or less above it. Black, middle and white levels come from the light on screen. Pure flux (first round) fails when zoomed in: Andromeda disappears. Because of this rule, brightness is a display choice, not a flux measurement.

**Movement, final values.** Mean brightness (0-255) in 63% zoom steps: LMC 39-83, Andromeda 38-75, largest step 18. Panning the LMC: 52-58. Change when a finer level loads (blurred, 99th percentile):

| View | Approximate glow | Exact glow |
|---|---:|---:|
| LMC, zoom 114 | 29.4 | 2.6 |
| Baade's Window, zoom 36 | 22.8 | 0.4 |
| Carina, zoom 36 | 18.1 | 0.9 |
| SMC, zoom 80 | 6.2 | 1.7 |
| LMC, zoom 36 | 1.7 | 0.9 |

The exact glow sums hidden stars by the drawing rule itself. It needs about two stored layers per level. One layer is about 277 MB (estimate from 60 of 3,331 areas), so expect roughly 550 MB.

**GPU time for the star pass plus levels and tone, 2560x1440.** Standalone test on real stars, culled to the screen; engine overhead not included.

| View | Intel graphics | RTX 5090 Laptop |
|---|---:|---:|
| Baade 36, 6.5M stars | 30.0 ms | 2.0 ms |
| Baade 36, 24.6M stars | 92.9 ms | 8.8 ms |
| LMC 36, 5.3M | 26.7 ms | 1.6 ms |
| LMC 36, 12.5M | 53.0 ms | 3.8 ms |
| LMC 358, 0.8M | 59.1 ms | 3.2 ms |

One pixel per star is about 4x faster on Intel but adds grain and roughly 1.5 to 2.4x the flicker while panning, so it is not recommended.

**Design that follows.** Draw today's level while moving and the deeper level once still; the exact glow hides the change. Keep four pixels per star.

**Not tested.** The assembled engine; download time of deeper tiles and glow; exposure smoothing between frames; stars that sit in tiles just off screen; the averaged maps. LMC 358 on Intel needs smaller star footprints at high resolution.
