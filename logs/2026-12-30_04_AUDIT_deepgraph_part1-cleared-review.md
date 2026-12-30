---
log_id: 2026-12-30_04
date: 2026-12-30
type: AUDIT
status: completed
scope: [deepgraph, arrowtiles]
---

# Review of `c398932`: Part 1 is cleared, Part 3 can start

Follow-up to `2026-12-30_01` (review of `0ec17e7`) and Part 1 of the plan `2026-12-29_03`. I ran the commit in my own copy, plugged in. The deepgraph folder was only read.

## Short answer

Yes. `getDensityInfo()` now tells the truth in every case I tried, the pictures are unchanged, and the open checks (speed, memory, marimo) are done. Part 3 can start. For the 99% colour range there are five points to observe, see below.

## `getDensityInfo()`

| Case | Before | Now |
| --- | --- | --- |
| Counts refused by the server (four views) | `exact` or `estimate` | `area_failed`, with an event |
| Counts still loading, 250 ms per request | `exact` for about 0.9 s too early | `area_loading` until the counts are on screen |
| Server comes back | not checked | `exact` again after 15 s, without a click |
| Server stays down for 45 s | not checked | one event, no flicker |
| 3,000 rows, all loaded | `loaded_only` | `all_rows_loaded`, also with a filter, other axes, dot size and points view |
| 24,000 rows in 133 tiles, some tiles refused | not checked | `loaded_only` with 20,952 rows, `all_rows_loaded` only once all 24,000 are there |

**Random test.** 77 random chains of zooming, filters, sizes and colours on two tables, on a slow connection (120 ms per request), a third of them with every second count piece refused. In 1,776 moments it claimed `exact` or `estimate`. I compared the light on screen at that moment with the finished picture. One moment was off: the first frame, 28 ms after an action. The last event always matched the state.

The same test on `0ec17e7` finds the old fault: 6 wrong moments in 449, up to 245 ms after the action.

On a very small table (24,000 rows) the light differed by 5.4% between two states that both count as exact. That is the edge of the zoomed view, not a wrong claim.

Asking costs 0.002 to 0.008 ms.

## Pictures

- 67 pictures of ordinary tables: all identical to `0ec17e7`.
- 28 Gaia views: 26 identical, Carina and the Large Magellanic Cloud differ by 1 of 255 steps.

## Speed

Graphics card time per frame, 960 x 600, versions in turns, three rounds. Best / middle value in ms:

| View | Dots | `2130c30` | `b9434ff` | `0ec17e7` | `c398932` |
| --- | --- | --- | --- | --- | --- |
| LMSys, whole map | 458,389 | 7.3 / 9.3 | 8.3 / 10.4 | 8.6 / 11.3 | 8.1 / 10.1 |
| LMSys, 3.6x | 1,001,796 | 9.3 / 11.4 | 10.8 / 13.0 | 11.6 / 13.6 | 11.4 / 13.1 |
| LMSys, 8x | 2,204,555 | 15.0 / 17.4 | 17.0 / 19.5 | 17.5 / 21.0 | 17.3 / 20.4 |

So it is as fast as the two versions before, and 9 to 23% slower than `2130c30`, which had the wrong colours. This agrees with Antigravity's table in direction. At 2.2 million dots there is still room up to 40 ms.

Their speed limit for Omega Centauri (40 ms) passes in my copy too. The 47 ms of my last review came from the empty battery.

## Tests in my copy

Type check, 80 of 80 unit tests, 17 Python tests (1 skipped), all 38 browser tests including marimo, and the 3 memory tests on the full Gaia file. The click test failed once while two test runs shared the graphics chip; alone it passed 3 of 3 times, as last time. Package: 344.5 KiB, 102.3 KiB compressed.

## Part 3: the 99% colour range

It is worth doing. LMSys tokens run from 1 to 8,113, but 99% of the rows have at most 606. The average then sits at 20% of the colour scale instead of 1.5%. Picture (local): `logs/assets/2026-12-30_colour_range_99_percent.png`.

**The file does not need to change.** The top tile holds up to 25,000 random rows, and that is enough:

| Column | True 99% value | From 25,000 random rows, five draws |
| --- | --- | --- |
| LMSys tokens | 606 | 600 to 622 |
| LMSys turns | 45 | 45 to 46 |
| Shop revenue | 832 | 803 to 835 |

What to observe:

1. **Only for files in random order.** In files sorted by a column (Gaia by brightness) the top tile is not a fair sample. There keep smallest to largest, or what the preset says.
2. **Both ends, 1% to 99%.** Otherwise one very low value has the same effect as one very high value.
3. **Columns with mostly one value.** With 99.5% zeros the 99% value is 0 and the range is empty. Then fall back to smallest to largest.
4. **Decide once, from the top tile, and keep it.** The colours must not change while panning or when more rows load. A range set by the user always wins. The legend should show that the end colour means "606 and more".
5. **Stored sums contain the large values in full, single dots are cut off at the end of the range.** In the normal view the colours stay exact (0 to 6 of 255 steps per block). In the smooth view (`sampleGain: false`) they shift: revenue by 4 steps in the middle and 7 at most in 95% of the blocks, although it says `exact`. The view with averages (`mean_field`) also uses the sums; I have not tested it. Keep smallest to largest for these two, or say `estimate`.

I would change the range only where the new look becomes the default, so that today's pictures stay as they are.

**Not solved by this:** very uneven columns, such as scores that are nearly all close to 0. There even 1% to 99% shows one colour. A logarithmic scale would help, but that is a separate matter.

**Done when** (my own proposals): LMSys tokens and shop revenue show their pattern without any setting; the range is within 10% of the DuckDB 1% and 99% values; it does not change during zooming, panning and filtering; the Gaia pictures are unchanged; a column with 99.5% zeros still shows its other values.

## Not checked

Other computers and graphics cards, and the colour range in `mean_field`.
