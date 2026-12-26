---
log_id: 2026-12-23_11
date: 2026-12-23
type: AUDIT
status: draft
scope: [arrowtiles, deepgraph]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Handoff to Antigravity: ArrowTiles and Deepgraph

Written by Claude Code. **Your role:** review this work first, then take over as the main coding agent when the owner says so.

## 1. Read this first

1. **None of the ArrowTiles work below is committed.** It exists only in the working folder. Do not run `git checkout`, `git clean`, `git stash` or `git reset` there before it is committed.
2. Deepgraph's work is committed on the local branch `engine-app-split`. It is not pushed.
3. Nothing was pushed or published in this period.
4. The current Gaia data is incomplete and contains repeated stars (section 5). Several Gaia views do not show real measurements (section 6).
5. The owner has two objections to the "light file" design that are not resolved (section 4).

| | ArrowTiles | Deepgraph |
| :-- | :-- | :-- |
| What it is | DuckDB + Rust builder for one-file `.arrowtiles` archives | WebGPU viewer that streams those archives |
| Folder | `D:\exploratory\duckdb-extension\duckdb-arrowtiles` | `D:\exploratory\duckdb-extension\deepgraph-arrowtiles-sandbox` |
| Branch and commit | `main` at `43e89b6` (= `origin/main`), plus uncommitted work | `engine-app-split` at `2664c90`, 5 commits ahead of `main` |
| Latest tag | `v0.1.1` | `v0.1.3` |
| Uncommitted | 11 changed files (+452 / -1,002 lines) and new files, including `regions.rs` (1,451 lines) | None |
| Checks run on 2026-12-23 | 77 of 77 tests pass | 33 of 33 unit tests pass, type checks clean |
| Not rerun | | Browser (Playwright) suites, since the last commit |

Each repository has an `AGENTS.md` with its rules. The numbered logs in this folder hold the detail behind each section.

## 2. What the owner wants

- **Quality first.** The November 2026 pictures are the minimum bar. An earlier change made the Gaia picture worse, and the owner noticed.
- **Real data only.** Recreate all ten of ESA's main DR3 sky maps, "100% accurate to GAIA", then move to DR4. No view may be dropped.
- **Deepgraph is an agnostic engine**, like cosmos.gl: no menus, notebooks or app features. The Gaia app is its demo. A separate app builder comes later.
- **A cleaner look**, without losing deepgraph's own character.
- **One file per dataset.** No companion files next to the `.arrowtiles` archive.
- **No display choices stored in the data.**
- **Test weak points before building.** Always check zooms into Andromeda, Triangulum, both Magellanic Clouds and star clusters.
- **Plain, specific answers.** When the owner asks a question, answer it. Do not start work instead.
- Do not raise licensing before the build is finished.

## 3. Work done: ArrowTiles builder (uncommitted)

**The change.** The old builder sorted the whole dataset, then placed rows one at a time. The new one never sorts the whole input:

1. **Pass 1:** DuckDB streams rows in any order. Rust writes them into quadtree region files on disk.
2. **Pass 2:** Rust decides which rows the zoomed-out tiles keep, then builds regions in parallel and copies the compressed tiles into the archive.

It relies on one claim: a place in the pyramid always goes to its highest-priority contender, so the result does not depend on arrival order.

**Measured on this computer, 24 GB memory setting:**

| Rows | Old builder | New builder | Same bytes as old? |
| --: | --: | --: | :-- |
| 100 million | 137.4 s and 109.2 s | 26.7 s and 25.9 s | Yes |
| 1,348,176,623 | 15,132 s (4 h 12 min, November) | 622 s (10 min 22 s) | Yes, SHA-256 `cd712253...` |

- The 100-million runs alternated old and new. The full-size comparison is one run each, a month apart.
- 68 of 68 combinations of column types, sort keys and directions also matched the old builder.
- **Cost:** temporary disk use rose from 52 GB (48.27 GiB, November) to 123 GB at full size.
- **Not proven:** why the old builder slowed so much at full size. I first blamed memory, but limiting memory at 100 million rows did not slow it.

**Other changes:**

- `repeated_rows` (`--repeated-rows warn|drop|error|keep`). The default warns.
- A build no longer deletes the user's own files in `<temp_dir>/partitions` (finding F1 in log `_02`).
- `flate2` is pinned in `Cargo.toml` only to keep header bytes identical. It looks unused; do not remove it.
- `README.md`, `AGENTS.md` and `docs/SPEC.md` are updated. SPEC now allows a builder to drop repeated rows.

**Files:** `arrowtiles-engine/src/regions.rs` (new), `arrowtiles-engine/src/lib.rs`, `arrowtiles/builder.py`, `arrowtiles/__main__.py`, `tests/test_region_build.py` (new).

**Loose ends:**

