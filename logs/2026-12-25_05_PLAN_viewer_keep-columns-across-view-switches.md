---
log_id: 2026-12-25_05
date: 2026-12-25
type: PLAN
status: pending-approval
scope: [viewer]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Brief for Antigravity: Stop View Switches From Reloading Every Tile

**Goal:** in the Gaia app, switching between views downloads nothing and never empties the screen.

- **Where:** the deepgraph repo. Line numbers are from commit `0efddc7`.
- **File format:** no change. The current `.arrowtiles` file already has what is needed.
- **Background:** `2026-12-25_04`, sections 1 and 4.

## The problem

When a view needs a column that is not loaded, `setRequestedColumns` (`src/PMTilesClient.ts:1127`) drops every tile and downloads it all again. Measured in the running app at the whole-sky view:

| Switch | Tiles dropped | Downloaded again |
| --- | ---: | ---: |
| Colour to distance | 21 of 21 | 52.3 MB |
| Distance to motion | 21 of 21 | 52.3 MB |
| Motion back to colour | 21 of 21 | 52.3 MB |

A filter on a column that is not loaded takes the same path (`syncFilterExtraColumns`, `src/lib/ViewerLayer.ts:606`).

Every tile we download already contains all the columns. The worker decodes only the ones asked for, and the rest is thrown away.

## Part 1: let an app name the columns to keep

1. Add an optional list to `DeepgraphPreset` (`src/lib/types.ts:376`), for example `keepColumns?: string[]`.
2. Always request the view's columns plus the kept ones. The early return in `setRequestedColumns` then does the rest, because nothing new is needed.
3. Use only names that are in the file's `schemaFields` (`src/lib/DatasetSession.ts:331`). Today a name that is not in the file still gets a buffer full of `NaN` (`src/workerCodec.ts:573`), which wastes memory.
4. Apply the list before the first tile is requested. Otherwise the app loads the first view twice.
5. In `GAIA_DEMO_PRESET` (`apps/gaia/gaiaPreset.ts:81`), list all seven value columns: `phot_g_mean_mag`, `bp_rp`, `parallax`, `pmra`, `pmdec`, `radial_velocity`, `teff_gspphot`.

The engine must not contain Gaia column names. With no list, it must behave exactly as it does today.

I tried this in the running app by asking for all seven columns from the browser console. Switching then made 0 downloads, kept all 21 tiles, and the distance view looked the same.

## Part 2: limit tile memory in bytes

Kept columns need more graphics memory. I visited eight places on the sky (list below) and measured it:

| Columns | Tiles held | Graphics memory |
| --- | ---: | ---: |
| Today's default view | 228 | 176 MB |
| All seven kept | 246 | 537 MB |

The only limit today is 250 tiles, whatever their size (`src/PMTilesClient.ts:1801`).

1. Add an optional limit in bytes next to `maxTileCache` (`src/lib/types.ts:567`). Suggested default: 512 MB. Keep the 250-tile limit as well; whichever is reached first applies.
2. Count real graphics memory. `getLiveTileGpuBytes()` (`src/core/TileGpuStore.ts:660`) already does.
3. Drop the tiles that have been off screen the longest, as today.
4. Never drop tiles that are on screen, or zoom levels 0 to 2. If those alone are over the limit, go over it. Today's code already protects them; keep that rule, or tiles will drop and reload forever.

In my test the first view with kept columns used 115 MB for its 37 tiles, so 512 MB leaves plenty of room.

## Done when

Test on the real file, `public/gaia_full.arrowtiles`.

| Check | Pass |
| --- | --- |
| Open the app | The first view's 21 tiles are downloaded once, not twice |
| Switch through all four Gaia views, then colour by `parallax`, `pmra` and `pmdec`, then back | 0 tile downloads, and the number of loaded tiles never drops |
| Add and remove a filter on `parallax` | 0 tile downloads |
| Same camera, with and without the list | The pictures match in every view |
| Visit the eight places | Memory stays at or under the limit, and no on-screen tile is dropped |
| Set a small limit, for example 100 MB, and repeat | On-screen tiles stay; no tile is dropped and reloaded while the camera is still |
| List a column that is not in the file | It is ignored, with no buffer made |
| A file with no list (LMSys sample) | Same behaviour as today |

The eight places: the Galactic centre at 16x, then at 32x the Large and Small Magellanic Clouds, Andromeda, Triangulum, Omega Centauri, Cygnus (l=80, b=1) and the Pleiades. Compare pictures there too, not only at the whole sky.

Then run the usual checks: `npm run typecheck`, `npm run test:unit`, `npm run test:e2e`, `npm run test:e2e:heavy`.

`tests/brush-mosaic.spec.ts:711` switches colour on purpose to force a reload. It should still pass, because the LMSys sample has no list. Please do not change that test to make it pass.

## Not in this job

- **Downloading only the columns a view needs.** That needs the v0.2 file layout.
- **Lowering detail when memory is full.** Needed for 3D, not here.
- **Reordering waiting downloads** with `p-queue`'s `setPriority`. A separate, small change.
- **Picking the brightest star on a click** (`2026-12-25_03`). Also separate.

## If something does not fit

If the code does not match this brief, or a check fails for a reason not listed here, stop and say so before working around it. Do not push or publish. When it is done, report the numbers for each check, and the owner can ask me to repeat the measurements.
