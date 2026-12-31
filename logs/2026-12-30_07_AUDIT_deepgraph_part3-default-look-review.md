---
log_id: 2026-12-30_07
date: 2026-12-30
type: AUDIT
status: completed
scope: [deepgraph, arrowtiles]
---

# Review of `b3c379f`: Part 3 works, three fixes before Part 4

Part 3 of the plan `2026-12-29_03`, with the five colour range points of `2026-12-30_04`. I ran the commit in my own copy, plugged in. The deepgraph folder was only read. "Before" is `c398932`.

## Short answer

The stop broke nothing. The new default look and the 1% to 99% colour range work. Three things should be fixed before Part 4, because the new look is now what everybody gets:

1. Settings the user gives are ignored without a word.
2. Switching the look away and back loses it, also on old 0.1 files.
3. Tables without a useful number column are drawn dark purple on black.

## What the stop left behind

The commit was finished at 15:59 and the pictures at 16:03. The folder is clean, no lock files, no test programs left running. From then until about 18:00 the agent was turning pictures into text for a preview. Nothing in the project depends on that step.

## Tests in my copy

Type check, type check from outside, build and 82 of 82 unit tests pass. Python 17 pass, 1 skipped. Browser tests 39 pass, 1 skipped. The three tests with the 1.35 billion star file pass. `dist/index.js` has 366,557 bytes, as reported.

## Colour range

23 number columns against DuckDB: long tails, one extreme value at either end, half missing, 99.5% zeros, one value, negative, very small, IDs above 9 quadrillion, dates, decimals.

| Column | Drawn | True 1% and 99% | Smallest and largest |
| --- | --- | --- | --- |
| LMSys tokens | 1 to 608 | 1 to 606 | 1 to 8,113 |
| LMSys turns | 1 to 48 | 1 to 45 | 1 to 215 |
| Shop revenue | 0.49 to 862 | 0.49 to 832 | 0.01 to 97,805 |
| Long tail | 0.48 to 829 | 0.48 to 827 | 0.01 to 13,965 |
| One value of 10 million | 101.3 to 118.2 | 101.3 to 118.1 | 98 to 10,000,000 |
| 99.5% zeros | 0 to 500 (falls back) | 0 to 0 | 0 to 500 |

- It stays the same while zooming, panning and filtering.
- Changing the column on a slow connection (150 ms per request) never showed the wrong range, neither at home nor deep in the map.
- With refused downloads the range was right once the server came back.
- First dots appear about as fast as before on a slow connection (812 against 863 ms, 729 against 748 ms, one run each).

## Default look

- 14 tables with counts in random order start in the new look. 5 others (0.1 files, no counts, sorted by a column) are identical, 0 pixels changed.
- 28 Gaia pictures: 25 identical, 3 differ by 1 of 255 steps.
- Random clicks on a slow connection, three tables, 1,057 moments with a claim: every `exact` was right. One estimate under a filter was 8.5% above the finished picture, which is what an estimate may do.
- Restoring a saved view gives the same picture, 0 pixels changed.
- `fallbackImage` works without WebGPU, without a graphics adapter and without a device. It is removed when WebGPU works again.

**Speed.** Graphics card time per frame, best values in ms, old and new default in turns, two rounds:

| LMSys | Coloured by tokens, before | now | Coloured by topic, before | now |
| --- | --- | --- | --- | --- |
| Whole map | 5.4 | 7.4 | 2.8 | 8.2 |
| 3.6x | 7.1 | 9.5 | 3.8 | 10.7 |
| 8x (2.2 million dots) | 12.9 | 15.7 | 7.5 | 17.2 |

So the default costs 1.2 to 3 times as much as the old one. It stays well below 40 ms.

## Fix before Part 4

**1. Given settings are ignored.** In the new look `pointShape: 'disc'` does nothing (the picture is the same as without it) and `pointOpacity: 0.05` changes at most 1 to 3 of 255 steps. No message says so. The network example in `python/README.md` uses `point_shape="disc"`. The other way round, `size: null` turns the new look off although the new look has no size either.
My plan named only `pipeline`, `aggregation` and `size`, so this gap comes from the plan. Proposal: `pointShape: 'disc'`, `pointOpacity` and `smoothingKernel` also keep the old look, `size: null` does not. I did not test `smoothingKernel`.

**2. Switching away loses the look.** `applyEncoding` in `src/lib/ViewState.ts` now deletes `opticalTone` when the view goes from `optical` to `cartesian`.
- New default, then `{pipeline: 'cartesian'}`, then `{pipeline: 'optical'}`: the view comes back in the older optical look, with smallest to largest and `loaded_only`.
- A 0.1 file with its own `opticalTone`: the setting is gone after the same two steps, 69,276 pixels change by up to 135 steps. `c398932` kept it. So "0.1 unchanged" is not true on this path.
Proposal: keep the setting and use it again when the view returns.

**3. Dark tables.** With only x and y, with one single value in the colour column, or with `color: null`, every dot gets the lowest viridis colour, dark purple on nearly black. `exposure: 3` does not help. A table of 300 small towns with a constant column is practically black. Before it was purple too, but the cells were larger. Proposal: one light neutral colour in these cases, dark on a white background.

## Smaller points

- **First example.** README and `examples/embed.html` set `aggregation: 'points'`, so everybody who copies them gets the old look. README also stops before `create()` without WebGPU, so `fallbackImage` never shows there.
- **Legend.** Dates appear as `1577851200000 or less`. Very small numbers appear as `0`, without "and more". In the demo at 1280 x 800 the legend lies under the settings panel.
- **Mean view.** The limit for clipped values went from 32 to 128 times the colour range. With a narrow range set by hand, pictures change by up to 17 of 255 steps, also on 0.1 files. The report does not mention it. I have not checked which one is closer to the truth.
- **Restored views.** After restoring a saved view, a new colour column gets smallest to largest (1 to 215) instead of 1% to 99% (1 to 48). This matters for saved views and stories in SiftLabs, for example with a value `'auto'`.
- **Older faults, now more visible.** From dot size 2 thin light lines show at the tile borders. Evenly spread tables show blocks, because tiles hold different numbers of rows per area.
- **Our side.** `arrowtiles build` proposes the first number column for colour. In the shops table that is the sale ID, which shows nothing useful.

## Done when (my proposals)

- Each setting in `docs/API.md` section 3 either works in the default look or keeps the old look, with a test for each.
- Away and back gives the same picture, on 0.1 and 0.2.
- A table with only x and y is clearly visible without settings, on dark and on white.
- The first README example shows the new look.

## Not checked

Other computers and graphics cards, `mean_field` accuracy (Antigravity measured 1.57 of 255 steps), marimo beyond the existing tests.

Picture (local): `logs/assets/2026-12-30_deepgraph_part3_check.png`.
