---
log_id: 2026-12-31_01
date: 2026-12-31
type: WALKTHROUGH
status: executed
scope: [writer, spec]
source_artifact: logs/2026-12-29_03_PLAN_all_trustworthy-and-good-by-default.md
conversation_id: 08f564f2-95c1-4b5f-b446-5fb13d4d48ab
---

# Part 5 Release Preparation & Goldfish Audit — `arrowtiles==0.2.0`

Completed Part 5 release preparation for `arrowtiles==0.2.0` on `spec/0.2` (paired with `deepgraph@0.3.0` and `pydeepgraph==0.3.0`), pausing cleanly at the Release Gate before any merge, tag push, or PyPI upload.

---

## 1. Summary of Changes

1. **Format `"0.2"` Default & Finalized Specification (`docs/SPEC.md`, `arrowtiles/builder.py`, `arrowtiles/__main__.py`):**
   - Flipped `SPEC_VERSION` in `arrowtiles/builder.py` from `"0.1"` to `"0.2"` so `build_generic()`, `build_gaia()`, `ArrowTilesBuilder.build()`, and `arrowtiles build` emit `.arrowtiles` `v0.2` archives by default (with per-column lanes, lossless `(2, 4, 8) × (shuffle, delta-shuffle)` numeric packing, per-tile `"groups"` counts, and default `32×32` `"area"` counts & sums via `area="auto"`).
   - Preserved byte-identical `v0.1` archive output via `--format 0.1` / `format_version="0.1"`, and pinned `scripts/build_samples.py` (`--format 0.1` default) plus `scripts/bench/build_phase4_datasets.py` (`format_version="0.1"`) so downstream `v0.1` regression fixtures remain reproducible.
   - Removed `"draft"` labels across `docs/SPEC.md`, `arrowtiles/{builder,reader,validator,_validate_v02,__main__}.py`, `README.md`, `AGENTS.md`, and `v0.2` test docstrings.
2. **Version Bump & Repository Hygiene (`0.2.0`):**
   - Bumped package and native crate versions to `0.2.0` across `pyproject.toml`, `arrowtiles/__init__.py`, `arrowtiles-engine/Cargo.toml`, and `Cargo.lock`.
   - Added `.claude/` and `dist/` to `.gitignore` and scrubbed remaining local workstation paths from historic handoff logs (`logs/2026-12-23_11_*.md`, `logs/2026-12-24_02_*.md`).
   - Added the Ecosystem Version Compatibility table (`arrowtiles` `0.1.x`/`0.2.x` × `deepgraph`/`pydeepgraph` `0.1.x`–`0.3.x`) and measured `.arrowtiles v0.2` vs. Cloud-Optimized GeoParquet (`COGP`) browser benchmark table (`logs/2026-12-26_07_RESEARCH_arrowtiles_v02-against-parquet.md`) to `README.md`.
3. **Validator & Reader Hardening (Pre-Release Goldfish Audit Fixes):**
   - **`arrowtiles/validator.py` & `arrowtiles/reader.py`:** Rejected explicit `null` (`None`) values for `"required_features"` and `"tiling"` across both `v0.1` and `v0.2`, and guarded `v0.1` `stats[col].categories` length checks against non-list JSON values.
   - **`arrowtiles/_validate_v02.py`:** Added strict integer guards (`_is_int`, rejecting `bool` and `str`) on `total_rows` and `null_count`; required valid non-nullable `row_id`/`x_u16`/`y_u16` types before running cross-tile DuckDB SQL; guarded categorical code checks against non-list `categories` and non-integer column schemas; avoided `KeyError` on duplicate `"sum"` fields in corrupt `"area"` schemas; and checked `split` column values in `DOUBLE` prior to `BIGINT` casting so out-of-range tile values report clean validation errors rather than `duckdb.ConversionException`.
   - **`arrowtiles/reader.py`:** Added `_summary_lane()` bounds and lane-kind validation in `read_area()` and `read_groups()` so negative indices or non-summary lane indices raise `ValueError`.

---

## 2. Verification Matrix (`[Measured]`)

| Check | Result |
| :--- | :--- |
| `cargo check --manifest-path arrowtiles-engine/Cargo.toml --locked` | **PASS** (`arrowtiles_core v0.2.0`) |
| `maturin develop --release --locked` + `pytest -v -rs -p no:cacheprovider -W error::UserWarning` | **PASS (`184 / 184` tests, `0` warnings)** |
| `maturin build --release --locked` + `maturin sdist` packaging check | **PASS** (`arrowtiles-0.2.0-cp39-abi3-win_amd64.whl` + `arrowtiles-0.2.0.tar.gz` include `LICENSE`, `NOTICE`, `docs/SPEC.md`; `0` `.claude/` files) |
| Cross-repo `pydeepgraph==0.3.0` `pytest -W error` against `arrowtiles==0.2.0` | **PASS (`18 / 18` tests)** |
| `arrowtiles validate` & `arrowtiles inspect` (`0.1` sample + default `0.2` archive) | **PASS** |
| Workstation path & secret `git grep` scan | **PASS (`0` matches)** |
| Zero-Context Goldfish Pre-Release Audit (`research` subagent) | **PASS (`0` Blockers, `0` Majors after hardening)** |
