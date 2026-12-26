---
log_id: 2026-12-25_09
date: 2026-12-25
type: RESEARCH
status: draft
scope: [deepgraph, arrowtiles]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Gaia Sky: What Its Star Motion Teaches Us

Gaia Sky is the desktop program from Heidelberg that flies through Gaia stars. Code: https://codeberg.org/gaiasky/gaiasky (read at `3a039c6`, 2026-12-23) and its file builder https://codeberg.org/gaiasky/gaiasky-catgen (read at `45c2f40`, 2026-11-11). Both are MPL-2.0: read for ideas, nothing copied.

I read star motion, box choice, loading and the file builder. I did not read its planets, spacecraft, glow or VR code, and I did not run the program. I tested the ideas on our DR3 file. Nothing here is approved work.

## The short answer

1. **The motion itself is simple and right.** Each star moves in a straight line. The same formula on our file gives the published flybys of Barnard's Star and Gliese 710.
2. **Do not copy how it fills missing speeds.** Only 2.49% of our stars have a measured speed towards or away from us. Gaia Sky sets the rest to zero. On our data that tears the Hyades cluster in two.
3. **On the sky map we can move all 1.35 billion stars with today's file.** That needs only the sky motion, which every star in our file has. It needs no distance and hardly ever the missing speed.
4. **Time travel needs a limit.** Past about 100,000 years, small measurement errors blur Andromeda, Triangulum and both Magellanic Clouds.

## How it works

**Motion** (`Coordinates.java` `properMotionsToCartesian`, `star.group.quad.vertex.glsl`). When the file is built, distance, sky motion and speed towards or away become one 3D velocity. The graphics card then draws `position + velocity x time`. Time is sent as two numbers to keep precision. Each data set has its own start date: 2016.0 for DR3, 2017.5 for DR4. The time limit is 5 million years each way (`Settings.java:5076`).

**Missing speed** (`load.rs`, `STILDataProvider.java:359`). A missing speed is stored as missing but moved as zero. I found nothing in the files I read that tells the viewer.

**Boxes** (`lod.rs`, `OctreeNode.java`). Stars are sorted by true brightness and fill boxes from the largest down, 120,000 to 300,000 stars a box. A box shows once it looks larger than 1.2 radians and is fully visible at 1.6, fading in between.

**Loading** (`OctreeLoader.java`). Coarse boxes first, five at a time, at most 7 million stars in memory. The longest unseen are dropped first. When the waiting list of 100 is full it removes the coarsest box, which is the most important one. That looks like a mistake.

**Boxes do not follow the stars.** Boxes are chosen from the original star positions, whatever the date.

## Test 1: is the formula right?

| Star | Our file | Published |
| --- | --- | --- |
| Barnard's Star | 1.155 pc, 9,720 years from now | 1.15 pc, about 9,800 years |
| Gliese 710 | 0.051 pc, 1,294,131 years from now | 0.05 to 0.06 pc, about 1.29 million years |

With the speed set to zero, both stars would be at their nearest today. Published values: Wikipedia pages for both stars, read 2026-12-25.

## Test 2: the missing speed

33,610,850 of 1,348,176,623 stars have it. About 90% or more of stars between brightness 10 and 14 do, 77% at 14 to 15, 5% at 15 to 16, and practically none fainter.

**In 3D it matters.** I moved real cluster members by 500,000 years:

| Cluster | Members found | Without the speed | Gap between the two groups today | After 500,000 years |
| --- | ---: | ---: | ---: | ---: |
| Hyades | 482 | 162 | 0.6 pc | 20.6 pc |
| Pleiades | 1,061 | 726 | 0.4 pc | 3.0 pc |

The faint members stay behind because their speed is missing, not because they move differently. Picture: `logs/assets/2026-12-25_gaia_sky_motion_hyades.png`.

An estimated 22.5 million stars have the speed and a distance good to about 10%. That is enough for a 3D time view with measured motion only. Our file has no error columns, so I estimated the distance errors from brightness.

