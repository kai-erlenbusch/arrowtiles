---
log_id: 2026-12-26_01
date: 2026-12-26
type: RESEARCH
status: draft
scope: [deepgraph, arrowtiles, facets]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Graphic Walker Compared with Facets

https://github.com/Kanaries/graphic-walker, read at `3ce5079` (2026-12-25), version 0.6.0. Very active: large-table support landed the day before this study. Facets facts come from log `2026-12-25_10`. Nothing here is approved work.

## The short answer

1. **They do different jobs.** Graphic Walker builds charts by dragging columns, like Tableau. Facets shows every row as a dot and sorts the dots into groups.
2. **Graphic Walker is weak where deepgraph is strong.** One million dots froze its page for about 21 seconds.
3. **It already explains a group.** Click one bar and it says what is unusual about it. It cannot explain a freely circled clump of dots.
4. **Its Python package is far better known than its web component:** PyGWalker has 16,020 GitHub stars, Graphic Walker 3,529.

## Side by side

| | Facets | Graphic Walker |
| :-- | :-- | :-- |
| Main idea | One dot per row, sorted into groups | Charts built by dragging columns |
| State | Archived | Active |
| Rows | "Tens of thousands" | 10 million for bar charts (their own test), far fewer as separate dots |
| Movement | Dots fly between groupings | None found in the code |
| Column statistics | Its own page, made to compare tables | A small chart above each column |
| Explains a group | No | Yes, for one clicked mark |
| Labelling | No | Paint over dots with a brush |

## Dots on screen (measured)

Their public page, random made-up data with 3 columns, one run each, in the app's Chromium browser on mains power.

| Dots | Time until drawn | Page frozen |
| ---: | ---: | ---: |
| 100,000 | 2.8 s | 2.7 s |
| 1,000,000 | 21.6 s | 21.2 s |

The million-dot chart used about 1.3 GB of page memory, and the dots merged into solid blobs. The published page may not be exactly the commit read here. The likely cause is that Vega, the chart library, handles every dot as its own object.

For tables opened from a file, a result above 5 million cells is refused (README, "Large datasets"). All of LMSys as dots with x, y and colour would be 8.5 million cells.

## How the explaining works

Files under `packages/graphic-walker/src/lib/explain/`. The user clicks one mark, such as a bar. Four checks run:

| Check | Question |
| :-- | :-- |
| `extremeValue.ts` | Do a few extreme rows cause this value? |
| `contributingDim.ts` | Does the mix of another column help predict it? |
| `contributingMeasure.ts` | Does another number column help predict it? |
| `uniqueMark.ts` | How does this group's make-up differ from all the others? |

Their design note (`docs/explain-data-redesign.md`, in Chinese) lists what was wrong with the first version. Useful for our own "circle and ask why" idea:

- It always printed a ranked list, even with nothing to find.
- Groups of two or three rows came out on top, because tiny groups always look extreme.
- It compared a group with a total that included the group itself, which hides the difference.

The new version needs at least 20 rows, compares with all *other* rows, and asks for both a real size of difference and a chance test (p < 0.01).

## What it means for a Facets successor

- **Do not build another chart builder.** This one is good and free to try.
- **Our place is the dots:** millions of them, on a map, moving into groups, each one reachable.
- **"Circle and ask why" is less new than it looked.** Explaining a clicked bar exists. Explaining any clump drawn by hand on a map was not found here.
- **Painting labels is a good idea to borrow.** Theirs stores paint on a 128 x 128 grid, so it marks areas. Ours could mark exact rows.
- **A Python package first looks right.** They also offer a desktop app.
- **Working together is possible in theory:** its charts beside our map, or deepgraph drawing its large scatter plots. Not looked into.

## Not tested

Its explain feature and painting tool were read, not run. PyGWalker was not installed. No LMSys or Gaia data was loaded.
