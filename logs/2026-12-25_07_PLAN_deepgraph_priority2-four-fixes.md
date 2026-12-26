---
log_id: 2026-12-25_07
date: 2026-12-25
type: PLAN
status: pending-approval
scope: [deepgraph]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Brief for Antigravity: Four Fixes to Finish Priority 2

**Goal:** hidden points stay hidden, no filter is lost, the atlas layout is readable, and large discs stay fast.

- **Where:** the deepgraph repo, branch `engine-app-split`. Line numbers are from commit `0efddc7`.
- **Background:** the review, `2026-12-25_06`.
- **How this was tested:** I tried every fix on a separate copy, on the Intel graphics unless stated. Nothing in the repo was changed.
- **Trial code:** `logs/assets/2026-12-25_priority2_trial_fixes/` in the ArrowTiles repo. It shows what worked. It is not finished code, so write your own version.

Make one commit for each fix, in this order.

## Fix 1: hidden points must stay hidden after a click

**Problem.** The filter and the click focus share one opacity (`src/core/FilterGpuResources.ts:1446`). When a click sets the focus opacity to 0.12, points hidden by the filter come back at 0.12 too. This happens with category filters and with `setFilteredRowIds`.

**Change.** Keep two opacities in the filter uniforms: one for points the filter rejects, one for points outside the focus. `styleParams.y` is free for the first.

1. **Points** (`src/core/ComputeRasterizer.ts:887`): in the pass that draws faded points, skip a point if the filter rejects it and the filter's opacity is 0.
2. **Lines** (`src/core/EdgeOverlay.ts:829`): use the filter's opacity, not the focus opacity.
3. **Row filters:** the worker merges the row filter and the focus into one mask, so the shader cannot tell which of them rejected a point. While both are on, use a faded opacity of 0. Points outside the focus then disappear instead of fading. A second mask would keep them faded, but that is a larger change and not needed now.
4. **A filter with its own `unselectedOpacity` above 0** must look exactly as it does today.

**Result of the trial**, in drawn pixels on the author network:

| Case | Before the click | After, today | After, trial |
| --- | ---: | ---: | ---: |
| Category filter | 21,348 | 129,560 | 6,668 |
| Row filter | 18,693 | 129,537 | 1,891 |
| No filter | 146,531 | 129,595 | same picture as today |
| Filter with `unselectedOpacity: 0.1` | 127,239 | 126,636 | same picture as today |

Picture: `logs/assets/2026-12-25_priority2_fixes_filter.png`, top row.

## Fix 2: a filter must never be lost

**Problem.** `setRowIdFilter` and `setEgoRowIdFilter` (`src/PMTilesClient.ts:562` and `:737`) share the counter `rowIdFilterGen`. If both are called in the same instant, the later one cancels the earlier one before it reaches the workers.

**Change.**

1. Give each function its own counter.
2. Run the two functions one after the other through a single queue. The last answer then always contains both filters.
3. Skip a queued call only if a newer call of the same kind has replaced it.
4. Line 439 and line 1467 also raise the shared counter. They must raise both.

Do not stop after step 1. `ViewerLayer.ts` also drops an answer when a newer call of either kind exists (`pointMaskApplySeq`), so the queue is what makes the last answer complete.

**Result of the trial.** I tried 11 orders of setting and clearing both filters. Today 5 give the wrong points. With the queue, all 11 are right. The wrong ones today:

| Calls made at the same time | Should show | Shows today |
| --- | ---: | ---: |
| Set filter, clear focus | 500 | 16,726 |
| Set filter, set focus, then clear focus | 500 | 16,726 |
| Set filter, set focus | 2 | 3 |
| Set focus, set filter | 2 | 500 |
| Set focus, remove filter | 3 | 16,726 |

## Fix 3: the atlas layout

**Problem.** `python/examples/marimo_research_network.py:463` places the 2,865 people in small groups one at a time, turning 137.5° each time. Co-authors land on opposite sides, and their lines cover the map.

**Change.**

1. Place each connected group on the ring as one piece, and keep the positions its members have relative to each other in the first layout. There are 1,187 groups; the largest has 16 people.
2. Leave room for each group's size, so that no two groups overlap. I filled one ring, then started the next. Turning 137.5° per group looked neater but made 38 to 120 groups touch.
3. Change the version text in `cache_tag` (line 257). Otherwise the notebook keeps loading the old layout from its cache.
4. Rename "24 Research Communities" (lines 847 and 851) to "24 computed groups". Add one line on the page saying that the groups are calculated from who wrote papers together, and are not official research fields.

**Result of the trial.** The middle length of a small-group line falls from 67.6% to 0.4% of the map's width. Their share of all line length falls from 50% to 1%. My version makes five thin rings; a neater arrangement is welcome if groups stay whole and do not overlap.

