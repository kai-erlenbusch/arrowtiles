---
log_id: 2026-12-25_12
date: 2026-12-25
type: AUDIT
status: draft
scope: [deepgraph]
source_artifact: priority2_1_polish_and_disc_budget_walkthrough.md
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Review of Antigravity's Priority 2.1

I read the eight commits after `0efddc7` (up to `dce54ae`, branch `engine-app-split`) and ran them on a separate copy, next to the old version. Nothing in the deepgraph repository was changed.

**Verdict:** good work. All four fixes and the smaller points do what the brief asked. Two new faults should be fixed before the next piece of work: the dots do not always reach their final size, and group names vanish with some filters.

## What holds up

| Point | What I measured |
| --- | --- |
| Fix 1: hidden points stay hidden after a click | With a filter on, a click used to bring back 129,560 pixels of hidden points. Now 6,727 are drawn in total, close to the 6,668 of my own trial fix |
| Fix 1: clicking on with a row filter | 8 of 8 clicks on faded people moved the focus. 0 of 8 clicks returned a hidden person |
| Fix 2: filters are not lost | 11 of 11 orders are right (was 6 of 11) |
| Fix 3: author network layout | The typical line inside a small group went from 67.7% of the map's width to 0.35%. Overlapping small groups: 396,021 pairs before, none now. Everyone fits in the start view. Picture: `logs/assets/2026-12-25_priority2-1_rings_before_after.png` |
| Fix 4: speed of crowded discs | Antigravity's own test, repeated four times on my copy: about 80 ms per picture without the limit, 21 to 22 ms with it |
| M1: clicking the edge of faded discs | 4 of 5 hit at 80% of the radius (was 0 of 5). The fifth also misses with nothing in focus |
| M2: names follow the group filter | With one group shown, one name is left (was 9) |
| L2: hover lines keep their style | Opacity stays at 0.80 after switching the bridges on and off (was stuck at 0.30) |
| Gaia | 35 of 35 pictures are identical to the old version, pixel for pixel: all four Gaia views, and the three sky views in the averages style too. They include Andromeda, Triangulum, both Magellanic Clouds, Omega Centauri and the bulge |
| Tests | Types pass, 38 of 38 unit tests, 17 Python tests with 1 skipped. Browser tests: 18 of 20 in the full run (see below) |

L1, L3 and L4 I checked by reading only. I did not repeat the two heavy memory tests.

## Fix first

### 1. Dots stop at the wrong size

The size limit eases towards its goal, but only while the view is moving. When the view stops, the easing stops too, wherever it is. So the same view looks different depending on how you got there.

LMSys at zoom 6. The right size is 0.42 of full size:

| How you got there | Size at rest | Pixels that differ from the right picture |
| --- | ---: | ---: |
| Straight there, first time (tiles still loading) | 0.55 | 564,032 |
| Quick mouse wheel | 0.47 | 302,144 |
| Slow mouse wheel | 0.45 | 219,342 |
| One step from zoom 2.4 | 0.45 | 237,287 |
| Straight there, tiles already loaded | 0.42 | 0 |

Zooming out from zoom 40 stopped at 0.45 instead of 0.42. Dragging in from an empty area stopped at 0.57 instead of 0.49. Three seconds later nothing had changed.

Two effects:

- At 0.55, about 70% more pixels are painted than the limit allows, so part of the speed gain is lost.
- The dots change size a little at the next small movement.

Cause: `src/core/TileGpuStore.ts:1182` returns the unfinished size when the view is unchanged, and `src/lib/RenderLoop.ts` does not know that anything is left to do. Antigravity's test checks that the size changes smoothly while moving. It does not check where it ends.

**Tried on the copy:** when the view stops, ease the rest of the way over about 0.3 seconds, and keep drawing until it is done. All of the cases above then end at the right size, and nothing is drawn once it is still.

### 2. Group names vanish with filters on other columns

In the author network, filter to people with 5 or more co-authors. The people are still there, but all 9 group names on screen disappear.

Cause: a group name only carries its group column. The check in `src/core/FilterGpuResources.ts:862` treats a missing column as "does not match". The Mosaic charts send this kind of filter, so this affects any data, not only this network. Filters by row list are fine.

**Tried on the copy:** for group names, skip the filter columns they do not have. All 9 names stay, and filtering to one group still leaves one name. A name can then stay on screen when its whole group is filtered out. Avoiding that would mean checking the group's members.

## Smaller points

- **The library file is nearly at its size limit.** `dist/index.js` is 50 bytes under the 392 KiB limit in `scripts/emit_dts.mjs`. The trial fix adds 905 bytes, so the build stops until the limit is raised or something is trimmed.
- **A fading filter can now become a hiding one.** After `setFilter({unselectedOpacity: 0.1})`, a later `setFilter` without that value hides the rest instead of fading it. This matches the documented default, but it is new behaviour and belongs in the release notes.
- **`setEdges(edges, style)` no longer changes hover and pinned lines.** Only `setEdgeStyle` does. This should also be noted.
- **One test is fragile.** The test of the 11 orders failed once in the full run, then passed four times. The data was right, but it read the picture one frame too early.
- **One test has a fixed port.** `tests/network-aesthetics.spec.ts:2160` uses 5179 instead of the configured one. This caused the second failure on my copy only. With the port corrected it passed four times.

## For the owner to judge by eye

- **Default lines are now grey** instead of bright cyan. I had asked for the owner's yes on this first. I think it is clearly better. Picture: `logs/assets/2026-12-25_priority2-1_default_lines_before_after.png`.
- **Crowded discs are smaller.** Antigravity's before and after pictures show separate dots at the edges, and the clusters keep their colour.

## Suggested order

1. Fix the two faults above. My trial patch is in `logs/assets/2026-12-25_priority2-1_trial_fix.patch`: three files. Types, unit tests and 15 related browser tests pass. The brief is `2026-12-25_13`.
2. Add two checks: the size at rest is the same however you got there, and group names stay with a filter on another column.
3. Then start on smooth view changes (`2026-12-25_11`). Its line numbers come from an older commit and have moved.

## Limits of this review

- The laptop was running on battery, which slows it down. I took no speed measurements of my own. The numbers for fix 4 come from Antigravity's test.
- The trial patch was not run on the full browser suite or on the full Gaia file. It passes the Gaia reference pictures in the test suite.

## Correction

The first version of this log said the new outer rings were cut off in the start view. That was wrong. My test page drew the dots of the plain layout with the lines of the ring layout. With the notebook's own settings, 0 of 16,726 people are outside the start view, in wide and narrow windows, before and after. The network picture had the same mistake and has been replaced.
