---
log_id: 2026-12-23_09
date: 2026-12-23
type: WALKTHROUGH
status: draft
scope: [arrowtiles, deepgraph]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Gaia Sky: Light of Every Star, Built Into the Engine

Builds the look tested in `2026-12-23_08`. Local commit on deepgraph `engine-app-split`; nothing pushed. `gaia_full.arrowtiles` is unchanged.

## What changed

- **ArrowTiles:** `scripts/build_light.py` writes a companion light file (format: `docs/LIGHT.md`). It holds the summed light of all stars in deeper tiles, using the same rule the renderer draws with.
- **deepgraph:** `src/core/LightField.ts` loads that file, fills in the missing light as glow, and sets brightness from the light on screen. `ComputeRasterizer` adds linear light with no per-pixel limit.
- `plot.load(source, { light })` turns it on. Without it, every view draws as before.
- One tile level more detail than before. If a frame takes over 25 ms of GPU time, that extra level is dropped while moving and restored 200 ms after stopping.
- A tile's stars fade in exactly as its parent's glow fades out, so total light stays constant.

## Checks

| Check | Result |
|---|---|
| Stars covered by the light file | 1,348,176,623, equal to the archive |
| Light file | 9,329 tiles, 345 MB, built in 274 s |
| Stored light against a direct sum, one tile | within 1% |
| Engine against the 28 approved pictures, 1x screen | correlation 0.990 to 1.000; mean brightness within 1.3 of 255 |
| Same, 5 views at 1.5x, 2x and 3x screens | correlation 0.994 to 1.000; mean brightness within 2.9 |
| Still frames | identical; no drawing while idle |
| Zoom from full sky to Andromeda (500x) and the LMC (358x) without waiting | largest brightness step between frames 9.8 of 255 |
| After switching views or filters and back | identical picture |

A first version left stars at the same number of physical pixels on sharp screens: a grainier sky, and the Andromeda view 20% darker. Points are now softened once per pixel to match screen density.

## Startup

The memory suite failed now and then because the first frames were still waiting for shaders to compile. The engine compiled three large point shaders before drawing, though only one is needed. It now compiles that one and prepares the two filter shaders in the background.

| First picture, small sample, Intel | Time |
|---|---:|
| Before this work | 3.2 to 3.3 s |
| Now, without a light file | 1.3 to 1.4 s |
| Now, with a light file | 1.6 to 1.7 s |

The suite also waits up to 2 s for tile memory to be released after loading, and for the glow to finish fading, before it measures.

## GPU time per frame while moving

| View | Stars drawn | Intel, 1280x720 | Intel, 2560x1440 | RTX 5090 Laptop, 3840x2160 |
|---|---:|---:|---:|---:|
| Full sky | 1.7 M (RTX 6.7 M) | 8 ms | 20 ms | 10 ms |
| LMC, zoom 36 | 7.2 M (RTX 14.4 M) | 23 ms | 36 ms | 15 ms |
| Andromeda, zoom 48 | 2.1 M | 7 to 18 ms | 14 ms | 4 ms |
| LMC, zoom 358 | 2.5 M | 13 ms | 45 ms | 10 ms |

On Intel the extra level had been dropped for the first two rows. The final still frame draws two to four times as many stars there.

## Known limits

- With a filter, glow is hidden or shown only as dimmed context, since it counts every star. Square patches can still show among the filtered stars.
- Star trails and the averaged maps do not use the light file and still show patches.
- Point opacity and zoom balance have no effect on this view; point size and exposure do.
- Brightness is a display choice, not a flux measurement. Positions and data are unchanged.
- Changing the drawing rule or colours means rebuilding the light file (about 5 minutes).
