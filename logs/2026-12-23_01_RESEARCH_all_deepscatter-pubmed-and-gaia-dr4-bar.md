---
log_id: 2026-12-23_01
date: 2026-12-23
type: RESEARCH
status: draft
scope: [all]
source_artifact: null
conversation_id: 475fe135-8f41-4759-abc6-a7d194872eea
---

# Deepscatter, the PubMed Map and Gaia DR4: the Bar a Successor Must Clear

> **Clean-room note (`AGENTS.md` §2):** Sources were README and documentation prose, `LICENSE`, npm metadata, issue text, papers, ESA pages, and the visible behaviour and file sizes of the live PubMed page. No Deepscatter or Quadfeather source file was opened. One research agent reported that the PubMed page exposed two short configuration values, and that one pull request description contained implementation-level names. Neither was recorded. Avoid pull request bodies in `nomic-ai/deepscatter`.

**Evidence labels**

- **[V]** Verified: passed a three-vote check, or was read twice independently at the primary source.
- **[M]** Measured in this session.
- **[S]** Single read of a source, not cross-checked.
- **[I]** Inference or arithmetic from the above.

---

## 1. Summary

1. **Gaia DR4 is out (2 December 2026).** The `v0.1.1` crucible used 1,348,176,623 DR3 rows. That is 74.4% of DR3 and 67.4% of the DR4 `gaia_source` table.
2. **Deepscatter looks dormant, is non-commercial, and never merged its WebGPU work.** Its "over a billion points" is a repository tagline with no published benchmark behind it.
3. **The PubMed map can be rebuilt from public data.** It is also the scale missing from our ladder: 20.7M rows, between LMSys (2.8M) and the 100M Gaia rung.
4. **ESA licenses Gaia data as CC BY-NC 3.0 IGO.** Our READMEs say only "attribution required".
5. **Build time grows faster than row count.** This is the main risk for a DR4 build.

---

## 2. Deepscatter

