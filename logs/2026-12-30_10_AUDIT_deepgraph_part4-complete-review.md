---
log_id: 2026-12-30_10
date: 2026-12-30
type: AUDIT
status: completed
scope: [deepgraph, arrowtiles]
---

# Review of `fb409f4` to `0176a76`: Part 4 only moved code, but the new light test misses a dark square

Follow-up to `2026-12-30_09`. I ran `0176a76` in my own copy. The deepgraph folder was only read.

## Short answer

Part 4 is cleared: behaviour, pictures and speed are unchanged. One thing should be better before the release: the new light test adds the whole screen up into one number, so a black square of 80 x 80 pixels passes.

## The splits only moved code

| File | Check | Result |
|---|---|---|
| `ComputeRasterizer.ts`, 3,322 to 1,609 lines | Text of all four shaders handed to the graphics card, old and new | Identical (same SHA-256). The other 19 calls to the card are the same too |
| `ViewerLayer.ts`, 3,361 to 2,649 lines | 162 pieces compared | All identical, only `export` and `private` words differ |
| `PMTilesClient.ts`, 4,606 to 2,875 lines | 253 old pieces compared | 237 stay identical apart from `export` and `private` words. The other 16 are class functions that moved out: same code once `this` is read as `c` |
| `arrowtiles-v02.spec.ts`, 11,177 lines into five files | 13 tests compared | All 13 identical |

- No circular imports in 35 files, no demo or Gaia code in the new files, no source file over 2,900 lines.
- The published types are identical. `dist/index.js` is 369,339 bytes, 106.72 KiB packed.
- `private` is back on the five members I named. The other members that moved functions need are marked `@internal`.

## Tests, pictures, speed

- Type checks and builds pass. Unit tests 83 of 83, Python 17 passed and 1 skipped, browser tests 41 passed and 1 skipped (marimo, which needs a Python folder my copy does not have). The 1.35 billion star test passes 3 of 3.
- 66 pictures against `2ac5e92`: 61 identical, 5 differ by 1 of 255 steps. Drawn again, both versions differ from themselves in the same way.
- 28 Gaia pictures: 24 identical, 4 differ by 1 of 255 steps. They are the same four as last time.
- Speed, plugged in, two runs each: whole view 9 to 12 ms, 3.6x 11 to 18 ms, 8x 19 to 22 ms, for both versions.

## The new light test

It reads the light on the graphics card in blocks of 20 x 20 pixels, compares it with the real rows, and does so after 11 chained actions on two made-up tables. That is a real step forward. I planted faults in the shader to see what it notices:

| Planted fault | New test |
|---|---|
| All light 3% too weak | Caught |
| Black square, 100 x 100 pixels | Caught, but only just: 1.14% in one of 11 steps, limit 1% |
| Black square, 80 x 80 pixels | **Missed** |
| Summary light 5% too weak where no row is loaded | **Missed**, because this part of the drawing never runs in the two tables. An older test on LMSys catches it |
| Correction factors shifted by one cell | Missed, and it hardly changes the picture |

**Why.** The differences of all 1,536 blocks are added up into one number with a limit of 3%. A fault in one place disappears in the sum.

**A check that works (tried).** Divide the table into 8 x 8 windows and look at each one that has at least 500 rows. Today the worst window over all 11 steps is 23% off, and the typical one 1.5% to 3.4%. With the 80-pixel square the worst is 63% off. A limit of 30% per window would separate them. The 500 rows and the 30% are my own choice.

**What the test does not cover.** It waits until everything is loaded, so it cannot see the one-frame fault from `_09`. It only uses normal detail: with less detail (3,500 to 5,000 rows loaded) light in the wrong 20-pixel block is 7% to 28% instead of up to 3%. That is the known roughness of a small sample. The total is right there in the exact states (within 0.1%).

Small: comments in the test say 180,000 and 120,000 rows, but it uses 320,000 and 200,000.

## Before the release

1. Fix the one-frame fault of `getDensityInfo()` from `_09`, with a test that reads the first new frame.
2. Add the check per window.
3. Dates in the legend. They show as `1577851200000 or less`, and very small numbers show as `0` (`_07`). A date column is common in ordinary tables, so I would not release with it.

The other open points of `_07` can wait. After that comes Part 5, the release, which needs the owner's yes.

Picture (local): `logs/assets/2026-12-30_deepgraph_part4_light-test-misses-dark-square.png`.