- `tqdm` is no longer used but is still listed in `pyproject.toml` and `.github/workflows/release.yml`.
- `regions.rs` had three minor clippy warnings when last checked. Clippy was not rerun after the final speed changes.
- Temporary files are not compressed (section 7, step 3).
- The `--resume` fingerprint does not record the engine version (F7 in log `_02`).
- F6 in log `_02` (large `grid_size` with a small row limit fails late) was not properly retested on the new builder.

## 4. Work done: Deepgraph (committed locally)

| Commit | What it does | Log |
| :-- | :-- | :-- |
| `8a728b1` | Checkpoint of the owner's own Gaia tuning and notebook edits | |
| `f49c87e` | Reference images for every Gaia view | |
| `991fca9` | Moves the Gaia app and its formulas out of the engine, into `apps/gaia/` | `_05` |
| `4479fa8` | Draws only when something changes. Idle draws in 2 s: 162 to 0. Median click at the galactic centre: 141 ms to 8 ms (Intel graphics) | `_07` |
| `2664c90` | Adds the light of stars that are not loaded, from a companion file | `_08`, `_09` |

**The light file needs a redesign.** The browser can load only a few million of the 1.35 billion stars, so dense areas showed square patches. `gaia_full.light.pmtiles` (345 MB, made by `scripts/build_light.py`) stores a precomputed glow for the missing stars. It fixed the patches in the main sky view, but the owner objects to two things:

1. It is a second file.
2. It stores our brightness and colour choices, not measurements.

A replacement was suggested but **not tested or approved**: store plain star counts per sky cell, by brightness and colour, inside the `.arrowtiles` file, and let the viewer turn them into glow. That is a format change, so it needs `docs/SPEC.md`, the Python reader and validator, `DatasetSession.ts`, and tests in both repositories.

**Known problems still open:**

- Star trails, averaged maps and filtered stars can still show square patches.
- 3D motion lines point the wrong way (median error 34°) and flicker while moving (log `_06`).
- Highlighted points in unloaded tiles are invisible (F2 in log `_02`).
- Custom axes only ever load the overview, 16% of rows on LMSys (F4 in log `_02`).
- Bright stars drift at deep zoom because positions are 16-bit per tile (F5 in log `_02`).

## 5. The data

**Source.** `s3_cache` (41 Parquet files, 67 GB) was downloaded in July from a public copy of Gaia DR3 hosted by the Space Telescope Science Institute, not from ESA.

| | Rows |
| :-- | --: |
| ESA's DR3 total | 1,811,709,771 |
| The public copy | 1,812,731,847 |
| Our download | 1,348,176,623 |
| Repeated rows the new builder found in ours | 882,902 |

- **Two jagged bright shapes in the sky are bad data, not a drawing bug.** About 440,000 stars near RA 69 to 79, Dec 48 to 54 are stored three times.
- The download skipped stars without a colour or a parallax, and dropped `source_id`.
- `public/gaia_full.arrowtiles` (34 GB) still has the repeats. **A corrected file has not been built.** It should take about 10 minutes with `repeated_rows="drop"`. Write it to a new file and do not overwrite the current one.

**Getting better data.** Log `_10` lists the exact columns, sources and sizes. In short:

- Six of the ten ESA maps need only the main table: 19 columns, about 135 GB.
- The other four (age, RR Lyrae, interstellar bands, metallicity) need small extras, roughly 1 GB by estimate.
- ESA publishes DR4 as Parquet, so single columns can be read from the official source: about 120 GB for the matching columns.
- Nothing has been downloaded, and the owner has not approved a download.

**Disk space.** D: has about 396 GB free. My estimate for a full DR3 download and build is 385 to 435 GB at peak, so it is borderline.

## 6. The ten Gaia views today

| # | ESA map | What our view shows now | Real? |
| :-- | :-- | :-- | :-- |
| 1 | Star trails | Measured motions, but not ESA's star selection | Mostly |
| 2 | Stellar age | Temperature with the colours reversed | **No** |
| 3 | Dust (G minus G-RVS) | An estimate from colour and temperature | **No** |
| 4 | RR Lyrae stars | Randomly picked stars, invented metal content | **No** |
| 5 | Extinction | The same estimate as 3 | **No** |
| 6 | Interstellar bands | The dust estimate plus random noise | **No** |
| 7 | Radial velocity | Measured, but distant stars count four times | Mostly |
| 8 | Metallicity | Mostly a fixed formula | **No** |
| 9 | Velocity and motion | Measured colour, wrong line directions | Partly |
| 10 | Sky in colour | Measured, but missing 26% of DR3 | Mostly |

Until real data is in place, views 2 to 6 and 8 should not be presented as Gaia results.

## 7. Suggested next steps

Only the builder speed work was approved by the owner. The rest are suggestions.

