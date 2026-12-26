---
log_id: 2026-12-23_10
date: 2026-12-23
type: RESEARCH
status: draft
scope: [arrowtiles, deepgraph]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Gaia Data Needed for ESA's Ten Maps, DR3 and DR4

Nothing was downloaded beyond listings, file headers and web pages. Column sizes are extrapolated from sampled Parquet footers (DR3: 12 of 2,017 files, 9.2 M rows; DR4 `gaia_source`: 14 of 2,813 files), so treat them as about 10% accurate at best.

## The ten maps (top to bottom in ESA's `iow_20230613` composite)

| # | Map | ESA's stated recipe | DR3 columns |
| :-- | :-- | :-- | :-- |
| 1 | Star trails | 40,000 random stars within 100 pc, known radial velocity, parallax better than 10%, 400,000 years ahead | `gaia_source`: position, `parallax`, `parallax_error`, `pmra`, `pmdec`, `radial_velocity`, G |
| 2 | Age | Random 10 M stars, average age | `astrophysical_parameters.age_flame`, `flags_flame` |
| 3 | G - G_RVS | Median, HEALPix 7 | `gaia_source`: `phot_g_mean_mag`, `grvs_mag` |
| 4 | RR Lyrae metallicity | About 134,000 stars | `vari_rrlyrae.metallicity` |
| 5 | Extinction A0 | ~470 M stars, HEALPix 10, smoothed, 0 to 4 | `gaia_source.azero_gspphot` |
| 6 | Interstellar bands (DIB) | Equivalent width, HEALPix 5 | `astrophysical_parameters`: `dibew_gspspec`, `dibqf_gspspec` |
| 7 | Radial velocity | Median | `gaia_source.radial_velocity` |
| 8 | Metallicity [M/H] | HEALPix map of GSP-Spec stars | `astrophysical_parameters`: `mh_gspspec`, `flags_gspspec` |
| 9 | Radial velocity + proper motion | Streamlines over velocity; stars with "well defined distances" | `gaia_source`: 7 plus `pmra`, `pmdec`, `parallax`, `parallax_error` |
| 10 | Sky in colour | All stars, G/BP/RP | `gaia_source`: G, BP, RP |

Not stated on ESA's pages, to be taken from the papers: the quality cuts for 6 and 8, and the distance cut for 9.

## DR3 sources

- `gaia_source`: column reads from the STScI HATS copy. 1,812,731,847 rows against ESA's 1,811,709,771, so deduplicate on `source_id` and check the total. Proposed 19 columns, about 135 GB: `source_id, ra, dec, parallax, parallax_error, pmra, pmdec, phot_g_mean_mag, phot_bp_mean_mag, phot_rp_mean_mag, ruwe, radial_velocity, radial_velocity_error, grvs_mag, grvs_mag_error, teff_gspphot, azero_gspphot, distance_gspphot, phot_variable_flag`. ESA's own bulk files are gzip CSV, 753 GB.
- `astrophysical_parameters`: ESA only, 256 GB gzip CSV, no column reads. Query only the rows needed through the ESA archive instead. The service returned 503 errors on 2026-12-23.
- `vari_rrlyrae`: 111 MB.

## DR4 sources

ESA publishes Parquet files that support column reads (`cdn.gea.esac.esa.int/Gaia/gdr4/`).

- `GaiaSource` (2,000,033,276 rows, 586 GB): the matching 19 columns are about 120 GB (`teff`, `ag` replace the DR3 names; A0 is in `ApXp`).
- `ApXp` age and A0: about 8 GB. `ApRvs` metallicity: about 1 GB. `vari_rrlyrae` 205 MB, `interstellar_medium_params` 167 MB (DIB by latitude, longitude **and distance**), `lmc_smc_members` 4.1 GB, `m31_m33_members` 33 MB.

| Measurement | DR3 | DR4 |
| :-- | --: | --: |
| Radial velocity | 33,812,183 | 84,672,577 |
| G_RVS | 32,232,187 | 130,282,133 |
| Age and mass | 128,611,111 | 998,981,564 |
| Parameters from BP/RP spectra | 470,759,263 | 999,939,280 |
| Parameters from RVS spectra | 5,591,594 | 35,825,564 |

DR4 counts are from ESA's `web/gaia/dr4` page, which still warned of a final update.
