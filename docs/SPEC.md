# ArrowTiles Format Specification (`v0.1`, draft `v0.2`)

**Status:** `v0.1` (2026-11-21). `v0.2` is a **draft** (2026-12-26): the Python reader and validator implement it, and the builder writes it with `--format 0.2`. The default is still `v0.1`.  
**License:** Apache License 2.0 (see [`../LICENSE`](../LICENSE)).  
**Media Type Profile:** PMTiles v3 (`TileType = Unknown`, `TileCompression = Zstd`) with schema-stripped Apache Arrow IPC `RecordBatch` payloads.

Sections 1 to 6 describe `v0.1`. Section 7 describes `v0.2` and lists every rule it changes; all other rules of sections 1 to 6 apply to `v0.2` too.

---

## 1. Identity & Container Profile

An `.arrowtiles` file **MUST** be a spec-valid **PMTiles v3** archive (`bytes 0..7 == "PMTiles"`, `SpecVersion == 3`) satisfying:

| PMTiles v3 Header Field | Required Value | Notes |
| :--- | :--- | :--- |
| `TileType` (`byte 99`) | `0x00` (`Unknown`) | Custom columnar Arrow IPC payload profile. |
| `TileCompression` (`byte 98`) | `0x04` (`Zstd`) | Every tile payload is a single Zstd frame. Writers **SHOULD** add the frame's 4-byte content checksum so that readers notice a damaged tile. |
| `Clustered` (`byte 96`) | `0x01` (`true`) | Tiles written in strictly ascending PMTiles Hilbert `tile_id` order. |
| `MinZoom` (`byte 100`) | `0` | Root overview level is always `0`. |
| `MaxZoom` (`byte 101`) | `actual_max_z` ($0 \le z \le 20$) | Deepest non-empty zoom level actually written (including any leaf spill levels above `nominal_max_zoom`). |

The PMTiles JSON metadata object **MUST** include:
- `"format": "arrowtiles"`
- `"version": "0.1"` (`"<major>.<minor>"`)
- `"tiling": "quadtree-2d"` *(writers **SHOULD** emit `"tiling": "quadtree-2d"` in `v0.1`; omitted `"tiling"` in existing `v0.1` files defaults to `"quadtree-2d"`, and `v0.1` readers **MUST** reject any present value other than `"quadtree-2d"` so future 2.5D/octree spatial schemes fail fast with a clear diagnostic)*

Optional feature negotiation key:
- `"required_features": []` *(optional `string[]`, `[]` or omitted in `v0.1`; reserves explicit capability negotiation so future archives requiring reader support for new features fail fast in older readers)*

**Version, Feature & Tiling Handling:**
- Compliant readers **MUST** reject files whose `"format"` is not `"arrowtiles"` or whose `"version"` is not a valid `"<major>.<minor>"` integer pair.
- Readers **MUST** reject archives whose `major` version is unknown (in `0.x`, `major != 0`). **While `major == 0`, readers MUST also reject archives whose `minor` version exceeds the highest minor version they implement** (`v0.1` readers accept `"0.0"` and `"0.1"`, and **MUST** reject `"0.2"` or higher with a clear diagnostic).
- When `"required_features"` is present, it **MUST** be a JSON array of strings, and readers **MUST** reject any archive listing an unrecognized feature identifier (in `v0.1`, any non-empty feature string **MUST** be rejected).
- When `"tiling"` is present, `v0.1` readers **MUST** reject any value other than `"quadtree-2d"`.
- Legacy pre-spec archives lacking `"format"`/`"version"` **MAY** be opened in compatibility mode with a diagnostic warning.

---

## 2. Tile Payload & Arrow IPC Framing

