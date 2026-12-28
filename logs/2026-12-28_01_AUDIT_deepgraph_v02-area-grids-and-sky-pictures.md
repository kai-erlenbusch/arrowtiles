---
log_id: 2026-12-28_01
date: 2026-12-28
type: AUDIT
status: draft
scope: [deepgraph, arrowtiles]
source_artifact: step2_area_grids_and_mode0_visual_signoff.md
---

# Review of the 8 fixes, the area grids (step 2A) and the "Sky in Colour" pictures (step 2B)

Reviewed: deepgraph `feat/arrowtiles-v02`, commits `29d9262` to `d2b2d58`. All tests ran on my own copy. Nothing in the deepgraph repository was changed.

**Verdict**

- **The 8 fixes:** all hold.
- **Step 2A:** the counting is exact. Two faults must be fixed before it is used on a real web server, and one older colour fault now becomes visible.
- **Step 2B:** I would approve the look, with the conditions below. The new pictures were drawn offline in Python. They show what the engine should draw, not what it draws today.

## What was tested

| Check | Result |
| --- | --- |
| Their unit tests | 64 of 64 pass |
| Their browser tests | All pass, including the real Gaia test, which I pointed at our files. Not run: the marimo widget test. One picture test skips itself (LMSys 25k). Two tests ran out of my time limit when run beside others, and passed on a second run |
| Existing pictures (Gaia, LMSys) | Match their reference images |
| Library size | 360,128 bytes, 97,779 zipped, as reported |
| Fix 1: needless jobs | 0 jobs a second at rest, in 0.1 and 0.2 |
| Fix 2: failing column | 500, 404 and one damaged piece: at most 4 tries, the tile stays visible in other colours, and the column works once the server does |
| Fix 3: row index | The same 300 rows give the same categories in 0.1 and 0.2. The first picture loads no row ids |
| Fix 4: selection counts | 25,576 for one call, two calls at once and later calls |
| Fix 8: hover fields | A click gives the same fields in 0.1 and 0.2. The app can name the fields it wants on hover |

Fix 7 (library size) is the row above; the built library passes its tests, and the names in the core are readable again. For fix 5 (filter check) and fix 6 (missing piece) I only ran their own tests.

## Step 2A: every star is counted exactly once

I read the sums back from the graphics card and compared them with the stars in the file. In the Large Magellanic Cloud the engine counts 4,011 thousand temperatures with 0.5, 1.6, 5.5 or 17 million stars loaded. The file has 4,011,153. Baade's Window matches too (16.38 million). It stays right on a slow line. I also let 30% of the requests fail for about 4 seconds, five times: right in two runs, 1% short in two, and in one run nothing was drawn (see point 5).

## Problems, worst first

### 1. A short server failure leaves the view coarse for good

The server failed for 0.4 seconds. 87 area pieces were marked as failed and never asked for again. The view kept 6 coarse areas instead of 56. Moving away and back did not help, and neither did changing the colour column and back.

**Fix:** treat area pieces like columns: up to 4 tries with growing pauses, and a new chance when the user picks the column again.
**Done when:** a test with a 0.4 second failure ends with the same areas as a run without one.

### 2. On a slow line it recounts everything in every frame

Jump to Baade's Window at 20 Mbit: **807 recounts in 8 seconds**, about 240 a second at the start. They take about 70% of the time of the worker that also unpacks tiles. While any area piece is downloading, each finished count asks for a new frame, and each frame asks for a new count.

The new areas also appear only when all 58 pieces have arrived. For 6.3 seconds the view showed the 19 old, coarse ones.

**Fix:** recount only when the loaded tiles, the view or the arrived pieces have changed. Show pieces in small groups as they arrive.
**Done when:** the same jump needs at most about 20 recounts (my own guess for a limit), and finer areas appear step by step.

### 3. Colours shift while stars load

Each loaded star's value is cut off at one colour range above or below the scale, 3,700 to 8,800 K in the Gaia app. The area cells use the true average. So an area with very hot stars starts too blue compared with the picture after loading. **The area cells are right and the loaded stars are wrong.**

