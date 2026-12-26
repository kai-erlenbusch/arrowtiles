---
log_id: 2026-12-25_01
date: 2026-12-25
type: RESEARCH
status: draft
scope: [deepgraph, arrowtiles]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Skymap: What Its 3D Star Code Teaches Us

Skymap draws 16.8 million Gaia stars in 3D in the browser, with WebGPU. Site: https://skymap.rulkens.com. Code: https://github.com/rulkens/skymap (MIT, read at commit `c1565bd`, 2026-12-25). Its star data has its own terms and is not covered by the MIT licence.

I read how it builds, loads and draws its stars, its design notes and build log, and watched the live site. I did not read the parts for planets, galaxies or the cosmic web. Nothing here is approved work.

**How sure is each point?**

- **[code]** read in its code, or seen on the live site.
- **[their number]** a measurement from its own notes. I did not repeat it.
- **[our test]** measured here on our own stars.

## 1. The short version

Skymap solves the problem our first 3D test had: the picture loses light when only some stars are loaded. Four ideas do it.

1. **Two box sizes.** Small boxes decide what to draw. Big pieces, each holding many small boxes, are what gets downloaded.
2. **A star's true brightness picks its box size.** Bright stars go in big boxes and load early. Faint stars go in small boxes near you.
3. **Every box has one glow.** It is the summed light of all the stars further down, placed at their light-weighted centre.
4. **A fixed star limit per frame.** The GPU works out how far it can open boxes and still stay under it.

Our test confirms the first three on our own stars (section 3). It also shows that the big boxes in our earlier 3D test are the wrong choice for glows.

## 2. How it works

### Building the file

- A box is opened when it looks bigger than about 0.16 radians (9 degrees). **[code]**
- The size of a star's box follows from that rule. A star is placed so that its box opens at the distance where the star reaches a chosen brightness limit (`tools/octree/levelForMagnitude.ts`). **[code]**
- Each star is stored once: 6 bytes of position, 1 byte of true brightness, 1 byte of colour. There is no Gaia ID and no other column. **[code]**
- A glow stores the average brightness and the number of stars, not the total. The total would not fit in 1 byte. **[code]**
- A glow's colour and position are averaged by light, not by number of stars. **[code]** (Missed in the first version, found by Antigravity.)
- Small boxes are packed into download pieces of at most 32,768 records and 2,048 boxes. **[code]**
- The live site has 882 pieces for 16,815,197 stars. The first file is 255 KB and holds the brightest 30,108 records. **[code]**

### Loading

- It keeps a fixed number of pieces in memory (64, 128 or 256) and drops the one used longest ago. **[code]**
- A missing piece shows as its glow, never as a hole. **[code]**
- It picks new pieces every fourth frame while you move. **[code]**
- It cannot cancel a download it no longer needs. One jump fetched 218 pieces for 128 places. This is on its to-do list. deepgraph already cancels. **[their number]**

### Drawing

- One pass on the GPU picks the boxes. It sorts them into 1,024 steps by size on screen, then finds the step that fits the star limit (1.5 million on every setting). **[code]**
- Opening a box takes 0.25 seconds of cross-fade. The total light stays the same throughout. **[code]**
- Stars are drawn at full size. Glows are drawn at a quarter of the width and height, then enlarged. **[code]**
- On a OnePlus 7T phone, full-size glows cost about 20 ms a frame, against about 2 ms before. After the change, the whole Earth view took about 23 ms. **[their number]**
- The camera stays at zero and everything is measured from it, so close-up views do not shake. **[code]**

## 3. Our test

I used 6,107,622 stars from our own file: the brighter ones, with a distance good to about 10% (distance = 1 / parallax). Every version got the same star limit. "Error" is the average difference from the picture with all stars, on a scale of 0 to 255. Lower is better.

| View, 400,000 stars | No glows | Skymap's layout + glows | Our order, small boxes + glows | Our order, big boxes + glows |
|---|---|---|---|---|
| From 5,000 parsecs | 7.0 | **1.1** | 1.6 | 4.8 |
| From the Double Cluster (2,350 parsecs) | 10.8 | **2.1** | 3.2 | 12.3 |

