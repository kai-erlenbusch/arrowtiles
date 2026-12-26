---
log_id: 2026-12-23_12
date: 2026-12-23
type: RESEARCH
status: draft
scope: [deepgraph, arrowtiles, facets]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Lessons From Embedding Atlas, Use.GPU, Potree and Datoviz

For Antigravity (sections 2 to 4) and for planning a Facets successor (section 5). Nothing here is approved work.

**How sure is each point?**

- **[checked]** passed cross-checking by at least two independent reviewers, or I confirmed it at the source.
- **[read]** taken from the source once, not cross-checked.
- **[our view]** our own conclusion, not in any source.

**Updated 2026-12-24.** The first version was written from runs that had not finished. All four have since finished, and this version is corrected from their results. What changed most:

- Embedding Atlas's point `size` is a **radius**. The first version called it a width, so it made their points sound half as big as they are.
- The tile-size result does not set a minimum tile size.
- No checked source shows compute drawing beating drawn points in a browser.

## 1. The short version

1. **Crisp points:** Embedding Atlas publishes an exact, simple rule for drawing small discs that fade smoothly below one pixel. Use the idea in Priority 2.
2. **Averaging is not the whole reason our colours look muddy.** Embedding Atlas averages overlapping colours too.
3. **Labels:** a plain 2D canvas over the map is enough. GPU text is not needed for a few hundred labels.
4. **Square patches:** a likely lasting fix is to choose which rows appear at each zoom with one rule for the whole dataset, not a separate cap per tile. A published method does this for 3D scans. Needs testing on ours.
5. **Facets:** none of the four offers it. The hard parts are placing every row, and showing true counts and not counts of loaded rows.
6. **Quads or compute:** nobody has settled this for browsers. Measure it ourselves before rewriting the engine.

## 2. For deepgraph Priority 2: the look

### Points

What Embedding Atlas does ([shader][ea-wgsl], [view code][ea-view]):

- **Size rule [checked, corrected].** `size` is a radius in device pixels. The drawn radius is `size - 0.5` from 1.5 up, and `(2/9)size² + size/3` below that. Tiny points shrink and fade smoothly and do not pop.
- **Shape [checked].** A square of equal area at drawn radius 1 or less, a disc with a one-pixel soft edge at 2 or more, and a blend between. No borders.
- **Minimum size [checked].** Automatic points have a `size` of at least 3, which draws a disc about **5 device pixels across**. With a density layer the minimum is 1, about 1 pixel across.
- **Ours, for comparison [checked].** In LMSys's mode, points are at most 2.25 CSS pixels across at overview: 2.25 device pixels on an ordinary screen, 4.5 on a high-density one. So without a density layer, theirs are about twice as wide on an ordinary screen.
- **Automatic size [checked].** Radius in CSS pixels is `0.25 / √(points per square CSS pixel at the densest spot)`, held between 0.2 and 5. Points therefore grow as you zoom in.
- **Automatic opacity [checked].** Each point runs from 0.35 zoomed out to 0.70 zoomed in, while the density map fades the other way. One setting controls both: 1/16 point per square CSS pixel.

### Muddy colours

- Embedding Atlas mixes overlapping categories to their **average colour** [checked]. It does not keep one colour pure.
- The result does not depend on drawing order [checked], so streamed tiles could arrive in any order without changing the picture. Combined opacity is `1 - product of (1 - alpha)`.
- Light and dark mode change only the background and label colours, not the blending [checked].
- It mixes in linear light and converts for the screen once at the end [checked]. Our shader averages screen colours directly, which darkens mixtures. On a dark background it also dims sparse points, to as little as 44% brightness.
- To keep pure colours where categories overlap, points must cover each other, with the top one winning. That needs a fixed draw order. Our tiles store rows in priority order (SPEC requires it), which could supply it [our view].

**Suggested test:** the same LMSys view three ways: averaged in linear light, top point wins, and today's version. Let the owner choose from pictures.

### Drawn quads or compute shader?

The plan proposes drawing each point as a small quad. The evidence supports testing that, not assuming it:

