---
log_id: 2026-12-30_08
date: 2026-12-30
type: AUDIT
status: completed
scope: [deepgraph, arrowtiles]
---

# Review of `8d28320`: the three Part 3 fixes work, two small corrections before Part 4

Follow-up to `2026-12-30_07`. I ran the commit in my own copy. The deepgraph folder was only read. "Last version" is `b3c379f`, "before Part 3" is `c398932`.

## Short answer

All three faults are fixed. The fixes brought in one new visible fault and one small one. Each needs one changed line, and I tried both changes in a separate copy. With them Part 3 is cleared and Part 4 can start. No further review is needed in between.

## The three fixes

| Fault | Result |
| --- | --- |
| Given settings are ignored | Fixed. 13 settings, coloured by number and by category, given at the start, and by number also given later: each one works in the new look or gives the old look, except `opticalTone` at the start (see below). `size: null` keeps the new look. |
| Switching away and back loses the look | Fixed. 6 ways of switching on LMSys and one on a 0.1 file with its own `opticalTone`: 0 pixels changed. |
| Dark tables | Fixed. Only x and y, one value, `color: null`: light grey on dark, dark grey on white. Also clear on a mid-grey background. |

README and `examples/embed.html` now start without settings that turn the new look off.

## Correct before Part 4

**1. Missing values are now the brightest dots.** In the new look, rows without a value were quiet grey (`0.42, 0.42, 0.46`). They now get the light neutral colour of the dark tables. In a small table with half the values missing, their mean brightness went from 74 to 122, while the coloured dots have 107. On white they became darker in the same way. The report does not mention it.
- Cause: the last `else` in `resolve_pixel_impl`, `src/core/ComputeRasterizer.ts` about line 1584, now calls `eval_neutral_rgb(isLightBg)`.
- Tried: putting the old grey back in this one place. Tables with missing values are then identical to the last version, the dark tables stay fixed. A column with no value at all is mid grey, as before, and clearly visible.

**2. `opticalTone` at the start is ignored.** `create(..., { encoding: { opticalTone: { fluxModel: {} } } })` now opens in the old look, without a message. In the last version it opened in the new look with that tone. The walkthrough says it stays in the new look. Given later, it works.
- Cause: `hasUserModeOverride` in `src/lib/ViewState.ts` counts any `opticalTone`.
- Tried: count only `opticalTone: null`. The picture is then identical to the last version.

All 83 unit tests pass with both changes.

## Nothing else broke

- Type check, type check from outside, builds, 83 of 83 unit tests. Python 17 pass, 1 skipped. Browser tests 40 pass, 1 skipped. The three tests with the 1.35 billion star file pass.
- Six files opened without settings (0.1, no counts, sorted): identical to before Part 3.
- 28 Gaia pictures, all modes: 25 identical, 3 differ by 1 of 255 steps, the same three as last time.
- Random clicks on a slow connection, two tables, 847 moments with a claim: none wrong.
- The demo page follows every change, and has a new choice "(none)" for colour.

## Changes for 0.1 files

These differ from before Part 3, and I think all of them are better. The release notes should name them.

- `color: null` used to draw nothing, now it draws light grey dots.
- One value in the colour column: light grey instead of dark purple.
- `pointShape: 'disc'` with a number column now really draws discs.

## Still open from `2026-12-30_07`, can wait

Dates in the legend, very small numbers in the legend, the legend under the demo panel, the mean view with a narrow range (up to 17 of 255 steps), colour range after restoring a saved view, light lines at tile borders with bigger dots, blocks in evenly spread tables.

## For Part 4

- `tests/arrowtiles-v02.spec.ts` has grown from 6,126 to more than 11,000 lines.
- `dist/index.js` is 106.8 KiB packed, the limit is 110. Splitting files should not add to it.

## Not checked

Speed (the laptop was on battery), other computers and graphics cards.

Picture (local): `logs/assets/2026-12-30_deepgraph_part3_fixes_check.png`.
