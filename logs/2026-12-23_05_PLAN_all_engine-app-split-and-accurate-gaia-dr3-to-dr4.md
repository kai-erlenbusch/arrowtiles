---
log_id: 2026-12-23_05
date: 2026-12-23
type: PLAN
status: draft
scope: [deepgraph, arrowtiles]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Engine and App Split, and an Accurate Gaia App from DR3 to DR4

## Owner decisions (2026-12-23)

- Keep every Gaia view. The goal is to recreate all major DR3 visualization types, then move to DR4.
- Every Gaia view must be accurate to Gaia.
- `deepgraph` becomes an agnostic engine: no menus, notebooks or app features. Scale back edges and nodes.
- A Gaia app is the engine's demo. A separate app builder (unnamed) comes later.

## Blocking finding

The local Gaia source (`s3_cache`, 41 Parquet files) has `ra, dec, parallax, magnitude, bv, pmra, pmdec, radial_velocity, teff_gspphot`. It has **no `source_id`**, so stars cannot be joined reliably to Gaia's age, metallicity, extinction or RR Lyrae tables. It also holds 1,348,176,623 stars; ESA lists 1,811,709,771 for DR3.

## Views and the data they need

Columns marked * come from a page summary and must be checked against the archive.

| ESA DR3 view | Today | Needed |
| :--- | :--- | :--- |
| 1 Stellar motion | Measured | ESA's selection |
| 2 Stellar age | Temperature | `age_flame`* |
| 3 Brightness and dust, median G-GRVS | Colour/temperature estimate | `grvs_mag`* |
| 4 RR Lyrae metallicity | Made up | `vari_rrlyrae.metallicity` |
| 5 Extinction A0 | Same estimate as 3 | `azero_gspphot` |
| 6 Interstellar bands | Dust estimate plus noise | Published DIB data |
| 7 Radial velocity | Measured | ESA's statistic and selection |
| 8 Metallicity [M/H] | Mostly a formula | `mh_gspspec`* with quality flags |
| 9 3D motion | Measured | Stars with well-defined distances only |
| 10 Sky in colour | Measured, partial catalogue | Full catalogue |

ESA draws 3, 5, 6 and 8 as sky-cell (HEALPix) maps, so the engine needs a general cell-map layer.

## DR4

ESA's content page says DR4 is available: `gaia_source` 2,000,033,276 rows (586 GB). Drive D has 263 GB free. DR3's `astrophysical_parameters` is split into `ap_xp`, `ap_rvs` and others. Bulk file format was not found.

First DR4 views: star fields, variable stars, interstellar medium, quasars (a 3D view in ESA's version).

## Stages

1. **Protect and split.** Commit the uncommitted `deepgraph` work. Engine keeps loading, camera, drawing, picking, filtering and a layer API. Gaia shaders, presets and the controls panel move to the Gaia app; notebooks and Mosaic to their own packages; edges to an optional module. Add reference images.
2. **Engine quality.** Prototype wins from `2026-12-23_04`, idle redraw, crisp points, sky quality, seams.
3. **Accurate DR3.** Small ESA tables first, then `source_id`. A view ships only with its source table, selection, units and a comparison to ESA's image.
4. **DR4.** Start with small tables and one sky region, then the full catalogue.
5. **App builder.** After the Gaia app shows what an app needs from the engine.