- **No checked source shows compute winning in a browser [checked].** TU Wien's large wins are on desktop, with one-pixel points in 3D scenes where near points hide far ones. The fastest versions also need a 64-bit operation that standard WebGPU lacks. The one browser study never compared against drawn points ([Bauer 2025][bauer]).
- **Point size [checked].** Compute cost grows with every pixel covered. The authors call it ideal at 1 px and less suited above 2 px. That is a rule of thumb from early tests ([Schütz 2019][schutz19]).
- **Tile size [checked, corrected].** In 2021 compute lost with 1,624 tiles of about 2,400 points and won with 80 tiles of about 49,000 ([Schütz 2021][schutz21]). That is not a minimum tile size: a 2022 version drew about 3,300 tiles of 8,000 points in 1.3 ms on an RTX 3090 ([Schütz 2022][schutz22]). The likelier cost is submitting each tile separately. We use one pass, but still one dispatch per tile or part of a tile.
- **Row order [checked].** Spatial order helped compute: 3.9 ms against 5.5 ms from outside a scan, and 2.1 against 7.8 ms from inside. Our rows are in priority order, so any spatial sort would have to happen in the engine after download.
- **Drawn quads.** Embedding Atlas draws quads. After its December rewrite it reports 5.9 ms for 10 million points, down from 24 ms at 1600×1000, pixel ratio 2 [checked that it is reported; the hardware is not stated] ([PR 327][ea-327]). Two changes did much of that: sorting points by position when they are uploaded, and drawing them in large batches rather than one instance each [read].

**Starting guess, not a finding:** compute for tiny points and billion-row views, quads once points are about 3 px or larger. Measure both on the same tiles, at 1 to 4 px, on Intel and the RTX 5090, before choosing.

### Labels

- Embedding Atlas moved labels from SVG to one 2D canvas over the map, each with a 4 px outline [checked] ([code][ea-canvas]). This is new in v0.28.0 (mid-December 2026). The stated reason is that the browser no longer rebuilds its page layers on every frame.
- In its own benchmark, 1 million points took 1.27 ms per frame, and 1.26 ms with 300 labels [checked that it is reported]. The labels cost nothing measurable.
- **Stable zooming [checked]:** each label gets one range of zoom levels, worked out beforehand. Panning and zooming only test whether the current zoom is in range, so labels never jump. The method is published: [Been, Daiches and Yap, 2006][been].
- Its overlap check compares every pair of labels [checked], so it suits hundreds of labels, not one per point.
- If we later need thousands of labels, or rotated ones, Use.GPU's [article on sharp GPU text][esdt] is the best guide found. It draws each letter once as an ordinary bitmap, turns that into a distance map on the CPU, and stores it in one shared texture that works at any zoom [checked].
- The extra accuracy in that article matters mainly for **outlines around text** [checked], which labels over a scatterplot need. Use.GPU itself needs a second copy of the text for an outline. A new shader could draw fill and outline together [our view].
- One shared texture suits Latin text. Chinese, Japanese or Korean labels could fill it at about 3,000 characters [our view]. No source compared this with canvas text for speed or looks.

### Thin edges

For lines thinner than one pixel, keep them one pixel wide and lower the opacity [read] ([Rougier 2013][rougier]). Use.GPU's own line shader has no special handling for this [checked], so it is not a model to follow.

## 3. For deepgraph Priority 1: a clean engine

Datoviz faces the same problem of keeping an engine free of dataset code.

- **Write down what each layer must not decide [checked].** Its docs give every layer such a list. For us: `src/` must not know column names, projections, units or what a value means ([Datoviz architecture][dv-arch]).
- **Axes in, plots out [checked].** Datoviz keeps axes and ticks in the engine, but plot types, automatic scales and notebook features belong to a separate layer above it.
- **Separate setup, updates and frames [checked].** Its browser version sends three kinds of message: create objects, change contents, draw. Keeping uploads apart from per-frame work would suit us too [our view].
- **Compile by structure, not by data [checked].** Use.GPU reuses a compiled shader when only the data buffer changes, and splits bindings into rarely changing and per-frame groups. We can copy the idea without its library.
- **No silent fallbacks [checked].** If a GPU lacks something, the scene layer picks the alternative openly or reports that the feature is off.
- **Reference images [read].** A new baseline is accepted only if two captures on the same machine match byte for byte. The GPU, driver and exact command are saved with it ([policy][dv-ref]). Our LMSys and Gaia baselines should follow this.
- **Bright areas [read].** Scale red, green and blue down together so dense areas keep their colour and do not clip to white.
- **Hover [read].** Ignore a hover result if a newer request has been made.
- **Small ideas in the latest release [checked].** A hover radius separate from the drawn size, one size multiplier for all points, and axis margins that stay steady while zooming ([rc4 notes][dv-rc4]).
- **A mistake to avoid [checked in code, not rendered].** Its marker border dips to half coverage where fill meets border, which probably shows as a faint seam. Mix the fill and border colours first, then apply one edge coverage.

