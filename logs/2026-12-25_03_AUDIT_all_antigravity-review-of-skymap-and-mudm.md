---
log_id: 2026-12-25_03
date: 2026-12-25
type: AUDIT
status: draft
scope: [deepgraph, arrowtiles]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Checking Antigravity's Review of the Skymap Study and mudm-tools

Antigravity named seven things the Skymap study (`2026-12-25_01`) missed, one thing not to copy, and four ideas from mudm-tools. I checked each against the code and tested the ones that would change our plans. Skymap was read at commit `c1565bd`. Nothing in deepgraph was changed.

## Skymap points

| # | Point | Verdict |
|---|---|---|
| 6 | Clicking picks the brightest star | **Right, and more urgent than it says.** It is a problem in today's 2D app. |
| 1 | Keep star colour when it gets very bright | **Right idea, wrong recipe.** Helps mainly in dense cluster cores. |
| 3 | Average colour by light | **Right that a plain average is wrong.** The formula needs one change. |
| 2 | Folded boxes fix the 1.6 million boxes | **Wrong as described, useful if done in the file.** |
| 4 | Soft star edges and flash guards | **Right.** deepgraph's stars already fade to zero at the edge. |
| 5 | Whole-number camera positions | **Right method, overstated precision.** Only needed for 3D. |
| 7 | Sky to 3D morph | **Real idea, for later.** |
| - | Do not copy one triangle per star | **Agree.** The "4x" cost was not measured. |

### 6. Clicking

deepgraph returns the star nearest to the cursor, within 4.5 pixels. Skymap returns the brightest star under the cursor.

Test 1: calculated from our Gaia file, for the 300 brightest stars on screen, clicking 1.5 pixels off.

| View | Stars per pixel | Nearest (today) | Brightest first |
|---|---|---|---|
| Large Magellanic Cloud 64x | 2.18 | 0% | 96% |
| Galactic centre 64x | 1.53 | 0% | 98% |
| Omega Centauri 128x | 0.32 | 10% | 95% |
| Andromeda 64x | 0.15 | 38% | 100% |

Test 2: real clicks in the running app on nine bright stars.

| View | Exactly on the star | 1.5 pixels off | 3 pixels off |
|---|---|---|---|
| Large Magellanic Cloud 64x | 4 of 9 | 0 of 9 | 0 of 9 |
| Andromeda 64x | 9 of 9 | 5 of 9 | 1 of 9 |

The cost: with brightest first, a faint star beside others can hardly be clicked (0-2% in all four views, against 13-83% today) until the user zooms in. The engine should rank by whichever column sets point size, so it stays free of Gaia rules.

### 1. Colour

- Skymap does limit brightness before applying colour. **[code]**
- It is not followed by asinh by default. Asinh is one of five curves; the default is Reinhard. Its asinh works on red, green and blue separately, so it can still shift colour. **[code]**
- deepgraph adds red, green and blue separately and cuts each off at full brightness, so colour can wash out. **[code]**

I read the raw light sums from the running app:

| View | Lit pixels cut off | Light lost |
|---|---|---|
| Whole sky, Galactic centre 8x, Large Magellanic Cloud 16x, Andromeda 32x, Triangulum 64x | 0.0% | 0.0% |
| Small Magellanic Cloud 64x | 0.2% | 0.3% |
| Large Magellanic Cloud 64x | 1.7% | 0.9% |
| Near the Galactic centre (l=1, b=-4) 32x | 3.2% | 0.7% |
| Omega Centauri 128x | 5.1% | 11.0% |

In the middle of Omega Centauri, colour strength in the cut-off pixels was 0.08 today, 0.10 with Skymap's exact curve, and 0.31 with a softer limit made for our scale. Skymap's constant (8) does not suit our numbers. My quick curve also dulls some sparkle in the Large Magellanic Cloud, so it needs tuning by eye. Picture: `logs/assets/2026-12-25_colour_today_vs_kept.png`.

### 3. Average colour

Every star in one map square, from our Gaia file. Higher `bp_rp` is redder.

| Place | Plain average | Averaged by light | Colour of the summed light |
|---|---|---|---|
| Galactic centre | 2.84 | 1.99 | 1.60 |
| Cygnus | 2.48 | 1.31 | 1.04 |
| Pleiades | 1.56 | 0.36 | 0.32 |
| Large Magellanic Cloud | 0.84 | 1.12 | 1.03 |
| Small Magellanic Cloud | 0.55 | 0.88 | 0.80 |

- A plain average is not always too red. In the Magellanic Clouds it is too blue.
- `sum(light x bp_rp) / sum(light)` is not the true colour either, because `bp_rp` is a logarithm. Sum the blue light and the red light, then calculate the colour.
- A few stars can dominate: in the Pleiades square, 100 stars give 80% of the light.
- For temperature and other measurements, a light-weighted value is for display only. It is not the average measurement.

### 2. Folded boxes

Skymap's fold is a drawing rule. The rows stay in the table. **[code]** The drawing limit is 64 stars.

| On our 6.1 million stars, limit 64 | Result |
|---|---|
| Boxes in the file | 1,600,019 |
| Glows no longer drawn | 442,663 of 481,910 (92%) |
| Boxes left if small groups were really merged in the file | 311,758 (19%) |

So the merge would solve the count, but it has to happen when the file is built. I have not tested what merging does to picture quality. The Skymap note on leaf sizes ends in "hold": stay at 64, try 128 only if processor cost remains a problem.

### 4, 5 and 7

- Near the camera, Skymap's size cap loses light on purpose. It does not keep 100%. **[code]**
- The camera step is about 0.00035 parsec (73 times the Earth-Sun distance), not less than a millimetre. "17 orders of magnitude" in ADR 0010 describes the edge of the visible universe down to the Earth's radius.
- Skymap postponed the morph because of cost per star and open design questions, not because its renderer cannot do it. deepgraph's 2-second morph works between two 2D layouts, so the 3D version needs 3D positions first.

## mudm-tools points

| Point | Verdict |
|---|---|
| Not a rival, but a neighbour | Agree. |
| Long table for thousands of sparse columns | Right, and useful later. For us it must go inside the one file. The gene menu is in their 2D viewer and `featureState` is in their separate 3D viewer, so they are not one pipeline. |
| Largest categories per box | Right. Keeping only the largest is optional and off by default. |
| Slice plane | Right. Small, and only for 3D. |
| Market signal | Not shown by the repo. Their script reads Parquet, so "forced to convert to GeoJSON" is unsupported. |

It missed the most useful idea for us: storing each column's bytes split into groups. On 60 of our Gaia tiles that saved 12.4%.

## Suggested order

1. Clicking, in deepgraph.
2. Colour limit in deepgraph, tuned by eye on Omega Centauri and both Magellanic Clouds.
3. Blue and red light sums, whenever box totals are designed for the file.
4. Merged boxes, whole-number camera and the morph, when 3D starts.

Not tested: the colour change as a real shader, its speed, brightest-first clicking inside the engine, and other Gaia views.