1. **Shared Schema (`"arrow_schema"`):** Stored once in metadata as a Base64-encoded Apache Arrow IPC Stream **`Schema` message only** (`[0xFFFFFFFF][metadata_len_le32][Schema FlatBuffer + 8-byte padding]`), **without** an end-of-stream (`EOS`) marker, satisfying `decoded_len % 8 == 0`.
2. **Tile Payload:** Each tile's uncompressed payload **MUST** consist of a single Arrow IPC **`RecordBatch` message** (`BodyCompression = None`, little-endian, 8-byte aligned buffers) followed by the 8-byte `EOS` marker (`0xFFFFFFFF 0x00000000`), starting with continuation bytes `0xFFFFFFFF`. Empty (`0`-row) tiles **MUST NOT** be written.
3. **Stream Reconstruction:** Concatenating `base64_decode(arrow_schema) || zstd_decompress(tile_bytes)` yields a complete, valid Arrow IPC Stream containing one `RecordBatch`.
4. **No Dictionary Messages:** `DictionaryBatch` IPC messages and Arrow `DictionaryType` columns **MUST NOT** appear in `v0.1`. Categorical columns **MUST** be stored as unsigned integer codes (`UInt8` for $1 \dots 256$ categories; `UInt16` for $257 \dots 65,535$ categories) with missing values encoded exclusively in the Arrow validity bitmap (`nullBitmap`) and category labels stored once in `stats[col].categories`.
5. **Compressed Tile Size Limits:** Individual compressed tiles **SHOULD** remain below `16 MiB` (`16,777,216` bytes, validator warning) and **MUST NOT** exceed `64 MiB` (`67,108,864` bytes, validator error in `v0.1`; warning in `v0.0` compatibility mode). Validators **MUST** report `max_compressed_tile_bytes`.

---

## 3. Coordinate Model & Y-Axis Direction

1. **Source Bounds:** Metadata **MUST** declare `"bounds": {"min_x": <f64>, "max_x": <f64>, "min_y": <f64>, "max_y": <f64>}` in source data units (`span_x = max_x - min_x`, `span_y = max_y - min_y`, substituting `1.0` if `span == 0`).
2. **Normalization (`[0, 1]^2`) & Top-Down Y Convention:**
   - $x_{\text{norm}} = \text{clamp}\!\left(\frac{x - \text{min\_x}}{\text{span\_x}},\, 0.0,\, 1.0\right)$ (`0.0` = `min_x`/left, `1.0` = `max_x`/right).
   - $y_{\text{norm}} = \text{clamp}\!\left(\frac{\text{max\_y} - y}{\text{span\_y}},\, 0.0,\, 1.0\right)$ (**top-down**: `0.0` = `max_y`/top, `1.0` = `min_y`/bottom), matching PMTiles tile row `ty` (`0` at top, $2^z - 1$ at bottom).
3. **Tile & Sub-Tile Encoding:** At zoom $z \in [0, 20]$ ($N_z = 2^z$), tile coordinates are $t_x = \min(\lfloor x_{\text{norm}} N_z \rfloor, N_z - 1)$ and $t_y = \min(\lfloor y_{\text{norm}} N_z \rfloor, N_z - 1)$, addressed by PMTiles v3 Hilbert `tile_id` ($\text{tid}_z = \frac{4^z - 1}{3} + h_z$, where $h_z = h_{20} \gg (2(20 - z))$ and $\text{tid}_{z-1} = (\text{tid}_z - 1) \gg 2$ for $z \ge 1$). Every tile **MUST** include non-nullable columns:
   - `x_u16: UInt16` = $\text{round}((x_{\text{norm}} N_z - t_x) \cdot 65535)$
   - `y_u16: UInt16` = $\text{round}((y_{\text{norm}} N_z - t_y) \cdot 65535)$
   - `z: UInt8` = $z$

   Writers **SHOULD** place `row_id`, `x_u16`, `y_u16`, `z` first, in that order. Readers **MUST** find columns by name, not by position.
4. **Coordinate Decoding:**
   $$\hat{x}_{\text{norm}} = \frac{t_x + x_{\text{u16}} / 65535.0}{2^z}, \qquad \hat{y}_{\text{norm}} = \frac{t_y + y_{\text{u16}} / 65535.0}{2^z}$$
   $$\hat{x} = \text{min\_x} + \hat{x}_{\text{norm}} \cdot \text{span\_x}, \qquad \hat{y} = \text{max\_y} - \hat{y}_{\text{norm}} \cdot \text{span\_y}$$
   Maximum quantization error per axis at zoom $z$ is $\frac{\text{span}}{2 \cdot 65535 \cdot 2^z}$.

---

## 4. Row Identity (`row_id`) & Completeness

1. **Required Column:** Every tile **MUST** contain non-nullable `row_id: UInt64`, globally unique across the archive.
   - If a source identifier column is specified (`--id-col`), it **MUST** be unique and non-null `UInt64` (or lossless non-negative integer cast to `UInt64`).
   - For Parquet file/glob inputs without `--id-col`, the writer sorts resolved file paths lexicographically, computes contiguous per-file row offsets `file_base_offset` from Parquet metadata, and assigns `row_id = file_base_offset + file_row_number` (`0 .. input_rows - 1`).
   - Custom SQL query callers (`build(input_query=...)`) **MUST** supply an explicit deterministic `id_col`.