**Do not treat Datoviz as proof of browser performance.** Its WebGPU version is an experimental subset [checked], v0.4 is still a release candidate, and the finished run found no measured speed figures it could confirm.

## 4. For ArrowTiles

### Square patches

Each tile has its own row limit, so a crowded tile hides far more of its rows than its neighbour. That difference is the visible square.

- [Van Oosterom and colleagues][vario] give every point a level from one random formula for the whole dataset. Coarse levels then keep the data's true density, and points can fade in one by one [read]. I tested the formula with 400,000 random values, and each level held four times the one above, as it should.
- **Tested in 3D [checked].** Schütz's dissertation adds a fixed random value to each point's level and keeps or drops points one at a time, with new points growing from size zero. This removes visible blocks and popping, and 20 of 23 people preferred it in a VR study ([dissertation][diss]). It was tested with all points in memory. The author believed it would work on streamed tiles but had not built it, and warned about gaps while tiles are still loading.
- **Tile borders [checked].** When a builder fills each tile without seeing its neighbours, patterns can appear along the borders. Picking points from the tile centre outward makes them rarer but does not remove them.
- **For us [our view]:** the same idea with priority instead of randomness means one cut-off per zoom level for the whole dataset. For Gaia, that is one brightness limit per zoom.
- **The catch:** crowded tiles become much larger. Measure tile sizes on Gaia and LMSys before deciding.
- **Data with no natural priority [our view]:** Embedding Atlas keeps points in sparse areas up to six times as often as in the densest area, so outliers survive [checked]. That could help choose the top zoom levels of data like LMSys. Never use it for Gaia: it changes the true density.

### Summary grids

SPEC already plans `tile_stats` grids for v0.2. Two findings support them:

- Averaging all points in a coarse cell looks cleaner and sparkles less than keeping one sample [read] ([Schütz 2023][schutz23]).
- Storing **counts and sums** would let averaged maps use every star. Today they use only the loaded, brightest ones [our view].

### Precision at deep zoom

- Our known drift comes from 16-bit positions in large, shallow tiles. A fork of Embedding Atlas hit a similar limit with 16-bit positions across a whole map: a visible grid at street level. Moving to 32-bit fixed it but doubled the raw coordinate size [read].
- Splitting positions into coarse and fine parts gave real savings on desktop. The one browser test saw no effect, but that is an informal remark with no figures [checked] ([Bauer 2025][bauer]). It could still save downloads if the fine part is fetched only at deep zoom [our view].

## 5. For the Facets successor

### What exists

- Embedding Atlas has no faceting, grouped layout or animated moves between layouts in its map view: not in the documentation, the v0.28.0 type definitions or the renderer [checked]. Its wider viewer app was not searched.
- Its new live demo moves up to 500,000 points by sending all positions again every frame [read] ([PR 333][ea-333]). Deepgraph already moves points between layouts on the GPU, but only for the overview.
- Facets and SandDance themselves were **not** part of this research.

### What this means for the design

1. **Counts must be true.** We load the highest-priority rows first, so grouping only loaded rows would give wrong proportions. Totals must come from the full data.
2. **Placing every row needs sorting on the GPU.** Each dot needs its group and its position within that group. Avoid sorting methods where GPU threads wait on each other: they can be slow or unsafe in browsers. One test took 458 ms with waiting and 19 ms without on an M1 Mac, and 1.4 to 3.3 times longer on other machines [checked] ([WebSplatter][websplat]).
3. **Too many rows for the pixels.** A group can hold more rows than the screen has room for. Below one pixel per row, switch from dots to shaded density, as Embedding Atlas does.
4. **Fast filtering is realistic, with limits.** Mosaic's paper reports filter updates of mostly 1 to 10 ms, up to 1 billion rows, once summary tables exist. In the browser, building those tables stays under a second only up to about 10 million rows [read] ([paper][mosaic]). Larger data needs summaries stored in the file.
5. **Download size.** `lmsys_full.arrowtiles` is 841 MB, and grouping needs only a few columns. Fetching only the needed columns ("column groups", planned for v0.2) would help directly. SPEC currently describes them as separate files, which conflicts with the owner's one-file rule, so they would need to live inside the archive.
6. **Axis labels.** Set a minimum pixel gap between labels, as Datoviz does [read].