Picture: `logs/assets/2026-12-25_priority2_fixes_lines_and_atlas.png`, bottom row.

## Fix 4: a limit on disc drawing

**Problem.** The time for a frame follows the number of pixels the discs paint, about 3 ms for each million on the Intel graphics. The 20-pixel cap limits one disc, not the total.

**Change.** Before each frame, estimate the pixels the discs will paint. If the total is over a limit, shrink all discs by the same factor, so that large ones stay larger than small ones.

1. Keep a sample of up to 256 rows per tile on the CPU (position and size). Use it to estimate the disc area inside the view.
2. Use the same factor in all three places that work out disc size: `ComputeRasterizer.ts:1984`, `HighlightOverlay.ts:489` and `PickingLayer.ts:863`. Otherwise the ring and the clickable area no longer match the disc.
3. Start with a limit of 12 million screen pixels, and let an app change it or turn it off.
4. Do not count rows that a filter hides. My trial does not handle this.
5. Change the factor smoothly. In my trial it moved from 0.37 to 0.59 while panning 60% of the screen, and went up and down while zooming. Without smoothing, discs may seem to pulse.
6. Recalculate only when the camera, tiles, sizes or filter change. The estimate took about 1 ms.

Discs only. Soft points and every Gaia view must stay exactly as they are.

**Result of the trial**, LMSys sample file, zoom 6, sizes 2.2 to 16, 1200 × 800:

| Limit | Disc size | Intel | NVIDIA |
| --- | ---: | ---: | ---: |
| None (45 million painted) | 100% | 142 ms | 38 ms |
| 25 million | 69% | 82 ms | not measured |
| 20 million | 60% | not measured | 19 ms |
| 15 million | 49% | 47 ms | not measured |
| 10 million | 37% | 30 ms | 8 ms |

Three other views stay under 12 million, so they would not change: zoom 1 (6.7 million), zoom 30 (3.4 million), and default sizes at zoom 6 (10.7 million). On a high-density screen each disc covers more pixels, so the limit is reached sooner.

Picture: `logs/assets/2026-12-25_priority2_fixes_disc_limit.png`. This fix changes how a crowded map looks, so show the owner before and after pictures before keeping it.

## Optional: calmer default lines

Only if the owner says yes. With default settings, lines are bright cyan and hide the network (`src/core/EdgeOverlay.ts:206`). In the trial I used grey (`0x8a94a6`) at 0.4 opacity, and faded the fixed lines from full strength at 40 pixels long to 15% at 240 pixels. The groups became visible. Lines from a click must not fade.

My version fades every fixed line, also when an app sets its own style. That broke two tests that check line brightness (`tests/ego-edges.spec.ts:248` and `tests/network-aesthetics.spec.ts:1124`). Make the fading a style option that an app can turn off, and do not change those tests to make them pass.

Picture: `logs/assets/2026-12-25_priority2_fixes_lines_and_atlas.png`, top row.

## Done when

| Check | Pass |
| --- | --- |
| Category filter, then click, then clear | No hidden point or line appears; after clearing, the picture matches the one before the click |
| The same with `setFilteredRowIds` | The same |
| Click with no filter, and with `unselectedOpacity: 0.1` | Pictures match today's exactly |
| Set and clear both filters in the 11 orders | The right rows every time, and the reported state agrees |
| Atlas layout | No small group is split, no two groups overlap, middle line length under 1% of the map |
| LMSys sample file, zoom 6, sizes 2.2 to 16, on Intel | Under 40 ms per frame |
| Pan and zoom slowly in that view | Disc sizes change smoothly |
| Hover and click a shrunken disc | The ring fits, and the clicked point is the one under the cursor |
| Gaia: full sky, Andromeda, Triangulum, both Magellanic Clouds, Omega Centauri, the bulge, in every view | Pictures match today's exactly |

Add tests to the suite for fixes 1, 2 and 4. Use a crowded view for fix 4, not three points.

Then run the usual checks: `npm run typecheck`, `npm run test:unit`, `npm run test:e2e`, `npm run test:e2e:heavy`, and the Python tests.

On my copy with fixes 1, 2 and 4, the type check, all 34 unit tests and the 10 browser tests I ran pass. I did not run the `library-embed`, `marimo-anywidget` and heavy memory tests there. Fix 3 was tested on its own, outside the notebook.

## Not in this job

- **Overlapping discs that blend their colours.** This needs its own trial first.
- **A second mask for row filters** (fix 1, step 3).
- **Keeping columns across view switches** (`2026-12-25_05`). A separate brief.

## If something does not fit

If the code does not match this brief, or a check fails for a reason not listed here, stop and say so before working around it. Do not push or publish. When it is done, report the numbers for each check, so that they can be measured again independently.
