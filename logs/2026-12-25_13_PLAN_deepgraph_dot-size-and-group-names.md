---
log_id: 2026-12-25_13
date: 2026-12-25
type: PLAN
status: pending-approval
scope: [deepgraph]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Brief for Antigravity: Two Small Fixes After Priority 2.1

**Goal:** the same view always shows the same dot size, and group names stay on screen when a filter uses another column.

- **Where:** the deepgraph repo, branch `engine-app-split`. Line numbers are from commit `dce54ae`.
- **When:** before the smooth view changes (`2026-12-25_11`), because both change `TileGpuStore.ts`.
- **Background:** the review of Priority 2.1, `2026-12-25_12`.
- **Trial code:** `logs/assets/2026-12-25_priority2-1_trial_fix.patch` in the ArrowTiles repo. It changes three files and fits `dce54ae`. It shows what worked. Use it or write your own version.

Two commits, one per fix.

## Fix 1: dots stop at the wrong size

### The problem

The size limit eases towards its goal only while the view is moving. When the view stops, `resolveDiscScaleFactor` finds the same state as before and returns the unfinished size (`src/core/TileGpuStore.ts:1182`). The render loop also goes to sleep, because `needsFrame` (`src/lib/RenderLoop.ts:136`) does not know that anything is left to do.

LMSys sample at zoom 6, reached in different ways:

| How the view was reached | Size at rest today | Right size | With the trial fix |
| --- | ---: | ---: | ---: |
| Straight there, first time (tiles still loading) | 0.55 | 0.42 | 0.42 |
| Quick mouse wheel | 0.47 | 0.42 | 0.42 |
| Slow mouse wheel | 0.45 | 0.42 | 0.42 |
| One step from zoom 2.4 | 0.45 | 0.42 | 0.42 |
| Zoom out from 40 | 0.45 | 0.42 | 0.42 |
| Drag in from an empty area | 0.57 | 0.49 | 0.49 |

### The change

1. Add a check to `TileGpuStore`: "has the size reached its goal?" (`currentDiscScaleFactor` against `lastTargetDiscScaleFactor`).
2. When the view is unchanged but the size is not there yet, ease the rest of the way. Base this on time, not on the number of frames, so it looks the same on fast and slow computers. The trial takes about 0.3 seconds. End exactly on the goal.
3. In `needsFrame`, keep drawing until the goal is reached, then stop.

The easing during movement stays as it is.

### How to check it

The current test (`tests/network-aesthetics.spec.ts:2123`) draws frames by hand and only looks at how smoothly the size changes. It cannot see this fault. The new test must use the real render loop and the real mouse wheel.

- Reach the same view by a jump, a quick wheel, a slow wheel, zooming out and dragging. After it comes to rest, the size equals its goal every time.
- Include one jump while tiles are still loading. That was the worst case.
- Once at rest, nothing is drawn for 3 seconds.

## Fix 2: group names vanish with filters on other columns

### The problem

Filter the author network to people with 5 or more co-authors: `setFilter({ ranges: { degree: [5, 500] } })`. The people stay, but all 9 group names on screen disappear.

A group name carries only its group column. `evaluateNonGeoByGetter` (`src/core/FilterGpuResources.ts:862`) treats a missing column as "does not match". The Mosaic charts send this kind of filter, so it affects any data with group names.

### The change

In `matchesUserFilter` (`src/core/LabelOverlay.ts:900`), for group names only, leave out the filter columns the name has no value for. Names of single people keep today's rule.

Change it there, not in `evaluateNonGeoByGetter`, which other parts use too.

One limit: if a filter hides every member of a group, its name can stay on screen. That is acceptable for now. Avoiding it would mean counting the visible members of each group.

### How to check it

| Filter on the author network | Group names on screen today | Should be |
| --- | ---: | ---: |
| None | 9 | 9 |
| `degree` from 5 to 500 | 0 | 9 |
| The same people as a row list | 9 | 9 |
| One group | 1 | 1 |

## The size limit of the library file

`dist/index.js` is 401,358 bytes, 50 bytes under the limit of 392 KiB in `scripts/emit_dts.mjs:150`. The trial fix adds 905 bytes, so `npm run build:lib` stops with an error.

Compressed, which is what people download, it grows by only 237 bytes and stays under its own limit.

I suggest raising the first limit to 394 KiB and leaving the compressed limit alone. Trimming about 900 bytes elsewhere is just as good. Say in the write-up which one you chose.

## Small things to take along

- **Release notes, two behaviour changes from Priority 2.1:**
  - After `setFilter({ unselectedOpacity: 0.1 })`, a later `setFilter` without that value hides the rest instead of fading it.
  - `setEdges(edges, style)` no longer changes hover and pinned lines. `setEdgeStyle` still does.
- **The test of the 11 orders** (`tests/network-aesthetics.spec.ts:1690`) failed once in five runs for me. The data was right, but it read the picture one frame too early. Wait until the new picture is drawn instead of waiting for two frames.
- **The fixed port** in `tests/network-aesthetics.spec.ts:2160`: take the address from the Playwright settings.

## Must not change

- The Gaia and LMSys reference pictures.
- The speed of crowded views. Your own test for fix 4 should give about the same numbers as before.
- The rule that nothing is drawn while nothing moves.

## What I tested

On a separate copy, on the Intel graphics:

- Types and 38 of 38 unit tests pass.
- 15 of 15 browser tests pass in the five test files that touch this: network, idle drawing, reference pictures, clicking and brushing.
- Not run with the trial fix: the other browser tests, the heavy memory tests and the full Gaia file. Please run these.