2. **Completeness, Non-Finite Coordinates & Dropped Columns:** Rows where source `x` or `y` is `NULL`, `NaN`, or `±Infinity` **MUST** be excluded and counted in metadata `"dropped_rows"` ($\ge 0$). A builder **MAY** also drop rows equal to another row in every source column except the row id, keeping the lowest `row_id` and counting the rest in `"dropped_rows"`. Source columns that are not stored in the archive count too: rows that differ in any of them **MUST NOT** be dropped. Every remaining valid row (`"total_rows"`, $\ge 0$) **MUST** appear in **exactly one** tile:
   $$\sum_{t \in \text{tiles}} \text{num\_rows}(t) = \text{total\_rows}, \qquad \text{total\_rows} + \text{dropped\_rows} = \text{input\_rows}.$$
   Writers that automatically omit unrequested columns (such as high-cardinality string columns with `distinct > max_categories` or framework index artifact columns matching `__index_level_<N>__`) **MUST** record their names in metadata `"dropped_columns": ["...", ...]` (`[]` when none were dropped).

---

## 5. Capacity, Leaf Spillover & Sampling Contract

Metadata **MUST** record `"nominal_max_zoom"` (`u8`), `"tile_capacity"` (`u32`, applied at $z < \text{nominal\_max\_zoom}$), `"max_tile_rows"` (`u32` $\ge \text{tile\_capacity}$, hard leaf cap applied at $z \ge \text{nominal\_max\_zoom}$), and `"sampling"` (`"proportional"` or `"even_coverage"`):

1. **Leaf Spillover ($z \ge \text{nominal\_max\_zoom}$):** Tiles at `nominal_max_zoom` accept up to `max_tile_rows` points; overflow rows spill into finer child tiles up to $z = 20$. If a $z = 20$ tile still exceeds the configured `max_tile_rows` (exact-duplicate coordinates), the writer **MUST** fail with the overflow count unless `--allow-oversize-leaves` is enabled, in which case metadata `"max_tile_rows"` records the actual maximum row count across all written tiles.
2. **Sampling Modes & Priority Invariant:** Let valid rows be strictly ordered by `(priority_key, row_id ASC)` from highest to lowest priority; rows within every tile **MUST** preserve this order:
   - **`"proportional"`:** Every zoom $z < \text{nominal\_max\_zoom}$ admits up to `tile_capacity` rows per tile ($z \ge \text{nominal\_max\_zoom}$ admits up to `max_tile_rows`). *Contract:* For every full tile $T$ at zoom $z$, every row in $T$ has higher priority than every row in any descendant tile $T' \subset T$ ($z' > z$).
   - **`"even_coverage"`:** Zoom levels $z \le 6$ with $z < \text{nominal\_max\_zoom}$ partition each tile into a $G \times G$ sub-grid (`"grid_size": G` in metadata, $16 \le G \le 512$) admitting **at most 1 row per `(z, tile, gx, gy)` cell**; levels $7 \le z < \text{nominal\_max\_zoom}$ use `tile_capacity`, and $z \ge \text{nominal\_max\_zoom}$ use `max_tile_rows`. *Contract:* At $z \le 6$ with $z < \text{nominal\_max\_zoom}$, the row in cell $(z, T, g_x, g_y)$ has higher priority than every row in any descendant tile $T'$ ($z' > z$) falling within that cell; otherwise, the per-tile contract holds.

---

## 6. Priority, Statistics, View Hints & Reserved Names

1. **Priority (`"priority"`):** Required metadata object:
   - Seeded random (default when unspecified): `{"kind": "random", "seed": <int>}` ranked by portable `splitmix64(row_id, seed) ASC, row_id ASC` in unsigned 64-bit wrapping arithmetic (`seed_u64 = seed & 0xFFFFFFFFFFFFFFFF`; `z0 = row_id + seed_u64 + 0x9E3779B97F4A7C15`; `z1 = (z0 ^ (z0 >> 30)) * 0xBF58476D1CE4E5B9`; `z2 = (z1 ^ (z1 >> 27)) * 0x94D049BB133111EB`; `out = z2 ^ (z2 >> 31)`).
   - Column order: `{"kind": "column", "column": "<name>", "order": "asc" | "desc"}` (`NULL`/`NaN` sorted last, ties broken by `row_id ASC`).