| Topic | Finding | Evidence |
| :--- | :--- | :---: |
| Rendering | WebGL through REGL. Most transforms run on the GPU, which is what allows animated transitions. | [V] |
| Data | One Apache Arrow Feather file per quadtree node, loaded on zoom, served from static hosting. Tiles are built by a separate Python tool, Quadfeather, with a default of 65,536 rows per tile. | [V] |
| Licence | CC BY-NC-SA 4.0. npm metadata said MIT from 2.1.0 (2022-03-14) until 2.10.0 (2023-04-11). The licence text shipped in those early versions was not checked, so the clean-room rule should stand for every version. | [V] |
| Status | Latest stable release 2.15.2 (2024-03-26). Last publish 3.0.0-next.51 (2025-05-29). Not archived. "Dormant" is an inference from about 19 months of silence. | [V] |
| WebGPU | Pull requests #175 to #183 were opened in December 2024 and were still open on 2026-12-23. | [V] |
| Scale | The README gives no frame rate, load time, points-drawn figure or mobile statement. | [V] |
| Open issues | NULL plotted as a real value, usually 0 (#55). Extra record batches in a tile silently dropped (#67). Single tiles above about 16M rows break rendering (#84). These date from 2022-2023 and current behaviour is unknown. | [V] |

---

## 3. PubMed Map (Replication Target)

**Data [V].** 20,687,150 papers. PubMedBERT embeddings (768 dimensions) reduced with t-SNE (openTSNE 0.6.0).

- Use **Zenodo v2, `10.5281/zenodo.7849020`** (CC BY 4.0). It has a 1.28 GB zip with PMID, title, journal, year, x/y, label and colour.
- The DOI printed in the paper (`7695389`) now resolves to v4, a different set of 23,389,083 papers.
- Not checked: whether CC BY 4.0 on the deposit clears third-party rights in the abstract text. Shipping titles and metadata without abstracts avoids the question.

**UX to match [V, from page prose].**

- Scroll-driven narrative that recolours the map by at least nine fields.
- Search, and highlighting of a pasted PubMed ID list.
- Hover card, and click-through to the PubMed record.
- Entrez queries by author or MeSH term, date and year range sliders, and a point-size control.
- Animated switch between the PubMedBERT and TF-IDF layouts.

**Live measurements [M]** (1024x768 CSS px, DPR 1.5, HTTP/2, home connection):

| | First view | After two zoom steps |
| :--- | ---: | ---: |
| Tiles fetched (one file each) | 24 | 63 |
| Compressed | 74.0 MB | 166.9 MB |
| Decoded | 207.7 MB | 471.7 MB |

- The last first-view tile finished at 4.76 s. Some tiles came from the browser cache, so a true cold visit would be slower.
- **Visible weakness:** detail arrives by quadrant, so a partly loaded map shows dense square blocks beside sparse ones.
- **Second weakness:** the page itself warns that users may need to zoom in to see all highlighted papers.
- Not measured: frame rate. The browser pane was hidden, which throttles animation.

---

## 4. Gaia (Stress Test)

**Ben Schmidt's demo.** `benschmidt.org` timed out on ports 80 and 443 on 2026-12-23 [M]. Files on that host were last archived on 2026-08-24 [S]. A July 2022 article says it plots "around one billion stars" [S], while a search summary of the page cites the 1.8 billion catalogue. The number actually tiled, the columns, projection, data volume and hosting are all **unknown**.

**ESA catalogue [V]:**

| | DR3 | DR4 |
| :--- | ---: | ---: |
| Full catalogue | 1,811,709,771 | 2,825,836,030 |
| `gaia_source` rows | 1,811,709,771 | 2,000,033,276 |
| Mean BP photometry | 1,542,033,472 | 2,074,863,154 |
| Mean RP photometry | 1,554,997,939 | 2,175,057,460 |
| Full astrometry (parallax) | 1,467,744,818 | 1,835,244,762 |
| Reliable radial velocity | 33,812,183 | 84,672,577 |

- "All of Gaia" is now ambiguous. In DR4, `gaia_source` (2.00B) is a high-quality subset of the full catalogue (2.83B).
- The DR4 photometry and astrometry counts belong to the all-source tables, not to `gaia_source`.
- ESA lists `gaia_source` at 586 GB and all of DR4 at about 400 TB. Its table page warns that the content may still change.
- Bulk files are VOParquet in 1,788 HEALPix partitions. The bulk size of `gaia_source` was not found.

**Data licence [V].** CC BY-NC 3.0 IGO, credit "ESA, Gaia DPAC". Any use that "directly or indirectly generates a financial gain" needs prior authorisation from ESA (`data.licences@esa.int`).

- `samples/*.arrowtiles` is untracked, so this repository does not redistribute Gaia data.
- A publicly hosted Gaia archive would redistribute it. Using one to promote a commercial `deepgraph` licence is a question for ESA.

---

## 5. Our Position (from `docs/BENCHMARK_v011_crucible.md`)

**DR4 projections [I].** The archive holds 25.3 bytes per star.

| Target | Rows vs. the 1.35B build | Archive size | Build time, constant throughput | Build time, observed trend |
| :--- | ---: | ---: | ---: | ---: |
| DR4 `gaia_source` | 1.48x | ~47 GiB | ~6 h | ~9 h |
| DR4 full catalogue | 2.10x | ~67 GiB | ~9 h | ~18 h |

Throughput fell from 643,273 rows/s at 100M to 228,138 at 500M and 89,094 at 1.35B. From 500M to 1.35B, rows grew 2.7x and time grew 6.9x, an exponent of about 1.95. The "observed trend" column extends that exponent. It rests on two points, so treat it as a warning and not a forecast. The cause has not been diagnosed.

**First view, not like for like [M/I].** PubMed transfers 74.0 MB across 24 files and includes title strings. Our Gaia overview transfers 49.95 MiB across 24 Range requests, or 2.53 MiB for the root tile alone. The datasets and columns differ, so a fair comparison needs PubMed built with `arrowtiles`.

---

## 6. Alternatives

| Tool | Published scale | Rendering | Licence | Evidence |
| :--- | :--- | :--- | :--- | :---: |
| Apple Embedding Atlas | "Up to a few million"; its paper reports 25 fps at 10M+ on an M1 Pro | WebGPU | MIT | [S] |
| regl-scatterplot | "Up to 20 million points", hardware dependent | WebGL | MIT | [S] |
| cosmos.gl | "Hundreds of thousands of points and links" simulated | WebGL 2 | MIT | [S] |
| deck.gl | 60 fps at about 1M; most layers crash between 10M and 100M | not checked | not checked | [S] |
| WizMap | "Millions" of embedding points | not stated in README prose | MIT | [S] |
| Potree | 18-billion-point example dataset (3D, multi-resolution) | WebGL | not checked | [S] |
| Nomic Atlas | "Tens of millions" of points | not checked | hosted service | [S] |

Among these, only Potree shows a billion-scale dataset, and it targets 3D scans. This list is not exhaustive.

**Correction to `2026-11-19_04`:** that log lists `cosmosgl/graph` as CC-BY-NC-4.0. Its README now says MIT. Cosmograph, the product built on it, is separate and its landing page states no licence.

**WebGPU reach**

- Default limits are 128 MiB per storage-buffer binding and 256 MiB per buffer [V: W3C draft and MDN agree].
- Can I use lists 86.74% of global usage as fully supported (November 2026) [S].
- Stable Firefox covers only Windows and Apple Silicon Macs. Linux and Firefox for Android are the main gaps [S].
- Only 74% of Android reports in Web3D Survey reach a 256 MiB binding [S].

---

## 7. Proposed Acceptance Criteria

| Criterion | Reference | Status |
| :--- | :--- | :--- |
| Like-for-like PubMed build, 20,687,150 rows | Zenodo v2 | Not built |
| First-view transfer below 74 MB with titles available on hover | Measured, §3 | Not tested |
| No quadrant-shaped density steps while loading | Observed, §3 | Not tested |
| Highlighted IDs visible at every zoom level | PubMed page caveat, §3 | Not checked in `deepgraph` |
| Layout-to-layout animated transition | PubMed page, §3 | Not checked in `deepgraph` |
| DR4 `gaia_source`, 2,000,033,276 rows | ESA, §4 | Not built |

**No published reference was found for** Deepscatter's time to first render, frame rate, points drawn per frame, tiled archive size, or tile build time and memory. Those baselines have to be measured.

---

## 8. Sources

- Deepscatter: <https://github.com/nomic-ai/deepscatter>, <https://github.com/nomic-ai/deepscatter/issues>, <https://registry.npmjs.org/deepscatter>
- PubMed: <https://static.nomic.ai/pubmed.html>, <https://pmc.ncbi.nlm.nih.gov/articles/PMC11240179>, <https://zenodo.org/records/7849020>
- Gaia: <https://www.cosmos.esa.int/web/gaia/dr4>, <https://www.cosmos.esa.int/web/gaia/dr4-stars>, <https://www.cosmos.esa.int/web/gaia-users/archive/release-notes>, <https://www.cosmos.esa.int/web/gaia-users/license>, <https://www.cosmos.esa.int/web/esdc/terms-and-conditions>
- Gaia demo (secondary): <https://googlemapsmania.blogspot.com/2022/07/a-billion-star-map-of-milky-way.html>
- Alternatives: <https://arxiv.org/html/2505.06386>, <https://github.com/apple/embedding-atlas>, <https://github.com/flekschas/regl-scatterplot>, <https://github.com/cosmosgl/graph>, <https://deck.gl/docs/developer-guide/performance>, <https://github.com/poloclub/wizmap>, <https://github.com/potree/potree>, <https://github.com/nomic-ai/nomic>
- WebGPU: <https://www.w3.org/TR/webgpu/>, <https://developer.mozilla.org/en-US/docs/Web/API/GPUSupportedLimits>, <https://github.com/gpuweb/gpuweb/wiki/Implementation-Status>, <https://caniuse.com/webgpu>, <https://web3dsurvey.com/webgpu/limits/maxStorageBufferBindingSize>