1. **Review the builder** (section 8), then commit it locally if the owner agrees.
2. **Build the corrected star file** and check that the two false shapes are gone.
3. **Compress the temporary build files.** Planned, not started, savings not measured. Zstandard at its fastest setting on each block in `append_batch`, unpacked in `read_batches`, possibly after regrouping each column's bytes. `region_memory` estimates memory from file size, so it must use uncompressed sizes or builds could run out of memory. Also add a checksum per block and change the manifest version.
4. **Get real data for views 2, 4, 6 and 8** (the small extras) and compare each with ESA's picture.
5. **Decide how the glow is stored** (section 4).
6. **Download full DR3**, remove repeats by `source_id`, and check the total against ESA's. Then repeat for DR4.
7. **Format v0.2: column groups.** Views would fetch only the columns they need. Measurements suggest about 70% less to download for the sky view.

## 8. What to review

Please challenge these rather than trust them. Most important first:

1. **Is the placement claim always true?** See `Top::offer`, `Top::cutoffs` and `Settled::kept_at` in `regions.rs`. Many threads insert rows using cutoffs that may be out of date. The code assumes an old cutoff is always safe.
2. **Can memory run out?** Check `region_memory`, `ROW_OVERHEAD_BYTES` and the budget logic on wide tables with long text columns. Only Gaia, LMSys and small synthetic tables were tried.
3. **Is dropping repeated rows safe as an option?** A row is a repeat when its position and every column except `row_id` match. Is `warn` the right default, and is the SPEC wording right?
4. **Is `--resume` safe** after an engine upgrade or an interrupted Pass 1?
5. **Do the tests prove enough?** `tests/test_region_build.py` checks the result against a separate plain-Python version of the rule, on small data.
6. **Is `engine-app-split` ready to merge?** It changes 53 files. Check that nothing Gaia-specific is left in `src/`, and that the light code belongs in an agnostic engine at all.
7. **Do the pictures hold up?** Compare against the November images at every zoom. Performance was measured mostly on Intel graphics.

## 9. How to run things

ArrowTiles, from its folder:

```powershell
$env:VIRTUAL_ENV = (Resolve-Path .\.venv).Path
maturin develop --release
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

Deepgraph, from its folder:

```powershell
npm run typecheck
npm run test:unit
npm run test:e2e
npm run dev -- --port 5180
```

The last command opens the Gaia app at `http://localhost:5180/`. It is not running at the moment.

To compare against the old builder, `D:\exploratory\duckdb-extension\_scratch_build\old` holds the old package and its compiled engine, and `base.py` and `base_old.py` in the folder above run the same build with each. Corrected 2026-12-24: do not delete `_scratch_build`. It now also holds the only copy of the DuckDB extension proof (log [`2026-12-24_02`](2026-12-24_02_AUDIT_all_duckdb-extension-handoff-to-antigravity.md)).

## 10. Hard rules

- No `git push`, `npm publish`, `maturin publish` or `twine upload` without the owner's explicit instruction.
- Never read or copy code from `deepscatter`, `deepscatter-source`, `Quadfeather` or `gaia-deepscatter-study`. Copies of some of these sit next to the repositories.
- Rebuilding the same input must give a byte-identical file.
- Do not overwrite `public/gaia_full.arrowtiles` or delete `s3_cache` until replacements are checked and the owner agrees.

## 11. What went wrong in this collaboration

Worth knowing, so it is not repeated:

- Changes were built before their weak points were tested, and picture quality dropped.
- Early reviews focused on LMSys and missed most Gaia views.
- The light file was built as a separate file with display choices baked in, without checking that with the owner first.
- One speed comparison was invalid because both sides ran the new code. It was caught and rerun; the numbers above are from the rerun.
- Explanations were often vague or mixed several topics, and I started a test when the owner had only asked for an explanation.

## 12. Log index for this period

| Log | Subject |
| :-- | :-- |
| [`_01`](2026-12-23_01_RESEARCH_all_deepscatter-pubmed-and-gaia-dr4-bar.md) | What a successor to Deepscatter has to beat |
| [`_02`](2026-12-23_02_AUDIT_all_codebase-review-against-pubmed-and-gaia-bar.md) | Review of both codebases, findings F1 to F8 |
| [`_03`](2026-12-23_03_RESEARCH_deepgraph_core-graphics-and-performance-study.md) | Graphics and performance study |
| [`_04`](2026-12-23_04_RESEARCH_all_gaia-modes-graphics-and-performance-review.md) | Every Gaia view reviewed |
| [`_05`](2026-12-23_05_PLAN_all_engine-app-split-and-accurate-gaia-dr3-to-dr4.md) | Plan: engine/app split and accurate Gaia |
| [`_06`](2026-12-23_06_AUDIT_deepgraph_shader-engine-review.md) | Shader engine review |
| [`_07`](2026-12-23_07_WALKTHROUGH_deepgraph_draw-only-on-change.md) | Drawing only on change |
| [`_08`](2026-12-23_08_RESEARCH_all_gaia-true-light.md) | Light of stars that are not drawn: tests |
| [`_09`](2026-12-23_09_WALKTHROUGH_all_gaia-light-in-the-engine.md) | The light file, as built |
| [`_10`](2026-12-23_10_RESEARCH_all_gaia-data-for-ten-esa-maps.md) | Data needed for ESA's ten maps, DR3 and DR4 |
