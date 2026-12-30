---
log_id: 2026-12-30_02
date: 2026-12-30
type: AUDIT
status: completed
scope: [siftlabs, deepgraph, arrowtiles]
---

# Review of the second round of SiftLabs fixes (step 0) and its next steps

Follow-up to `2026-12-29_04`. I ran my own copy of the prototype on other ports, with my own steps and tables, and compared the counts with DuckDB. Antigravity's folder and its running pages were not touched.

Picture (local only): `logs/assets/2026-12-30_siftlabs_third_check.png`.

## Short answer

Four of the five fixes work. The fifth, the notebook with several tabs, works only if the tabs show different tables. With the same table in two tabs, the button "Use this tab" gives the notebook the other tab's rows. This should be fixed before the design work starts.

## The five fixes

| Point | Result |
| --- | --- |
| 1. Quick second click | Fixed. 11 cases on a normal and 9 on a slowed network (150 ms delay, 4 MB/s), with 0 to 1,500 ms between clicks. Button, picture and names agreed every time. A box drawn afterwards had 165,076 rows, the same as DuckDB |
| 2. Selection from the bars on the map | Fixed. 23,787 rows circled in a bar, 23,787 lit on the map. On a fresh map the page says how many are missing |
| 3. Click on a table row | Fixed. The selection stays at 23,787. The ring sits at the coordinates in the source table, moves along into the bars and other groupings, and a second click removes it |
| 4. Small charts and ranges | Fixed for ordinary columns: evenly spread values give even bars, ranges run from low to high, outliers come last. Small faults below |
| 5. Notebook and tabs | Only with different tables, see problem 1 |

Nothing older broke: a box of 159,943 rows (DuckDB: the same) stayed through two groupings, "Same length", map, zoom and back. First click on Wafer Bars: ready in 0.6 to 0.7 s, with a selection in 1.1 s. Half of the frames during the move took 4 ms or less, the longest 71 ms.

## What is still wrong

**1. Two tabs with the same table share one selection.** Tab 1 had chosen "Greetings" (30,847 rows), tab 2 "Code & files" (315,904 rows). Then in tab 1, without any quick clicking:

- "Use this tab" hides the notice, but the notebook keeps the 315,904 rows of tab 2. Above it the page says "selected = 30,847".
- "Full-screen table" shows 220 rows of "Code & files" under the headline "30,847 messages". They stay after going back to the small table.
- If a second tab is only opened, the full-screen table of tab 1 shows rows from the whole table.
- If both tabs select within 0.2 s, tab 1 lights the dots of tab 2 (12 of 12 tries). From 0.4 s on this did not happen.

Cause: `server.py` keeps the current selection once per table (`ws.active_selected_u32_bytes`, `active_pred_sql`), not once per tab. The tab number is already sent with every request, but only used for the notice. Antigravity's test used two different tables, so it could not see this.

**2. Some selections are refused, and the page says nothing.** 5 of 413 selections in a rapid test ended in a server error, and once a table did not open. The server replaces the small file it shares with the notebook, and Windows forbids that while the notebook reads it (`PermissionError` at `os.replace` in `_write_marimo_selection_bridge`). The old selection stays on the screen without a message. The previous version replaces the file in the same way, so this is not new.

**3. A circle inside a bar picks an arbitrary group.** Inside one colour the dots follow their order in the file. On the map, a circled piece of a bar therefore appears as square patches. A person will take it for a meaningful group. This is a design matter, see below.

**Small:**

- A number column with an infinite value stops the whole table from opening. The previous version did the same.
- Limits are not always round: income "20,019.1 – 25,016.4", a range ending at "-0.000514" instead of 0.
- Years appear as "1,990 – 1,993" and as groups "1990.0".
- A column with only very small values (below 0.000001) gets a single range, "0+".

## Suggested fixes

1. Keep the selection per tab and table on the server. Rows, row numbers and "Use this tab" read the selection of the tab that asks.
2. Retry the file replacement a few times, and show a short message if a selection fails.
3. Leave infinite values out of the ranges and count them as "Not a number".

**Done when** (my own proposals): two tabs, same table, different selections: "Use this tab" gives the notebook exactly the count shown on the page, and the full-screen table holds only selected rows, in both tabs and in turn. 500 rapid selections with the notebook open: none refused.

## Open question: a selection on a fresh map

Antigravity asks whether to keep the notice or load the missing dots in the background. My advice: load them. The same box lit 13,272 dots on a fresh map and 159,943 after one visit to the bars. The same selection should not look twelve times as dense because of what was clicked before. All dots of LMSys are only 14 MB. For very large tables a limit is needed, and there the notice stays.

This also matters before the function moves into deepgraph: all selected dots are drawn, but only a sample of the others (458,389 of 2,835,490). As a highlight that is fine. It must not be read as density.

## On the next steps

Agreed: settle the design in the prototype first, then release ArrowTiles 0.2 and deepgraph 0.3, and only then create a SiftLabs repository. Each release and the repository need the owner's yes. My changes to the order:

1. Fix problems 1 and 2 first. They are small, and wrong rows in the notebook are the worst kind of fault for this tool.
2. The owner tries it with a table of their own. So far only the two agents have used it.
3. Design: the toolbar and the place of marimo as sketches first. Dots gathered at the start, one dot per row, and "Same length" can only be judged with real dots, so directly in the prototype.
4. When dots are gathered, also give the rest of the bar an order that means something, for example by a number column. That solves problem 3. To decide: do selected dots gather once per bar or once per colour? I suggest once per bar, because then the share can be read directly.
5. After that, dragging over a small chart and searching text. Views with two groups come later.
6. Before calling the size risk answered: test 30 million rows. LMSys needs 14 MB for the bars, so 30 million rows need about 145 MB (calculated, not measured).

## Not checked

Tables larger than LMSys, the invoices example, more than three tabs, and the frame rate with a real screen (my browser had none).