2. **Statistics (`"stats"`, `"tile_stats"`):**
   - `"stats"`: per-column map computed over **finite non-null** values only (RFC 8259 JSON; `NaN`/`Infinity` forbidden):
     - Numeric: `{"type": "numeric", "min": <f64>, "max": <f64>, "null_count": <u64>}` (writers **MAY** downcast in-range `Float64` payload attribute columns to `Float32` unless explicit `Float64` retention is requested, while preserving `Float64` precision for coordinate normalization and priority sorting).
     - Categorical: `{"type": "categorical", "categories": ["...", ...], "null_count": <u64>}` (every non-null integer code $k$ **MUST** satisfy $0 \le k < \text{len}(\text{categories})$, mapping $k \mapsto \text{categories}[k]$).
   - `"tile_stats"`: reserved optional key in metadata JSON (`null` or omitted in `v0.1`; reserved for a compact tile-indexed min/max summary directory so tile payloads stay pure Arrow IPC).
3. **Optional View Hints (`"view"`):** Optional metadata object (`colorField`, `colorMin`, `colorMax`, `sizeField`, `sizeMin`, `sizeMax`, `colorScale`, `preserveAspect`, `mode`). Readers **MUST NOT** require `"view"`. Viewers rendering categorical columns **MUST** treat `NULL`/`NaN` values as missing (never category `0`) and **SHOULD** provide at least a 64-color palette with deterministic wrap/hue-hashing above 64 categories.
4. **Reserved Identifiers & Future Extensions:**
   - **Reserved Columns:** `row_id`, `x_u16`, `y_u16`, `z`, `final_tile_id`, and prefix `__at_*` (writers **MUST** reject colliding user columns unless `row_id` is passed via `--id-col`).
   - **Reserved Metadata Keys:** `format`, `version`, `tiling`, `required_features`, `arrow_schema`, `bounds`, `priority`, `sampling`, `grid_size`, `nominal_max_zoom`, `tile_capacity`, `max_tile_rows`, `total_rows`, `dropped_rows`, `dropped_columns`, `stats`, `tile_stats`, `view`, `layers`, `edges` (writers **MUST** error on unparseable custom metadata JSON or reserved-key collisions).
   - **Keys used by `v0.2` (§7):** `lanes`, `area`, `groups`, `block_rows`. `v0.1` writers **SHOULD NOT** use these names for anything else.
   - **Dropped plans:** `"layers"` (column groups in extra files beside the archive) and `"tile_stats"` grids. Lanes and stored sums (§7) do both jobs inside one file. Both keys stay reserved and unused.
   - **Reserved Concept (Named Only):** `"edges"` (graph links).

---

## 7. Version 0.2 (Draft): Lanes, Tables Without a Map, Stored Sums

A `v0.2` archive is still one PMTiles v3 file. It stores each column (or small group of columns) separately, so a viewer downloads only the columns it draws. It can also hold tables that have no map, and counts and sums that describe the rows a viewer has not loaded.

### 7.1 Identity

- `"version": "0.2"`, and `"required_features"` **MUST** contain `"lanes"`. No other feature is defined. Additions that a viewer can ignore do not appear there (§7.7).
- `"tiling"` is **required**: `"quadtree-2d"` (a map, §3 to §5) or `"rows"` (no map, §7.4).
- `"arrow_schema"` **MUST NOT** be present. Each lane has its own schema.
- `MinZoom` is `0`. `MaxZoom` is the deepest zoom level that holds rows, **not** the zoom level of the largest piece number. PMTiles libraries refuse z/x/y lookups above `MaxZoom`, so readers **MUST** look piece numbers up in the directory, and **MUST NOT** turn the number of a lane above `0` into z/x/y.

### 7.2 Lanes

```json
"lanes": [
  {"name": "place", "kind": "columns", "schema": "<base64 Arrow schema>"},
  {"name": "phot_g_mean_mag", "kind": "columns", "schema": "...", "packing": "delta-shuffle"},
  {"name": "area.by_mag", "kind": "area", "schema": "...", "packing": "delta-shuffle"},
  {"name": "groups.model", "kind": "groups", "schema": "..."}
]
```

