---
log_id: 2026-12-25_08
date: 2026-12-25
type: AUDIT
status: draft
scope: [deepgraph]
source_artifact: priority2_independent_deep_review.md
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Checking Antigravity's Own Review of Priority 2

I checked Antigravity's points against commit `0efddc7`, in the code and in the running app on the author network. No code was changed. This adds to the review (`2026-12-25_06`) and the brief (`2026-12-25_07`).

## Points I tested

| Point | Result |
| --- | --- |
| M1: the edge of a large faded disc cannot be clicked | **True.** With another person in focus, a click at 80% of the disc's radius missed on 5 of 5 large discs. With no focus, 4 of the 5 were hit |
| M2: labels ignore filters | **True.** With one group shown, 9 group labels stayed on screen. Picture: `logs/assets/2026-12-25_priority2_labels_ignore_filter.png` |
| M3: a shared counter loses filters | **True, but its fix is not enough** (see below) |
| M4: hidden points come back on click | **True.** Same as fix 1 in the brief. It happens with category filters too, not only row filters |
| L2: the bridges checkbox leaves hover lines dim | **True.** Opacity stays at 0.30 instead of 0.80, and the animation stays off |

## Points I confirmed by reading only

- **L1:** a neighbour's label takes the line's colour before the person's own (`src/core/LabelOverlay.ts:676`).
- **L3:** extra table columns are dropped by `set_labels` in Python (`python/pydeepgraph/widget.py:246`).
- **L4:** if loading the lines for a second person fails, the first person's focus stays on.
- **L5:** the "will be removed in v0.2.0" message and the repeated `.gitignore` lines are there.

## Two corrections

**M3: separate counters alone do not fix the lost filter.** I ran the same 11 orders as in the brief:

| Version | Right |
| --- | ---: |
| Today | 6 of 11 |
| Separate counters only | 9 of 11 |
| Separate counters and one queue (brief, fix 2) | 11 of 11 |

With counters only, two orders still show all 16,726 points: "set filter, clear focus" (should be 500) and "set focus, remove filter" (should be 3). `pointMaskApplySeq` in `ViewerLayer.ts` still drops the complete answer.

**L5, the Mosaic speed-up:** Mosaic also needs a `range` for each linear scale, not only a `domain`. Without it, `binInterval` in `PreAggregator.ts` returns nothing and there is no speed-up. This is not a Priority 2 item and should be measured before it is added.

## What it does not mention

- Large discs are slow on the Intel graphics (brief, fix 4).
- The atlas layout is a tangle (brief, fix 3).
- "24 Research Communities" are computed groups.
- Default lines are bright cyan and hide the network.

So "ready for a fast polish commit" is too early.

## Change to the brief

For fix 1, step 3, Antigravity's idea of a separate mask for the filter and the focus is better than my shortcut. Points outside the focus would fade instead of disappearing, and a faded person could still be clicked while a row filter is on. The step should be replaced by that. The checks stay the same, plus one: with a row filter on, click a person, then click a faded one, and the focus moves.

## Suggested order

1. The four fixes in the brief, with the change above.
2. M1 and M2.
3. L1 to L4.
4. The documentation part of L5.
