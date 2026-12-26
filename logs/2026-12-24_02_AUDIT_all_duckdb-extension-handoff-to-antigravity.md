---
log_id: 2026-12-24_02
date: 2026-12-24
type: AUDIT
status: draft
scope: [arrowtiles, deepgraph]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Handoff to Antigravity: the ArrowTiles Extension for DuckDB

Written by Claude Code, for a discussion between the owner, Antigravity and Claude. **Nothing here is approved to build yet.** It adds to the first handoff, log [`2026-12-23_11`](2026-12-23_11_AUDIT_all_project-handoff-to-antigravity.md), and corrects it where section 8 says so.

## 1. In short

- DuckDB can now **write and read** `.arrowtiles` files, using a small test extension.
- **Writing** gives the same bytes as the Python builder. **Reading** gives correct values and is fast enough for linked charts on LMSys.
- It is a proof in a throwaway folder, on Windows and DuckDB 2.0.1 only.
- The tests found one gap in ArrowTiles itself: small file damage goes unnoticed (section 4).
- Five decisions are needed before anyone builds the real version (section 6).

```sql
COPY (SELECT ...) TO 'map.arrowtiles' (FORMAT arrowtiles, X 'x', Y 'y', ID 'row_id');
SELECT model, count(*) FROM 'map.arrowtiles' WHERE x BETWEEN 2 AND 3 GROUP BY model;
```

## 2. Protect this work first

| What | Where | Saved in Git? |
| :-- | :-- | :-- |
| The proof (1,359 lines of Rust, plus tests) | `D:\exploratory\duckdb-extension\_scratch_build\arrowtiles-extension-proof` | **No. This is the only copy** |
| ArrowTiles builder work, including `regions.rs` | `duckdb-arrowtiles`, `main` at `43e89b6` | **No. 11 changed files and the new ones are uncommitted** |
| Deepgraph | `deepgraph-arrowtiles-sandbox`, `engine-app-split` at `7403a78` | Yes, locally. Not pushed |

- Do not run `git checkout`, `git clean`, `git stash` or `git reset` in `duckdb-arrowtiles`.
- Do not delete `_scratch_build`. The first handoff called all of it disposable. That is no longer true.
- The proof did not change either repository.
- ArrowTiles' own tests were rerun today with the uncommitted work in place: 77 of 77 pass.

## 3. What was tested

**Writing**

| Test | Result |
| :-- | :-- |
| All 2,835,490 LMSys rows, 5 data columns | Same bytes as the Python builder |
| Rows shuffled, with ids given | Same bytes |
| Nulls, NaN, accents, decimals, too many categories, long text | Same bytes |
| A join with no ids, built twice | Two different files, so such queries need an id column |
| 10 kinds of bad input | Clear error, old file kept, nothing left behind |
| Memory, with low limits set | 621 MB at most for the whole process |

**Reading**

| Test | Result |
| :-- | :-- |
| Four archives against ArrowTiles' Python reader | Every value matches |
| Wide LMSys archive against the original Parquet | 23 columns exact. 11 match at Float32, the precision they are stored in. Positions are off by at most 0.0003 on a map 40 wide |
| 150 random boxes, plus joins, views and prepared queries | Same answers as a loaded table |
| Brightness counts over all 1,348,176,623 Gaia stars | Same as the source files |
| Andromeda, Triangulum and Small Magellanic Cloud boxes | Within 1, 0 and 10 stars of the source, from position rounding |

**Speed.** 8 threads, files already in the disk cache. LMSys is the median of 5 runs. Gaia is one or two runs.

| Question | ArrowTiles | Parquet |
| :-- | --: | --: |
| LMSys, count by model | 24 ms | 6 ms |
| LMSys, small box on the map | 6 ms | 15 ms |
| LMSys, load 6 columns into memory | 76 ms | 63 ms |
| LMSys with 36 data columns, slowest chart question | 131 ms | 32 ms |
| Gaia, box around Andromeda | 34 to 54 ms | 150 to 176 ms (similar box, not identical) |
| Gaia, count every star by brightness | 12.4 s | 5.3 s |

Whole-sky Gaia questions are too slow for live charts from either format. They need totals worked out in advance.

## 4. Limits and risks

1. **Damage goes unnoticed.** I scrambled 400 bytes in a copy. 201 y positions changed, and neither the reader nor `arrowtiles validate` reported it. Tiles carry no checksum. This affects ArrowTiles today, with or without an extension.
2. **One build per DuckDB release.** The proof uses DuckDB's version 2 extension interface, which is not stable yet. The stable version 1 gives a writer no column names.
3. **The build rules now exist twice:** in `builder.py` (1,809 lines) and in the proof's `build.rs` (523 lines). They would drift apart.
4. **Cancelling late does not stop a build.** Once tile building starts, it finishes and writes the file. DuckDB then reports "Interrupted".
5. **Large builds need disk space.** I estimate about 170 GB of temporary files for Gaia, from 126 bytes per row on LMSys. Writing Gaia was not tested.
6. **Not supported:** date and time columns, resuming a build, old v0.0 archives.
7. **Not tested:** DuckDB in a browser, reading over the web, Linux, Mac, other DuckDB versions, a truly cold disk, and more than one pattern of file damage.

## 5. What it would be good for

- **Making maps:** one SQL line, from anything DuckDB can read, without Python code.
- **Charts beside a map:** counts, histograms and box selections straight from the archive, in notebooks and local apps.
- **Checking data:** any archive can be queried like a table.