### Tests before any design work

All in a throwaway folder, on LMSys (2.8 million rows):

| Test | Passes if |
| :-- | :-- |
| Regroup every row by two columns on the GPU | Every group count matches DuckDB exactly |
| Animate between two groupings | At least 30 frames a second on Intel graphics, no dots lost |
| One group with more rows than pixels | Still readable, and its true count is shown |

## 6. Limits on what we may use

- **Potree-Next** is AGPL. Papers and docs only, as was done here. Its public code has not changed since October 2025.
- **Use.GPU 0.21.0** is not plain MIT. Its licence adds a ban on using it to train machine learning systems [checked]. Work from the article, not the code.
- **Embedding Atlas** and **Datoviz** are MIT. Our clean-room habit still applies: take the ideas, write our own code.

## 7. Claims that did not hold up

- "Embedding Atlas shows 10 million points at 25 fps." This is from a 2025 paper on an M1 Pro and is out of date. The paper's own chart shows about 28 fps at 10 million and 19 at 15 million.
- "Compute drawing does not work for tiled data." Unresolved. An early attempt lost up to about half its speed, and a later one was fast. Test it directly.
- "A browser drew 136 million points at 145 fps." This failed cross-checking. The thesis contradicts itself, including on the number of points. Do not quote it.
- "Datoviz is 10,000 times faster." That is against Matplotlib only, at 1 million points, on unnamed hardware [read].
- "Datoviz suits millions of primitives at 60 Hz." The paper that says this also says it has no benchmarks.

## 8. Still unknown

The finished runs found nothing they could confirm on these. That does not mean the answers are bad.

- **Embedding Atlas:** problems users report, and how fast its linked charts filter millions of rows.
- **TU Wien:** Potree-Next's current file format, how it decides which tiles to load first, and its newer methods for building levels on the GPU.
- **Datoviz:** how it draws text, handles deep zoom, and tests pictures across graphics cards.
- **Use.GPU:** its axes, its animation between layouts, and who uses it in production.
- **Everywhere:** we have run none of these programs. All speeds are the authors' own.

[ea-wgsl]: https://github.com/apple/embedding-atlas/blob/main/packages/component/src/lib/webgpu_renderer/program.wgsl
[ea-view]: https://github.com/apple/embedding-atlas/blob/main/packages/component/src/lib/embedding_view/EmbeddingViewImpl.svelte
[ea-canvas]: https://github.com/apple/embedding-atlas/blob/main/packages/component/src/lib/embedding_view/label_canvas.ts
[ea-327]: https://github.com/apple/embedding-atlas/pull/327
[ea-333]: https://github.com/apple/embedding-atlas/pull/333
[been]: https://cs.nyu.edu/visual/home/pub/infovis06.pdf
[esdt]: https://acko.net/blog/subpixel-distance-transform/
[rougier]: https://jcgt.org/published/0002/02/08/paper.pdf
[schutz19]: https://arxiv.org/pdf/1908.02681
[schutz21]: https://arxiv.org/pdf/2104.07526
[schutz22]: https://arxiv.org/pdf/2204.01287
[schutz23]: https://ar5iv.labs.arxiv.org/html/2302.14801
[bauer]: https://www.cg.tuwien.ac.at/research/publications/2025/BAUER-2025-PCW/BAUER-2025-PCW-.pdf
[vario]: https://repository.tudelft.nl/record/uuid:47f611c5-ecc0-4b6e-a1ea-81a074112728
[websplat]: https://arxiv.org/html/2602.03207
[mosaic]: https://arxiv.org/html/2507.19690v1
[dv-arch]: https://datoviz.org/explanation/architecture/
[dv-rc4]: https://github.com/datoviz/datoviz/blob/main/docs/releases/v0.4.0rc4.md
[diss]: https://www.cg.tuwien.ac.at/research/publications/2021/SCHUETZ-2021-DISS/SCHUETZ-2021-DISS-dissertation.pdf
[dv-ref]: https://github.com/datoviz/datoviz/blob/main/spec/release/GALLERY_REFERENCE_SCREENSHOTS.md