1. **Piece numbers.** The piece of tile `t` (PMTiles tile id) in lane `g` (position in `"lanes"`, from `0`) has the PMTiles id `g * 2^41 + t`. An archive has 1 to 2,048 lanes. In JavaScript, multiply by `2 ** 41`; bit shifts work on 32 bits only.
2. **Order.** Pieces are written in ascending id order: lane by lane, and by tile inside a lane. Neighbouring tiles of one lane are then neighbours in the file, and readers **SHOULD** fetch them with one Range request of at most 8 MiB.
   - Pieces with the same bytes **MAY** be stored once. Their directory entries then point to the same place, which can lie far back in the file or in another lane, or one entry covers several ids (`run_length` above `1`). Small summary pieces often repeat.
   - Readers **MUST** take the offset and length of every piece from the directory, join requests by offset and not by id, and fetch a piece that lies far away on its own.
3. **Payload.** Each piece follows §2 with its lane's `"schema"` in place of `"arrow_schema"`. The Zstd content checksum is **required**.
4. **Names** are unique, for people to read. The meaning of a lane comes from its `"kind"`: `"columns"`, `"area"` (§7.5) or `"groups"` (§7.6). Other kinds may be added to `v0.2` later (§7.7). Only this document defines kinds.
   - **Unknown kinds.** Readers **MUST** skip a lane whose `"kind"` they do not know, and **MUST NOT** reject the archive because of it. They **MUST NOT** check its `"schema"`, its `"packing"` or its pieces, because the rules below do not have to hold for it. Validators **SHOULD** warn.
   - A skipped lane keeps its position `g`, so the piece numbers of the lanes after it stay the same.
   - Every lane, known or not, **MUST** have a unique `"name"` and a non-empty `"kind"`, **MUST** use only piece numbers from `g * 2^41` to `(g + 1) * 2^41 - 1`, in ascending order, and **MUST** store its pieces as Zstd data, because the PMTiles header says so for the whole file. A piece may be several Zstd frames in a row, and one directory entry may cover many ids.
5. **Column lanes.**
   - A column name appears in exactly one column lane. `row_id` is required (§4).
   - Every tile that holds rows **MUST** have a piece in **every** column lane. All pieces of a tile have the same rows in the same order: highest priority first (§5.2).
   - On a map, `x_u16` and `y_u16` are together in one lane. There is no `z` column, because the tile's own zoom level gives it.
   - By default a writer **SHOULD** use one column per lane.
6. **Packing.** A lane **MAY** have `"packing"`: `"shuffle"` or `"delta-shuffle"`. Without it, nothing is packed. In a lane of a known kind, readers **MUST** reject any other value.
   - Packing rearranges bytes before Zstd, so that Zstd finds more that repeats. Nothing is rounded, and no size changes: the Arrow message is the same except for the bytes in the value buffers.
   - It applies to every column of the lane whose values are whole numbers, floating-point numbers, dates, times, timestamps or durations of $w = 2$, $4$ or $8$ bytes. Other columns, and all validity buffers, stay as they are.
   - `"shuffle"`: in a column of $n$ values, byte $b$ of value $i$ (both from `0`, lowest byte first) is stored at position $b \cdot n + i$.
   - `"delta-shuffle"`: first replace every value by its step from the one before, then shuffle. Read the bits of value $i$ as an unsigned whole number $a_i$ of $w$ bytes, with $a_{-1} = 0$. All steps wrap around at $2^{8w}$. With $d_i = a_i - a_{i-1}$, store $z_i = 2 d_i$ if $d_i < 2^{8w-1}$, and $z_i = 2 (2^{8w} - d_i) - 1$ otherwise.
   - To undo it, collect the bytes of each $z_i$, then $d_i = (z_i \gg 1) \oplus (0 - (z_i \mathbin{\&} 1))$ and $a_i = a_{i-1} + d_i$. In JavaScript, `| 0` keeps 32-bit steps whole.
   - Writers set values under a null to zero before packing.
   - Writers **SHOULD** use `"delta-shuffle"` for the column that the rows are sorted by, for grid lanes (§7.5) and for group lanes (§7.6), and `"shuffle"` for other numbers. Places (`x_u16`, `y_u16`) gain less than 1%.

### 7.3 Stored values are the only input

Counts, sums and cells **MUST** be computed from the values as they are stored in the tiles, never from the source values. This includes rounded places and numbers stored as `Float32`. A viewer subtracts the rows it has loaded from the stored sums, and it only knows the stored values. A writer that mixes the two makes a row count in one cell and be subtracted from the next.

