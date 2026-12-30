---
log_id: 2026-12-30_06
date: 2026-12-30
type: RESEARCH
status: completed
scope: [siftlabs, deepgraph, arrowtiles]
---

# The PubMed page as a model for SiftLabs charts and stories

The owner asked for thoughts on a conversation with Antigravity about where SiftLabs could go: a library of dot charts, scroll stories, help with messy files, AI, more than 50 million rows, live data. I also went through https://static.nomic.ai/pubmed.html as a reader. No page source was opened, only file addresses and sizes. Nothing was built and nothing here is decided.

## What the page does

Four arrangements of the same 21 million papers: a map, a histogram by abstract length, bars by year, and a second map (TF-IDF). Everything else is colour, filter, zoom, labels and text. The dots fly from one arrangement to the next in about two seconds.

## What it does not do

| Test | Result |
| :-- | :-- |
| First view, fresh page | 37 files, 124 MB |
| One fast scroll through the page | At least 446 MB in 227 files (the browser's list stops there) |
| Second map | No files of its own. Its positions are inside the tiles of the first map |
| Same zoom in both maps | First map fills up, second map stays thin. The tiles are chosen by the first map's squares |
| Search for "CRISPR" | Says itself that it scanned 2.5 of 21 million papers: only what is loaded |
| Fast scrolling | Sections that are skipped do not apply their settings, and later ones wait behind the downloads |
| Labels and paper boxes | One paper's box stayed on screen through all later sections. Labels are cut off or hidden behind the text |

The author search gave an empty picture, but the page was still behind with downloads, so this says nothing.

## What this means for us

1. **Overview of any arrangement is easy, deep zoom is not.** For a large table, zooming into a bar, a histogram or a second map needs either a second arrangement stored in the file, or a program with the full table beside it (DuckDB in SiftLabs). The page has the same gap. The DuckDB way is an idea and has not been tested as a zoom.
2. **Bars, histogram, years and a grid are one calculation:** give each row a cell, then a place in the cell. Scatter plots of two number columns and a second map already work in deepgraph (`xField`, `yField`).
3. **One description per view** (chart, columns, colour, filter, zoom, labels, text) would serve the buttons, the chat, saved views and stories. My proposal.
4. **The hook in deepgraph comes before more charts.** SiftLabs' engine copy is closest to deepgraph `356c214` of 2026-12-28 (1,787 lines differ in seven main files). It misses the picture fixes since then.

## Checked claims

- "50 million is not an engine limit": right. Today's prototype stops at about 20 million rows, not 40 (log `2026-12-30_05`). Graphics memory was 20 to 25 bytes per row, not 12.
- "The exact same multiscale architecture" for zooming into a bar: not right, see point 1.
- Perspective "for 100k to 2M rows": its README does not say so. It names a build for browser data above 4 GB and can work directly on DuckDB.
- "5k to 25k stars": today Facets has 7,326, SandDance 7,172, Embedding Atlas 5,091, Graphic Walker 3,534, cosmos.gl 1,330, deepscatter 1,166 and Perspective 12,264.
- A text column turned into a map "in seconds": doubtful for large tables, not tested.
