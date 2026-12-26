---
log_id: 2026-12-25_06
date: 2026-12-25
type: AUDIT
status: draft
scope: [deepgraph]
source_artifact: priority2_network_and_scatter_aesthetics_walkthrough.md
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Review of Priority 2: Network and Scatter Look

Reviewed deepgraph `7403a78..0efddc7` (branch `engine-app-split`): read the engine and Python changes, ran the tests, used both demo pages, and ran extra tests on the Intel graphics. No deepgraph code was changed.

## Verdict

Good work, worth keeping. The focus mode, labels and lines under points are a clear step up, and Gaia is unchanged. Fix the four problems below before calling it finished. None of them needs a redesign.

## What passed

| Check | Result |
|---|---|
| Type check, unit tests | pass, 34 of 34 |
| Python tests, notebook checks | pass, 16 of 16; no complaints |
| Browser tests | 13 of 13, no reference picture changed |
| Heavy graphics-memory test | 2 of 2 (the first run could not start because port 5179 was in use) |
| Gaia before and after, full 1.35-billion-star file | 23 of 23 pictures identical byte for byte |
| Labels against the map in 8 page layouts | 0 px off, map not moved |
| Flicker with discs piled up (1.9 million LMSys rows) | at most 3 of 255 brightness steps, on 129 pixels: not visible |

The Gaia pictures cover the full sky, Andromeda, Triangulum, both Magellanic Clouds, Omega Centauri and the bulge in the three sky views, plus the colour-magnitude diagram at full view and at one zoomed position.

## Problems to fix

### 1. Clicking a point brings hidden points back

With a category filter on, hidden points are not drawn. In focus mode, clicking any visible point brings every hidden point and line back as a faint ghost.

- Test: the author network, only the "Uchida · Cheong" group shown, then click S. Uchida. Drawn pixels went from 21,348 to 129,560.
- Cause: `src/core/FilterGpuResources.ts:1446`. One opacity serves both the filter and the focus. The focus value (0.12) replaces the filter's default of 0.
- It happens when the filter does not set its own `unselectedOpacity`. The author demo sets 0.10, so it does not show there.
- Fix: points removed by the filter should keep the filter's opacity. Only points removed by the focus should use the focus opacity.
- Pictures: `logs/assets/2026-12-25_priority2_filter_before_click.png`, `..._after_click.png`.

### 2. A row filter can be lost

If an app sets a row filter in the same instant as the focus is set or cleared, the filter never reaches the workers. All 16,726 points are drawn instead of 500, while deepgraph still reports a filter as active.

- Cause: `setRowIdFilter` and `setEgoRowIdFilter` in `src/PMTilesClient.ts` share one counter (`rowIdFilterGen`). The second call cancels the first before it is sent.
- It needs both calls at almost the same moment, for example a linked chart reacting to the same click. Filter first, then focus, loses the filter. Focus cleared first, then filter, works.
- Fix: a separate counter for each filter, and a test for both orders.

### 3. Large discs are slow

Intel graphics, 1200 × 800, time for each frame:

| View | Rows | Soft | Disc |
|---|---|---|---|
| LMSys sample file, zoom 1, sizes 2.2 to 16 | 458,389 | 7.3 ms | 23.4 ms |
| LMSys sample file, zoom 6, sizes 1 to 4 | 1,936,184 | 12.5 ms | 29.9 ms |
| LMSys sample file, zoom 6, sizes 2.2 to 16 | 1,936,184 | 17.2 ms | **145.1 ms** |
| LMSys sample file, zoom 30, sizes 2.2 to 16 | 506,124 | 4.6 ms | 15.8 ms |
| Full LMSys file, zoom 6, sizes 2.2 to 16 | 1,717,241 | 7.5 ms | 7.5 ms |

The slow case drew 20 frames in 1.5 seconds. The 20-pixel cap limits one disc, not the total work. The plan review on 24 December measured 157 ms for the same case. A limit on total painted pixels per frame, shrinking discs when it is passed, should fix it; that is not tested. The NVIDIA card was not measured.

### 4. The "Community-Expanded Atlas" layout is a tangle

A brown web of lines covers the map. It comes from 2,865 people in small separate groups. The notebook places them on a ring one person at a time, turning 137.5° each time, so co-authors land on opposite sides. The comment in the code says they stay next to each other.

| Layout | Middle length of a small-group link |
|---|---|
| First layout | 0.7% of the map's width |
| Atlas layout | 67.6% of the map's width |

These 2,975 links make up half of all line length in the atlas. Fix: place each small group on the ring as one piece (`python/examples/marimo_research_network.py`, "Keep connected pairs"). Picture: `logs/assets/2026-12-25_priority2_atlas_tangle.png`.

## The six concerns from the plan review

| Concern | Now |
|---|---|
| Overlapping discs blur | Partly fixed. A covered disc keeps about two thirds of its own colour at its centre, but the overlap still blends, up to an even mix midway. Crowded areas look smeared. The walkthrough's "without muddy 50/50 Venn halos" is too strong |
| Large discs are slow | Not fixed (problem 3) |
| Default lines are bright cyan and long ones do not fade | Not fixed. The demo looks good only because it sets its own style. With default settings the same network is a solid cyan wall |
| Hover ring has a fixed size | Fixed: it now fits the disc |
| Labels land in the wrong place | Fixed |
| No real research fields in the author data | Half fixed. Names and links are real, and groups are named after their two best-connected authors. But "24 Research Communities" are computed by the notebook: 24 is a chosen number, and the starting authors are picked partly by position on the map. The page should say "computed groups" |

Picture: `logs/assets/2026-12-25_priority2_lines_and_overlap.png`.

## Smaller points

- The new flicker test (`tests/network-aesthetics.spec.ts:444`) uses three points, so it does not prove the claim for crowded maps. The overlap test samples only the two disc centres, never the blended middle.
- After clicking F. Dogan (14 co-authors) only two names were shown at that zoom, because the labels hide each other. The table beside the map lists all 14.
- Not part of Priority 2: star trails and 3D motion.

## Suggested order

1. Hidden points coming back, and the lost filter.
2. The atlas layout and the "computed groups" wording.
3. Default line style.
4. A speed limit for large discs, then the overlap look.