| View, 1.5 million stars | No glows | Skymap's layout + glows | Our order, small boxes + glows |
|---|---|---|---|
| At the Sun | 7.1 | **2.2** | 5.9 |
| 300 parsecs out | 9.3 | **2.2** | 5.4 |

"No glows" uses Skymap's choice of stars. "Our order" means the brightest star takes each place in a grid. Big boxes have 32 places a side, as in our earlier 3D test. Small boxes have 8.

What it shows:

- **Glows bring back the light.** From 5,000 parsecs, 400,000 stars alone give 61% of the light. With glows it is 100%.
- **Big boxes make bad glows.** They blur the shape of the Galaxy away. Near the Sun they also could not get below 1.8 to 2.7 million stars, because the boxes around you are always open.
- **Star order matters too.** With the same number of stars, Skymap's order beat ours in every view, partly because it leaves more and smaller glows.
- **It costs more boxes.** For these stars: 1,600,019 boxes with Skymap's layout, 211,336 with small boxes, 12,668 with big ones.

Limits of the test:

- It was drawn on the processor, not in deepgraph, and has no moving camera.
- The glows show faint stripes from above. Skymap hides the same pattern by spreading each glow over three box widths.
- 6.1 million stars is far fewer than the 94 to 183 million we want to show.
- Stars behind the camera counted towards the limit in every version.

Picture: `logs/assets/2026-12-25_skymap_glow_test.png` (not in git).

## 4. What it does not do

| | Skymap | What we need |
|---|---|---|
| Stars | 16.8 million, brighter than magnitude 14 plus a nearby set | 94 to 183 million in 3D, 1.35 billion on the flat map |
| Farthest star | 12,000 parsecs; the rest are dropped | Magellanic Cloud stars and distant clusters |
| Andromeda, Triangulum, Magellanic Clouds | Photographs; the Large Cloud smears close up | Real Gaia stars |
| Milky Way from outside | Computer-generated | Real stars, clearly marked where the data ends |
| Files | About 880 | One |
| Columns | Position, brightness, colour | Any column, and the Gaia ID |
| Brightness | Changes with distance to look good; extra glow light is cut off | A true-light setting |

About 24 naked-eye stars are also missing, because they have no distance in the catalogue it uses. Its author lists this as an open problem. **[their number]**

## 5. What I would use, in order

1. **Two box sizes.** Keep the tile as the download unit, still in one file. Divide it into small boxes inside.
2. **True-brightness order** for the 3D layout. The flat map keeps its own order.
3. **One light total per small box**, stored inside the same file. It is a plain sum of the measured light of real stars, like a count. The soft shape it is drawn with is a drawing choice and stays in the viewer.
4. **A star limit worked out on the GPU**, so a slow laptop drops detail instead of frames.
5. **Glows at a quarter size.** Test this early on the Intel GPU, because glows were its biggest cost.
6. **The 0.25 second light-keeping cross-fade** in place of a plain fade-in.

What I would not copy: the hundreds of files, the three fixed columns, the 12,000 parsec cut, the photographs of galaxies, and the brightness that changes with distance.

One accuracy point to settle later: Skymap removes the dust between us and each star, then adds the dust seen from where you are. Without that, a star's "true" brightness is too low wherever dust lies in front of it.

## 6. What this changes in our earlier 3D plan

- One file still works. Nothing here needs separate files.
- The 32-place boxes should not become the 3D layout.
- The small-box table and the light totals are new parts of the format. They would need `docs/SPEC.md`, both readers, the validator and tests in both repositories.
- Before any format work, test this at 50 million stars or more, moving, on the Intel GPU, including zooms into the Pleiades, the Double Cluster and the Magellanic Clouds.

Skymap does not help with reading many small pieces out of one file quickly, because it uses separate files. loaders.gl merges nearby reads, so I studied it next. Result: merging does not speed up our current files (see `2026-12-25_02`).