### 7.4 Tables Without a Map (`"tiling": "rows"`)

1. Rows are cut into **blocks** `0, 1, 2, ...`. The block number is the tile id. `"block_rows"` (`u32`, at least `1`) is required. Every block except the last has exactly `block_rows` rows.
2. `"priority"` **MUST** be `{"kind": "random", "seed": <int>}`. Rows are ranked as in §6.1, and block `b` holds ranks `b * block_rows` to `(b + 1) * block_rows - 1`. The first blocks are therefore a fair sample of the whole table.
3. Inside a block, rows **MAY** be in any order that is the same in every lane. Sorting by the group columns makes the file smaller. Readers **MUST** load whole blocks if they want a fair sample.
4. `x_u16` and `y_u16`, `"bounds"`, `"sampling"`, `"grid_size"`, `"nominal_max_zoom"`, `"tile_capacity"`, `"max_tile_rows"` and `"area"` **MUST NOT** be present.
5. `MaxZoom` is the zoom level of the last block number, read as a PMTiles tile id.

### 7.5 Counts and Sums per Area (`"area"`, optional, maps only)

For each tile, a grid of small cells with the number of rows in each cell and the sums of chosen columns. They cover **every row in the tile's area, from all zoom levels**: tiles above it, the tile itself, and tiles below it. The viewer subtracts what it has loaded. What remains is what is hidden.

```json
"area": {
  "cells": 32,
  "grids": [
    {"lane": 9, "sums": [{"name": "teff_gspphot", "column": "teff_gspphot", "lane": 10}]},
    {"lane": 11, "split": {"column": "phot_g_mean_mag", "step": 2}, "sums": [
      {"name": "flux_g", "weight": {"column": "phot_g_mean_mag", "pow10": -0.4}, "lane": 12},
      {"name": "flux_g*bp_rp", "column": "bp_rp", "weight": {"column": "phot_g_mean_mag", "pow10": -0.4}, "lane": 13}
    ]}
  ]
}
```

1. **Which tiles.** Exactly the tiles that have at least one deeper tile with rows below them. A tile without deeper tiles hides nothing.
2. **Cells.** `"cells"` ($C$) is a power of 2 from 2 to 256 ($C = 2^q$), so a grid splits evenly into the four child tiles.
3. **The cell of a row.** For a row stored in tile $(z, t_x)$ with `x_u16` $= u$, and sums of zoom level $a$, let $e = a + q - z$:
   $$g_x = \begin{cases} t_x \cdot 2^e + \min\!\left(2^e - 1,\; \left\lfloor \frac{u \cdot 2^e}{65535} \right\rfloor\right) & e \ge 0 \\ \lfloor t_x / 2^{-e} \rfloor & e < 0 \end{cases}$$
   The row belongs to the area tile $\lfloor g_x / C \rfloor$ and to column $c_x = g_x \bmod C$. The same holds for $y$, and $\text{cell} = c_y \cdot C + c_x$. Use whole numbers or `Float64`; the product does not fit in 32 bits at large $e$.

   The $\min$ matters. A row at $u = 65535$ lies exactly on the edge of its tile, and without it the row falls into the neighbouring tile's area.
4. **Grid lane** (`"lane"` of a grid). One row per cell that is not empty, sorted by `range` (if any), then `cell`:
   - `range: Int16` only with `"split"`: $\lfloor v / \text{step} \rfloor$ in `Float64`, where $v$ is the row's value in the split column. Missing values have a null `range`, sorted last. `"step"` is a number above `0`, large enough for every `range` to fit in `Int16`. Validators check this with the column's `min` and `max` in `"stats"`, which needs no rows.
   - `cell: UInt16`, not null.
   - `n: UInt32`, not null, at least `1`: rows in the cell.
5. **Sum lanes** (`"lane"` of a sum). The same rows in the same order as the grid lane. The columns used must be numeric and stored in the archive. A value is *missing* if it is null, `NaN` or infinite.
   - `sum: Float32` or `Float64`, not null: $\sum w \cdot v$ over the rows where `"column"` and the weight are not missing. Without `"column"`, $v = 1$. Without `"weight"`, $w = 1$. Writers add up in `Float64` and round once. The result **MUST NOT** depend on the order of the input rows: for example, add tile by tile in the order of the archive. Use `Float64` for `sum` if a sum may be too large or a weight too small for `Float32`.
   - `n: UInt32`: the number of those rows. Required if any stored row is missing one of them. If it is left out, no row is, and the grid's `n` holds.
   - `weight`, same type as `sum`: $\sum w$ over those rows. Only for sums with both `"column"` and `"weight"`, and required there unless no stored row is missing `"column"` and the grid also has the sum of the same weight without a column. Dividing by the weight of rows that have no value would pull averages towards zero.
