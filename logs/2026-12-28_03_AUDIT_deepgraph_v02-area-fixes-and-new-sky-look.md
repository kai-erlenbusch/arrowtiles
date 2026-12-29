---
log_id: 2026-12-28_03
date: 2026-12-28
type: AUDIT
status: draft
scope: [deepgraph, arrowtiles]
source_artifact: step2c_real_webgpu_true_light_walkthrough.md
---

# Check of the four area fixes and the new "Sky in Colour" look

Reviewed: deepgraph `feat/arrowtiles-v02`, commits `ef5504d` to `2c65921`, against the "done when" lines in [`2026-12-28_01`](2026-12-28_01_AUDIT_deepgraph_v02-area-grids-and-sky-pictures.md). All tests ran on my own copy. Nothing in the deepgraph repository was changed.

**Verdict**

- **The four fixes hold.** One has a limit: a server failure of several seconds still leaves the view coarse (point 1).
- **The new look is right in the engine too**, not only in the offline pictures. It draws about three times slower than today's look (point 2).
- **I would fix points 1 and 2 before building the full Gaia file in 0.2.** Points 3 to 6 are smaller.

The laptop ran on battery, so this log gives speeds only as comparisons, not as targets.

## The four fixes

| Fix | Result |
| --- | --- |
| Short server failure (0.4 s) | Same 56 fine areas and 43 tiles as without a failure. Also after moving away and back |
| Recounts at 20 Mbit, jump to Baade's Window | 16 instead of 807. Finer areas appear after 1.4 s; before, they had not appeared after 6.3 s |
| Colours while stars load | See the table below |
| Stars counted twice | Temperature: no frame above 100% in 5 jumps. The old version, as a control, reached 145% for 0.6 to 1.3 s. "Sky in Colour": at most 101.8% |

Average temperature on screen compared with the file, 95% of the 20-pixel blocks are within:

| Place | Before (normal setting) | Now |
| --- | ---: | ---: |
| Large Magellanic Cloud | 874 K | 13 K |
| Baade's Window | 81 K | 10 to 27 K |
| Andromeda | 38 K | 42 to 48 K |
| Omega Centauri | 25 K | 9 to 47 K |
| Triangulum (only 33 usable blocks) | not measured | 106 K |

Andromeda and Omega Centauri are about as good as before; the shift was never large there. The "Now" ranges cover the normal setting and few loaded stars. With few stars, the Large Magellanic Cloud is within 78 K. Radial velocity is within 3.1 km/s (Large Magellanic Cloud) and 0.7 km/s (Baade) at the normal setting. With few stars it is 17 to 19 km/s, because the test file has no area grid for that column.

## What changes in today's full Gaia file (0.1)

Old and new code, same stars, full sky, Large Magellanic Cloud, Andromeda and Triangulum:

- **"Sky in Colour" and the colour-brightness diagram:** not one pixel changed.
- **Temperature:** clearly changed, 12% of the pixels on the full sky and 30% in the Large Magellanic Cloud. Many more places show as hot (blue). The new picture is the correct one; the old one cut hot stars off.
- **Radial velocity:** small changes, 2.9% of the pixels on the full sky.

Picture: `logs/assets/2026-12-28_check_temperature-before-after.png`. I also looked at eight places in the 0.2 test file, in the new look, temperature and radial velocity: `logs/assets/2026-12-28_check_eight-landmarks.png`. No errors. The 47 Tucanae picture on that sheet shows the fault from point 4.

## Problems, worst first

### 1. After a failure of a few seconds, the areas never recover

The server failed for 6 seconds while Baade's Window loaded. 86 area pieces were given up after 4 tries. 30 seconds later the star tiles were back, but the view still had 4 coarse areas (level 3) instead of 56 fine ones (level 7), with visible squares. Moving or zooming does not help. Choosing another colour and back does.

A failure of a few seconds is normal on a train or when a laptop wakes up. The squares are the kind of fault the owner has complained about before.

**Fix:** give area pieces the same second chance after 15 seconds that star tiles already have (`DEAD_TILE_RECOVERY_COOLDOWN_MS`). `areaBackoffByPair` in `src/PMTilesClient.ts` has no such timer.
**Done when:** a test with a 6 second failure ends with the same areas as a run without one, without a click.

Picture: `logs/assets/2026-12-28_check_long-server-failure.png`.

### 2. The new look draws about three times slower

Same 5.5 million stars, same view, runs taken in turns: about 12 frames a second in the new look, 34 to 38 in today's look, 31 in the temperature view.

The cause is `splat_linear_flux_star` in `src/core/ComputeRasterizer.ts`. It spreads almost every star over 16 to 25 pixels or more, with several steps for each of three colours. Today's look mostly writes one pixel. As a trial I spread the stars less widely: that gave 15 to 24 frames a second. It proves the cause but is not a finished fix, because I did not compare the pictures closely.

**Fix:** write faint, small stars to fewer pixels and keep the wide spread for bright ones.
**Done when:** the new look reaches at least 25 frames a second where today's look reaches 35 and the picture stays within 1% of the present one (both limits are my own guess).

### 3. A faint square beside 47 Tucanae

At zoom 80 the edges of the filled-in areas can just be seen in the Small Magellanic Cloud. The light there is 100 to 103% of the picture with every star loaded. Without filling in, it would be 47 to 88%. So the amount is nearly right. My guess for the rest: smooth filled-in light lies beside grainy real stars.

Picture: `logs/assets/2026-12-28_check_47-tucanae.png` (new look, every star loaded, without filling in).

### 4. Once, the filled-in light was missing

In my first run, the picture of 47 Tucanae showed the state without filled-in light, with a clear dark square. It never happened again: 58 fresh visits and 59 return visits in this look, and 37 in the temperature view, were all right. I could not find the cause, and it may have been my test taking the picture too early.

What I can show: when you return to a place that is already loaded, the picture is drawn for about 70 ms without the filled-in light. A picture taken in that moment looks like this one.

**Fix:** keep the last picture, or wait with the first frame, until the area cells for the new view are ready.

### 5. One test of theirs fails by chance

"Deterministic Mode 2" failed or would have failed in 4 of 10 runs, at `restoredAfterRowBitmask`. The areas do come back, 5 to 7 ms after the test looks. The program is right; the test should wait for them.

### 6. Fewer type checks

Many area functions now take `c: any`, and private fields became public, to save library size. The compiler no longer catches a wrong name there. Worth undoing when the size allows it.

## Not tested

- Speed on mains power or on a faster graphics card.
- The rest of their browser tests. I ran 12: six of the 0.2 tests, redraw, picking and view changes. All pass except the one in point 5. Unit tests: 68 of 68. Type check: passes.
- Their Python tests and the library size.
- The new look on the full sky. That needs the full Gaia file in 0.2, which does not exist yet.
