---
log_id: 2026-12-30_09
date: 2026-12-30
type: AUDIT
status: completed
scope: [deepgraph, arrowtiles]
---

# Review of `61f5fd5` and `2ac5e92`: Part 3 is cleared, the first split of Part 4 only moved code

Follow-up to `2026-12-30_08`. I ran the commits in my own copies. The deepgraph folder was only read.

## Short answer

Both corrections are in, so Part 3 is cleared. The split of `workerCodec.ts` changed nothing but the place of the code. Part 4 can go on in the same style, with one change to my own plan: most of the roughly 70 `private` markers cannot come back (see "For the next files").

## The two corrections (`61f5fd5`)

- Missing values are quiet grey again, and `opticalTone` given at the start opens the new look. The source is the same as my trial copy from the last review, and so are the seven pictures concerned.
- The new tests catch the faults. The unit test fails on `8d28320`, and the browser test fails when the light colour is put back.

## The split (`2ac5e92`)

I took the old file and the five new files apart with the TypeScript parser and compared them piece by piece.

- 104 pieces before, 104 after, all identical to the character, comments included. Nothing is missing or there twice, and the order inside each file is kept.
- Four pieces are now exported so that the new files can share them. No caller had to change.
- 45 values and 24 types are exported, as before. The report says 13 types, which is a counting mistake.
- No circular imports.
- `dist/index.js` has the same size to the byte (369,807, 106.83 KiB packed). The worker file grew by 12 bytes.

## Tests

- Type check, check of the published types, builds, 83 of 83 unit tests. Python 17 pass, 1 skipped. Browser tests 40 pass, 1 skipped. The three tests with the 1.35 billion star file pass.
- 66 pictures against `8d28320`: 57 identical, 7 differ because of the two corrections, 2 differ by 1 of 255 steps in at most 34 pixels.
- 28 Gaia pictures: 24 identical, 4 differ by 1 of 255 steps. The same four differ in the same way when one version is drawn twice.
- Speed, plugged in this time: no difference to `b3c379f` beyond the noise. Middle value per frame on the LMSys file, both versions: whole view 9 to 10 ms, 3.6x 12 to 18 ms, 8x 16 to 31 ms, with some 8x runs of both versions around 50 ms.

## An older fault, found now

`getDensityInfo()` can be wrong for one frame. After "less detail" (`detailOffset: -2`) together with another change, the first new frame showed 21% to 53% too little light, while `getDensityInfo()` already gave the final answer. The next reading was right. I saw it on two tables.

With the same clicks `8d28320` shows the same two wrong moments on the shop table, so neither commit caused it. My last review said "none wrong", which was true for its 847 moments but not in general. I did not look for the cause. It should be fixed after Part 4, because Part 4 must not change behaviour.

## For the next files

**The `private` markers.** My plan says to put back roughly 70. They were removed because functions moved out of the classes need these members: 35 in `PMTilesClient` and 38 in `ViewerLayer` are used only by such functions. TypeScript does not let an outside function use a private member. Splitting further needs more such functions, so both goals cannot be met. Splitting is worth more. None of these inner members appear in the published types, so users do not see them.
- Put `private` back only where nothing outside the class uses the member. I found five candidates: `onTileLoaded` and `isAreaRpcInFlight` in `PMTilesClient`, `activeLoadController`, `hoverAbortController` and `clickAbortController` in `ViewerLayer`.
- Functions that users call, such as `getViewport` or `getSelectedRowIds`, must stay open, even if no file in the repository calls them.
- Mark the members that only the moved functions need `/** @internal */`.

**`ComputeRasterizer.ts` (3,322 lines) next.** 1,687 lines are shader text. Moving that text to its own files halves the file. Proof: collect the final text of every shader handed to the graphics card before and after, it must be identical.

**`PMTilesClient.ts` (4,606 lines).** The class alone has 3,253 lines, so moving only the 25 functions outside it (1,067 lines) is not enough to get below 3,000. Some larger methods must move too.

**`ViewerLayer.ts` (3,361 lines).** 22 functions outside the class have 762 lines. Moving them is enough.

**`AGENTS.md` of deepgraph** still names only `workerCodec.ts` in the file tree and in the rule about demo code. Both need `src/worker/`.

Picture, local only: `logs/assets/2026-12-30_deepgraph_part4_first-split_check.png`
