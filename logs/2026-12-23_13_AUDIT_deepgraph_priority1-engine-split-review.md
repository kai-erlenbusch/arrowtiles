---
log_id: 2026-12-23_13
date: 2026-12-23
type: AUDIT
status: executed
scope: [deepgraph]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Review of Antigravity's Priority 1 Engine Split

Written by Claude Code. Read-only: no file in the deepgraph repository was changed.

Reviewed: `deepgraph` branch `engine-app-split`, `2664c90` to `2d818a2` (five commits). Compared with `4479fa8`, the last commit before the light file, on the Intel graphics chip.

**Verdict:** the split is sound and the pictures did not change. Fix finding 1 before Priority 2. The claim "100% data-agnostic" is not yet true (finding 2).

## What holds up

| Claim or question | Result |
| :-- | :-- |
| Type check, unit tests, Python tests, browser tests | Pass: 29/29 unit, 15/15 Python, 11/11 browser |
| `verify:types`, `marimo check`, `verify_phase5b.mjs` | Pass |
| Size of `dist/index.js` | 316.50 kB, 76.07 kB compressed, as stated |
| Sample pictures against `f49c87e` | As stated: diagram 0 pixels changed, sky 13 pixels by 1/255, temperature at most 1/255 |
| Full Gaia (1.35 billion rows), old against new, at 8 places | No pixel differs by more than 1/255. Places: full sky, bulge, Andromeda, Triangulum, both Magellanic Clouds, 47 Tucanae, Omega Centauri |
| Full LMSys (2.84 million rows), 4 views | No pixel differs by more than 2/255 |
| Speed after `slotMagBins` was removed | No consistent slowdown. GPU ms, old to new: full sky 11.7 to 11.4, bulge 27.5 to 26.1, Large Cloud 22.4 to 23.4, Small Cloud 12.8 to 15.9. One run each |

The dark square patches are still there, for example across the Small Magellanic Cloud at zoom 20. They are the same in both versions. The plan said so openly.

## Findings

### 1. New bug: a filter silently turns off after an axis flip or view change

`src/core/FilterGpuResources.ts:521-522`

It happens when the filtered column is not also shown as colour, size or axis. During the 2-second animation the plan finds no free slot for that column, and nothing recalculates it when the animation ends. `getFilter()` still returns the filter, so the app shows it as on.

| Lit pixels | No filter | Filtered | After the change | Old version after the change |
| :-- | --: | --: | --: | --: |
| LMSys sample, `model = gpt-4`, flip the y axis | 46,188 | 23,834 | **46,188** | 23,835 |
| Gaia sample, `radial_velocity`, map to diagram and back | 60,825 | 3,089 | **60,825** | 3,089 |

**Fix, tested in a throwaway copy:** remove `&& !ctx.isTransitioning` from both lines, which is what the plan specified. The previous axes have their own buffers (bindings 8 and 9), so the slots are free. Both cases then keep the filter, during the animation too. The unit test in `filterAndMosaic.test.ts` that expects no free slot must change. Add a browser test: filter, flip, count pixels.

### 2. Gaia tuning is still inside the engine

A search for names cannot find these, because they are numbers:

- `ComputeRasterizer.ts:1046, 1058, 1062, 1067`: star magnitudes written as fractions of 21 (`8.6 / 21`, `11.8 / 21`, `1.8 / 21`).
- `ComputeRasterizer.ts:1895-1903`: automatic brightness tuned for Andromeda, Triangulum and the Large Magellanic Cloud. It applies to every dataset in optical mode.
- `TileGpuStore.ts:328-337`: the fixed zoom steps for `zoomReveal`.

Effect: on LMSys, a `zoomReveal` that hides nothing still makes the picture about 16% brighter. Make these settings that the Gaia app supplies. The Gaia pictures must stay the same.

### 3. "Awaiting Gaia DR4 Columns" is wrong

`apps/gaia/gaiaPreset.ts:104-115`

- Every listed measurement is already published in DR3 (log `2026-12-23_10`). It is missing from our archive, not from Gaia. Suggested title: "Not in this archive yet".
- Column names to correct: `grvs_mag` (not `phot_grvs_mean_mag`), `dibew_gspspec` (not `dib_lambda / ew_dib`), `mh_gspspec` (not `fem_gspspec`).
- The motion entry needs `parallax`, `pmra`, `pmdec` and `radial_velocity`, which are in the archive today. ESA's exact recipe also needs `parallax_error`, which is not.

### 4. Two motion views were removed with no plan to restore them

Star trails and 3D motion used measured columns. Taking them out of the engine was right, and the old 3D directions were wrong. The owner's rule is that no Gaia view is dropped, so they need a place in the plan as app features.

### 5. Re-applying a view's own settings leaves optical mode

`src/lib/ViewState.ts:340-345`

`setEncoding(getEncoding())` changes the Gaia sky from `optical` to `cartesian`. The old version did this too, but the plan promised to remove all such switches. No test covers it.

### 6. The LMSys reference pictures use made-up data

`lmsys_sample.arrowtiles` is built from `mock_lmsys.parquet`: evenly scattered points with no clusters. The three pictures cannot show damage to real clusters. Add one from `lmsys_d7_proportional_25k.arrowtiles`, skipped when the file is absent.

### 7. Smaller points

- The version is still `0.1.3` in `package.json` and `docs/API.md`; the plan calls this `0.2.0`.
- `ComputeRasterizer.ts:607` still describes star trails.
- "Mean Field (HEALPix-style)" is an average per screen pixel, not HEALPix. ESA's velocity map uses a median.
- `c06089e` changes 48 files in one commit, which makes a single removal hard to undo.

## Not checked

The NVIDIA graphics card, browsers other than Chrome, and moving a window between two real screens (the test only simulates it).

## Addendum, 2026-12-24: averaged maps at full sky use only the brightest stars

At full sky the engine loads 1,650,899 of 1,348,176,623 rows, and tiles are filled brightest first. `mean_field` averages only what is loaded. Compared with the average over every row in the source files, in 5-degree cells:

| Column | Rows with a value | Loaded at full sky | Match with the all-star map (correlation) | Typical error |
| :-- | --: | --: | --: | :-- |
| `radial_velocity` | 33,610,850 | 1,559,655 (4.6%) | 0.94 | 3.8 km/s |
| `teff_gspphot` | 471,104,106 | 1,089,946 (0.23%) | 0.47 | about 990 K too hot (median cell 5,768 K against 4,818 K) |

So the velocity map is a fair picture at full sky and the temperature map is not. New columns filled the same way (extinction, G - G_RVS, metallicity, age) would have the same weakness, and it would change as the user zooms. ESA's maps also use medians, HEALPix cells and, for extinction, smoothing; the engine has only a mean per screen pixel.

Star trails: 46,121 loaded rows have parallax of at least 10 and a radial velocity, against 168,309 in the whole file. Both counts include the known repeated stars. The archive has no `ra` or `dec`, but they can be recovered from the map position.
