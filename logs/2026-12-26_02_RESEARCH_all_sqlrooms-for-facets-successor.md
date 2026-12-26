---
log_id: 2026-12-26_02
date: 2026-12-26
type: RESEARCH
status: draft
scope: [deepgraph, arrowtiles, facets]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Building the Facets Successor around SQLRooms

https://github.com/sqlrooms/sqlrooms, read at `482d4ad` (2026-12-22), version 0.29.0. It is a kit of React parts for data apps that run on DuckDB. Nothing here is approved work.

## The short answer

It is a sensible idea for the **app**, and wrong for the **engine**. SQLRooms would supply the room around the picture: opening files, asking DuckDB, side charts, panels, an AI chat. deepgraph would supply the picture and must not depend on SQLRooms or React.

## What it already has that we would otherwise build

| We need | SQLRooms has |
| :-- | :-- |
| Open a table from Python in the browser | `uvx sqlrooms ./my.db`, then drop in CSV, JSON, Parquet or DuckDB files |
| Our own screen on that Python server | `--ui <folder>` serves a custom page |
| True counts from the whole table | DuckDB on the computer or in the page, through the same calls |
| Charts that filter each other | `@sqlrooms/mosaic`, the same system deepgraph already joins (`deepgraph/mosaic`) |
| An engine wrapped as one part | `@sqlrooms/cosmos` wraps cosmos.gl in about 790 lines. A deepgraph part could follow the same shape |
| Plain-language questions | `@sqlrooms/ai` |

## What it does not have

- **Many dots.** Its Mosaic charts refuse more than 10,000 points by default (`chart-runtime.ts`). Its example dot map loads every row of a 1% sample into the page and has no tiles.
- **Dots moving into groups.** Not found.
- **`.arrowtiles`.** Its Python server has no route for them. We would add one, or serve the file beside it as `pydeepgraph` does.

## Tested

| Question | Result |
| :-- | :-- |
| It needs DuckDB 2.0. Does our builder work there? | Yes. All 2,835,490 LMSys rows: the file is byte for byte the same with DuckDB 1.5.3 and 2.0.1 |
| It uses Mosaic 0.21, deepgraph is developed on 0.35. Do they join? | Yes, with one gap. A simple range filter goes through DuckDB instead of the graphics card |

The second test ran deepgraph's own `brush-mosaic.spec.ts` at `a390bdb` on two copies. With Mosaic 0.35.1 it passes. With 0.21.1 everything passes up to the fast-filter check, where it expected `gpu` and got `sql`, so the checks after that did not run. The DuckDB query it sent was the right one. Cause: in 0.21 `clauseInterval` does not list its column in `fields`, and `tryCompileGpuFilter` in `src/mosaic.ts` needs it. Either deepgraph reads the column from the filter's condition, or SQLRooms moves to a newer Mosaic. Not fixed here.

## What the owner's own projects show

From other projects: three apps use SQLRooms broadly. A fourth tried it and kept only small pieces.

- The Hub replaced its table list with 145 lines of its own: the original had an accessibility fault, and that page shrank from 1,813 KB to 595 KB.
- DuckDB inside the page cost 5.98 MB of download and 1.3 s to start.
- Infrastructure carries four stand-in files and a 278-line script that checks for changes in SQLRooms.

So it works, but it is large, still before version 1.0, and needs care at every update.

## A way to use it without being tied to it

1. **deepgraph** gains the grouped layout. No React, no SQLRooms.
2. **A small wrapper** makes deepgraph one SQLRooms part, like `@sqlrooms/cosmos`.
3. **The app** is a SQLRooms room with that part in the middle, started from Python.

If SQLRooms disappoints, only step 3 is lost.

## Not tested

deepgraph has not been run inside a SQLRooms app. The Python package was read, not installed.