**On the sky map it hardly matters.** With the speed at zero, a star's path on the sky depends only on its sky motion. The distance drops out. I compared this with the full formula for 3.55 million stars that have everything measured:

| Time | Typical move | Error, half of stars below | Off by more than one dot on a whole-sky map |
| --- | ---: | ---: | ---: |
| 10,000 years | 0.032 deg | 0.00001 deg | 0.00% |
| 100,000 years | 0.32 deg | 0.0009 deg | 0.55% |
| 1,000,000 years | 3.2 deg | 0.087 deg | 34.65% |

The exceptions are close stars: within 25 pc, 82% are off by more than a dot at 100,000 years if the speed is ignored. So use the speed wherever it is measured.

## Test 3: how far can we go in time?

**Measurement errors come first.** I moved five objects with their measured sky motion. Picture: `logs/assets/2026-12-25_gaia_sky_motion_galaxies.png`.

| Time | What happens |
| --- | --- |
| 10,000 years | No visible change in any of the five |
| 100,000 years | Triangulum's arms and Andromeda's rings soften, small clusters in both Magellanic Clouds fade |
| 1,000,000 years | Andromeda and Triangulum are smudges, both Magellanic Clouds lose all detail |

Andromeda's stars show a spread of 0.93 mas a year. At its distance that would be over 3,000 km/s, so it is measurement error, not motion.

Omega Centauri also spreads out by 1,000,000 years. There the motion is mostly real, but its gravity holds the stars together and a straight line ignores that.

**The straight line itself holds longer.** Against a simple model of our Galaxy, it is wrong by 0.7 pc at 1 million years (half of stars) and 18 pc at 5 million. So Gaia Sky's 5 million year limit is too generous.

## Test 4: do our tiles still work once stars have moved?

At the deepest zoom, 4% of stars have left their tile after 10,000 years, 37% after 100,000 and 99% after 1,000,000. What matters is how many are missing from the screen when only the tiles under the view are loaded:

| View | 10,000 years | 100,000 years | 300,000 years |
| --- | ---: | ---: | ---: |
| Andromeda, 1 degree | 0.00% | 0.01% | 0.74% |
| Pleiades, 1 degree | 0.00% | 0.24% | 3.10% |
| Triangulum, half a degree | 0.00% | 0.11% | 1.10% |

Up to 100,000 years today's loading is good enough. One extra ring of tiles fixes 300,000 years, but means four to six times as many tiles.

The few missing stars are the fast, nearby ones people look for, such as Barnard's Star. Zooms 0 to 3 hold about 2,200 stars faster than 500 mas a year, a list small enough to keep loaded.

In 3D, 60% of stars leave a 100 pc box within 1 million years. Boxes would have to grow with time, which Gaia Sky does not do.

## What to use

1. **Straight-line motion on the graphics card**, with a start date per file.
2. **A sky time slider, limited to 100,000 years each way.** It works with today's file. It needs two more columns loaded, `pmra` and `pmdec`, plus `radial_velocity` where it exists.
3. **In 3D, only move stars with a measured speed**, and say so on screen.
4. **For DR4, keep the error columns** for sky motion, distance and speed. With them the app can tell real motion from measurement error. Gaia Sky's DR4 settings also list a distance correction column, `tentative_parallax_bias`. Check that it is in the released table and keep it.

The engine should only know "move points by these columns over time". The astronomy belongs in the Gaia app.

## What not to copy

- Zero for a missing speed, without saying so.
- Dust corrections from a formula where Gaia has none. This is its default (`main.rs:58`).
- Distances from very uncertain measurements. Its 856 million star set accepts errors up to 95%.
- The 5 million year limit.
- One file per box. Our single file stays.

## Not tested

- Speed on the graphics card. Moving 1.35 billion stars adds work per star, so it must be tried on Intel before anyone builds it.
- DR4 values. All numbers here are DR3.
- Views near the Galactic centre at a later date.