**It does not remove every second file.** `marimo_lmsys_mosaic.py` builds a Parquet file for its charts, but also for conversation links and message previews. Those need `conversation_id` and `content`, which the archive leaves out. The extension would replace the chart part, and the step that turns an archive back into Parquet when the original is missing. I told the owner earlier that one file could feed the map and its charts. That is right for the charts only.

## 6. Decisions to make together

| # | Question | Claude's view |
| :-- | :-- | :-- |
| 1 | **Do we commit the ArrowTiles work locally before a second agent edits that folder?** The owner chose to leave it uncommitted during the first review. | Yes, on a new local branch, not pushed. Copy the proof's source and tests somewhere tracked at the same time. |
| 2 | **Do we build the extension now, later, or not at all?** | Worth building. But deepgraph's graphics come first for the owner, so if one agent does both, the extension waits. |
| 3 | **Where do the build rules live?** Either the extension keeps its own copy, or the checks move into Rust and both Python and DuckDB call them. | Move them into Rust. It is more work, but there is then one set of rules. The byte-for-byte tests can guard the move. |
| 4 | **Do we add a checksum to every tile, and when?** | Yes, and before the corrected star file is built, because it changes every archive's bytes. Zstandard has a built-in checksum that may do the job without a format change. **I have not tested that**, in the readers or in the browser. |
| 5 | **Do we accept one build per DuckDB release?** | Yes for our own use. Wait for the stable interface before publishing. |

**One smaller idea, not tested:** store `x_u16` and `y_u16` first instead of near the end. Box queries on wide files would then unpack less of each tile. It also changes every archive's bytes, so decide it together with number 4. Check first that no reader relies on column position.

## 7. What I would like you to challenge

Most important first. Paths are inside the proof's `ext/src/`.

1. **Can tile skipping ever lose rows?** `filters` in `scan.rs` stores the x and y limits with the query's bind data and only ever narrows them. If DuckDB reuses that data with a different filter, rows could go missing without an error. My tests of prepared queries, views and repeated use in one query passed.
2. **Is memory handed over safely?** `exec` in `scan.rs` points DuckDB at our columns without copying them. I keep each block until the next call.
3. **Does `end_of_columns` in `archive.rs` hold for every column type?** It stops unpacking after the last column needed, and assumes buffers are stored in column order.
4. **Does `build.rs` match `builder.py` everywhere?** I compared awkward values under two settings, not every combination.
5. **Is the reader strict enough?** It accepts version 0.1 only and refuses unknown `required_features`.
6. **Is it needed at all?** If deepgraph's charts will mostly run in a browser, this may be the wrong thing to build next.

## 8. Other open work

Changed since the first handoff:

- **Light file:** you removed it from the engine (`9a659c4`). ArrowTiles still has `scripts/build_light.py`, `docs/LIGHT.md`, `tests/test_light.py` and two lines in `AGENTS.md`. The owner wants one file only, so I suggest removing them, if the owner agrees.
- **Your fixes in `c94b252`:** I have not retested them. That commit also replaced the radial velocity reference picture, so compare the new one with the old.
- **Averaged maps at full sky** use only the brightest 1,650,899 stars. The temperature map reads about 990 K too hot (addendum in log [`2026-12-23_13`](2026-12-23_13_AUDIT_deepgraph_priority1-engine-split-review.md)). Fixing it needs totals over all stars, stored inside the archive.

Still open from before:

- The corrected star file is not built. The current one has 882,902 repeated rows.
- Star trails and 3D motion are listed in the Gaia app as not available yet. The owner's rule is that no view is dropped.
- No DR3 or DR4 download is approved.
- `docs/SPEC.md` still requires `layers`, meaning separate files, in v0.2. That conflicts with the one-file rule.
- The Facets successor is at the research stage (log [`2026-12-24_01`](2026-12-24_01_RESEARCH_all_duckdb-extensions-for-deepgraph-and-facets.md)).

## 9. How to run the proof

The Rust code compiles to one extension file. Run these from the proof folder, in Git Bash. Tests that load the extension use deepgraph's Python, which has DuckDB 2.0.1.

```bash
export PYTHONUTF8=1
PY=../../deepgraph-arrowtiles-sandbox/.venv/Scripts/python.exe
sh make_extension.sh                 # compile
$PY read_check.py values             # every value, four archives
$PY read_check.py queries            # boxes, joins, views, prepared queries
$PY read_check.py errors             # damaged and wrong files
$PY read_source.py                   # against the original LMSys file
$PY read_speed.py                    # against Parquet
$PY read_gaia.py boxes               # sky boxes in the full Gaia archive
```

- `README.md` in that folder has the full results and explains the other scripts.
- `port_engine.py` copies the engine from ArrowTiles and removes its Python parts. Run it again if `arrowtiles-engine` changes.
- **Permission needed.** `AGENTS.md` forbids loading unsigned extensions. The owner allowed one exception, for Claude's tests: our own file only, in a separate test session. Ask the owner before you run these.

## 10. Rules that still apply

- No `git push`, `npm publish`, `maturin publish` or `twine upload` without the owner's explicit instruction.
- Never read or copy code from `deepscatter`, `deepscatter-source`, `Quadfeather` or `gaia-deepscatter-study`.
- The same input must always build the same bytes.
- One file per dataset. Real data only. No display choices stored in the data.
- Test weak points before building. For Gaia, always check zooms into Andromeda, Triangulum, both Magellanic Clouds and star clusters.
- Keep answers to the owner short and plain. When the owner asks a question, answer it before starting work.
- Do not raise licensing before the build is finished.