6. **Weights** are `{"column": c}` ($w$ = the value) or `{"column": c, "pow10": k}` ($w = 10^{k \cdot \text{value}}$). They are measurements, such as light from a magnitude. Display choices (brightness curves, limits, colours) **MUST NOT** be stored.
7. **When to split.** A viewer that limits how bright one row may be drawn needs to know how bright the hidden rows are. Split such sums by that column. For Gaia, 2 magnitudes is enough. Weighted averages drawn with that light, such as colour, belong in the same split grid.
8. **What to store.** Writers **SHOULD** store the row counts of every map, in a grid without `"split"`, and in the same grid the sums of the number columns that a viewer may draw. Without them a viewer can only show the rows it has loaded, and cannot know how many are missing. They take little space: on 2.8 million rows with 38 columns, the counts add less than 0.1% to the file, and the sums of 8 columns about 0.8%. Together they never added more than 2.3% in our tests, from 10,000 to 30 million rows. Split grids can take much more in small files. A viewer **MUST NOT** rely on them, as `"area"` stays optional.

**Using them in a viewer.**

- A viewer loads a tile only together with all tiles above it. Let $P$ be a loaded tile and $R$ one of its four child areas in which no tile is loaded. If $R$ has no tile, nothing is hidden there. Otherwise the quarter of $P$'s cells inside $R$, minus the loaded rows in those cells, is what is hidden in $R$. This includes loaded rows of tiles above $P$.
- For a sharper picture, replace cells by the grid of a deeper tile, as deep as wanted. Do this **only for a child area whose tile has its own grid**, and keep the coarser cells everywhere else. A tile without a grid is the end of its branch, and its rows are in the coarser cells. An area without a child tile can still hold rows of the tile above it.
- Decide from `n` whether a cell still hides rows. If no rows are left, ignore what is left of its sums: stored sums are rounded, so subtracting never gives exactly `0`, and an average of two such leftovers is meaningless.
- Keep light in 32-bit floats until the brightness curve. Raw light such as $10^{-0.4 \cdot G}$ does not fit in 16-bit floats (`rgba16float`): a star fainter than about magnitude 18.8 becomes `0`.
- Never use a grid from above $P$ for $R$. The directory shows which tiles and grids exist.
- Add stored light and loaded rows together **before** any brightness curve.
- Smooth between cells **inside a tile only**. The neighbouring tile may have more rows loaded, and smoothing across the border draws a line.
- The sums hold for the whole table. With a filter on other columns, they are only an estimate.

### 7.6 Group Counts (`"groups"`, optional)

`"groups": {"<categorical column>": {"lane": <int>}}`. Each such lane has exactly one piece, at tile id `0`, with the rows of every tile counted by group:

- `tile: UInt64`: the tile id, without a lane.
- `code`: same type as the column. Null means that the value is missing.
- `n: UInt32`, at least `1`: rows of this group stored **in this tile itself**, not below it.

Rows are sorted by `tile`, then `code`, with null last. The groups of any set of tiles, loaded or not, are the sum over those tiles.

A viewer reads the piece in one go, so writers **SHOULD** leave the lane out for a column that needs more than about 8 million rows here, and store only its `"counts"` below.

`"stats"` of a categorical column **SHOULD** also have `"counts"`: one whole number per entry of `"categories"`, the rows of that group in the whole table. The counts and `null_count` add up to `total_rows`. Charts can then be drawn before any piece arrives.

### 7.7 Versions

`v0.2` readers **MUST** also accept `v0.1` files, and **MUST** reject `"0.3"` and higher (§1). A `v0.1` file that lists `"lanes"` in `"required_features"` is an error.

**Additions.** Something new that a viewer can ignore and still draw every row correctly, such as links or texts for a clicked row, is a new lane kind in a `"0.2"` file. `"required_features"` stays `["lanes"]`, so older `v0.2` viewers open the file without it. Anything a viewer must understand to draw the rows needs a new required feature or a new version.