| Large Magellanic Cloud, blocks of 20 pixels | Typical difference from the true average | 95% of blocks are within |
| --- | ---: | ---: |
| Few stars loaded, mostly area cells | -10 K | 155 K |
| Normal app setting | -47 K | 874 K |
| Every star loaded | -48 K | 942 K |
| Every star loaded, trial with a wider range | +1 K | 9 K |

The colour scale covers 1,700 K, so 900 K is half of it. Other places are much less affected: Baade's Window 81 K, Andromeda 38 K, Omega Centauri 25 K.

This fault is older than step 2A. It was already there at `a0e69e5` and is in the 0.1 view today. The radial velocity view uses the same code, but I did not measure it. The trial changed the divisor 3 to 43 in four places. That is a proof, not a finished fix: single stars get coarser steps (about 71 K). Better: take the range from the column's real minimum and maximum in the file.

**Done when:** a view with few and with all stars loaded gives the same average as the file, for temperature and for radial velocity.

Picture: `logs/assets/2026-12-28_step2a_temperature_shift.png`.

### 4. Loaded stars are counted twice for a moment

For 0.1 to 0.3 seconds after tiles arrive, their stars are drawn while the area cells still contain them (up to 7% too much). In an average this can hardly be seen. **In "Sky in Colour" it would be a flash of brightness.**

**Fix, before step 2C:** show new tiles and the new cells in the same frame.

### 5. Smaller points

- A whole tile that fails 4 times is never asked for again. If that happens to the first tiles, the view stays empty. This is old behaviour, not from these commits, but worth the same fix as point 1.
- While zooming without a stop, the area picture can stay old for 0.7 to 2 seconds. Nothing drops out of view.
- The walkthrough says the cache holds 128 grids and at most 8 MiB. The code holds 512 grids and has no limit in bytes. That is about 6 MB with our 32 × 32 cells, but could be about 400 MB with 256 × 256 cells.
- Many explanations were removed from the shader source. The build strips them anyway, so this saves nothing and makes the code harder to maintain.
- With few stars loaded, straight lines show at tile borders. This comes from **my own rule** in SPEC §7.5 (smooth inside a tile only). At the normal setting they can hardly be seen. Smoothing across a border when both sides have the same tiles loaded may help. Not tested.

## Step 2B: the "Sky in Colour" pictures

**Good**

- The square patches are gone. The step in brightness at tile borders in the Large Magellanic Cloud is 2.5 of 255. Today it is 17, and with all stars it is 1.8.
- Burnt-out centres are fixed, and Andromeda and Triangulum are much clearer than in November and today.
- The pictures load the same detail as the real app.

**What the report does not say clearly**

- For Andromeda, Triangulum and Omega Centauri all stars were already loaded. Prototype and "truth" are the same file there, so the 0.00% error says nothing about the grids. The table with 2 fewer levels is the useful one.
- The brightness of the prototype is taken from the picture with all stars. The app will not have that picture. I could not test the effect, because the intermediate data was deleted.
- The error is measured after a 10 pixel blur, so lost detail does not count. Measured without it, the prototype keeps this much of the finest detail (0 to 1 pixel): Baade's Window 65%, Carina 84%, Large Magellanic Cloud 89%, full sky 90%, Small Magellanic Cloud 99%.
- The November full sky is a closer zoom, so the two are not directly comparable. The prototype is darker away from the Milky Way and more orange in the centre. That is a matter of taste for the owner.

Picture: `logs/assets/2026-12-28_step2b_november_today_prototype.png`.

**Conditions for step 2C**

1. Problems 1, 2 and 4 are fixed first. They would be more visible in this view.
2. The brightness comes only from what the app has: loaded stars and area sums. No flicker while tiles arrive.
3. The real engine draws all nine targets again and is compared with the prototype, and with 2 fewer levels for the three targets above.
4. A real full sky needs the whole of Gaia in format 0.2. No such file exists. Building it is the owner's decision. The eight zoomed targets can be tested now with our cut-out file of 135 million stars.
