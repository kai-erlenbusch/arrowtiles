//! Format 0.2 (docs/SPEC.md §7): one lane per column, rows per group, and counts and sums per area.
//!
//! All of it comes from the values as they are stored in the tiles. Numbers are always added in the
//! order of the tiles in the archive, so the result does not depend on the order of the input, the
//! region size, the memory limit or the number of threads.

use std::collections::{HashMap, HashSet};
use std::fs::File;
use std::hash::{BuildHasherDefault, Hasher};
use std::io::Cursor;
use std::path::Path;
use std::sync::{Arc, Mutex};

use anyhow::{anyhow, bail, Result};
use arrow::array::{
    Array, ArrayRef, AsArray, Float32Array, Float64Array, Int16Array, RecordBatch, UInt16Array,
    UInt32Array, UInt64Array, UInt8Array,
};
use arrow::compute::cast;
use arrow::datatypes::{DataType, Field, Float64Type, Schema, UInt16Type};
use arrow::ipc::reader::StreamReader;
use base64::prelude::BASE64_STANDARD;
use base64::Engine;
use rayon::prelude::*;
use serde_json::{json, Map, Value};

use crate::regions::{read_at, TileEntry, TileSink};
use crate::packing::{unpack, width, Packing};
use crate::{compress_piece, schema_message, PackedTile};

/// Piece `t` of lane `g` has the PMTiles id `g * LANE_STEP + t`.
pub const LANE_STEP: u64 = 1 << 41;
/// Stands for a missing value in a group column. Sorts after every code.
const NO_CODE: u32 = u32::MAX;
/// The same for a missing value in the column that splits a grid. Real ranges are 0 to 65,535.
const NO_RANGE: u64 = 1 << 16;
/// Working memory per filled cell, and per sum in it
const CELL_BYTES: u64 = 40;
const SUM_BYTES: u64 = 24;

/// `metadata.area` without lane numbers as JSON, the columns to count by group, the most rows such a
/// count may have, and the column that the rows of a tile are sorted by
pub type V02Options = (Option<String>, Vec<String>, usize, Option<String>);

struct Lane {
    name: String,
    kind: &'static str,
    schema: Arc<Schema>,
    packing: Option<Packing>,
}

/// Lane names must be unique, and columns may be called anything.
struct Names(HashSet<String>);

impl Names {
    fn free(&mut self, mut name: String) -> String {
        while !self.0.insert(name.clone()) {
            name.push('_');
        }
        name
    }
}

/// What the tiles hold in a number column
#[derive(Clone, Copy)]
struct Found {
    missing: bool,
    min: f64,
    max: f64,
}

/// The rows of each group of a column
#[derive(Clone, Default)]
struct Groups {
    /// In the whole table, by code
    whole: Vec<u64>,
    /// `(tile, code, rows)`
    tiles: Vec<(u64, u32, u32)>,
    /// `tiles` got too long to read in one go, and is left out of the archive
    too_long: bool,
}

#[derive(Default)]
struct Seen {
    numbers: Vec<Found>,
    groups: Vec<Groups>,
}

struct Weight {
    number: usize,
    pow10: Option<f64>,
}

struct Sum {
    name: String,
    number: Option<usize>,
    weight: Option<usize>,
}

struct Grid {
    split: Option<(usize, f64)>,
    sums: Vec<Sum>,
}

struct Area {
    /// `cells` = 2^half
    half: u32,
    grids: Vec<Grid>,
    weights: Vec<Weight>,
}

/// How a v0.2 archive stores its tiles, and what it adds to them
pub struct Format2 {
    /// Tile columns of each lane
    columns: Vec<(Vec<usize>, Lane)>,
    /// Number columns used by the sums: name and lane
    numbers: Vec<(String, usize)>,
    number_at: Vec<usize>,
    area: Option<(Value, Area)>,
    groups: Vec<(String, usize)>,
    max_group_rows: usize,
    seen: Mutex<Seen>,
}

fn text<'a>(v: &'a Value, key: &str) -> Option<&'a str> {
    v.get(key).and_then(Value::as_str)
}

fn list<'a>(v: &'a Value, key: &str) -> &'a [Value] {
    v.get(key).and_then(Value::as_array).map_or(&[], Vec::as_slice)
}

/// Values as Float64, with NaN for null
fn as_numbers(col: &ArrayRef) -> Result<Vec<f64>> {
    let c = cast(col, &DataType::Float64)?;
    let v = c.as_primitive::<Float64Type>();
    Ok(match v.nulls() {
        None => v.values().to_vec(),
        Some(_) => v.iter().map(|x| x.unwrap_or(f64::NAN)).collect(),
    })
}

impl Format2 {
    /// `tile` is the schema of a whole tile.
    pub fn new(tile: &Schema, options: &V02Options) -> Result<Self> {
        let (area, groups, max_group_rows, sorted_by) = options;
        let names = tile.fields().iter().map(|f| f.name().clone());
        let mut free = Names(names.collect());
        let mut columns = Vec::new();
        let mut lane = |name: String, picks: Vec<usize>, packing| -> Result<()> {
            let lane = Lane {
                name,
                kind: "columns",
                schema: Arc::new(tile.project(&picks)?),
                packing,
            };
            columns.push((picks, lane));
            Ok(())
        };
        // Places inside a tile are close to random: packing them saves less than 1%
        lane(
            free.free("place".into()),
            vec![tile.index_of("x_u16")?, tile.index_of("y_u16")?],
            None,
        )?;
        for (i, f) in tile.fields().iter().enumerate() {
            if !matches!(f.name().as_str(), "x_u16" | "y_u16" | "z") {
                let how = if sorted_by.as_ref() == Some(f.name()) {
                    Packing::DeltaShuffle
                } else {
                    Packing::Shuffle
                };
                lane(f.name().clone(), vec![i], width(f.data_type()).map(|_| how))?;
            }
        }
        let mut out = Format2 {
            columns,
            numbers: Vec::new(),
            number_at: Vec::new(),
            area: None,
            groups: Vec::new(),
            max_group_rows: *max_group_rows,
            seen: Mutex::default(),
        };
        for g in groups {
            out.groups.push((g.clone(), tile.index_of(g)?));
        }
        if let Some(area) = area {
            let meta: Value = serde_json::from_str(area)?;
            let area = out.parse_area(tile, &meta)?;
            out.area = Some((meta, area));
        }
        let seen = out.seen.get_mut().unwrap();
        seen.groups.resize(out.groups.len(), Groups::default());
        let nothing = Found {
            missing: false,
            min: f64::INFINITY,
            max: f64::NEG_INFINITY,
        };
        seen.numbers.resize(out.numbers.len(), nothing);
        Ok(out)
    }

    fn number(&mut self, tile: &Schema, name: Option<&str>) -> Result<usize> {
        let name = name.ok_or_else(|| anyhow!("area: a 'column' is missing"))?;
        if let Some(i) = self.numbers.iter().position(|n| n.0 == name) {
            return Ok(i);
        }
        let at = tile.index_of(name)?;
        let lane = self.columns.iter().position(|c| c.0.contains(&at));
        let lane = lane.ok_or_else(|| anyhow!("area: '{name}' is not stored"))?;
        self.numbers.push((name.to_string(), lane));
        self.number_at.push(at);
        Ok(self.numbers.len() - 1)
    }

    fn parse_area(&mut self, tile: &Schema, meta: &Value) -> Result<Area> {
        let cells = meta.get("cells").and_then(Value::as_u64).unwrap_or(0);
        if !cells.is_power_of_two() || !(2..=256).contains(&cells) {
            bail!("area: 'cells' must be a power of 2 from 2 to 256");
        }
        let mut weights: Vec<Weight> = Vec::new();
        let mut grids = Vec::new();
        for g in list(meta, "grids") {
            let split = match g.get("split") {
                None => None,
                Some(s) => {
                    let step = s.get("step").and_then(Value::as_f64).unwrap_or(0.0);
                    if !(step > 0.0 && step.is_finite()) {
                        bail!("area: 'step' must be above 0");
                    }
                    Some((self.number(tile, text(s, "column"))?, step))
                }
            };
            let mut sums = Vec::new();
            for s in list(g, "sums") {
                let number = match s.get("column") {
                    None => None,
                    Some(_) => Some(self.number(tile, text(s, "column"))?),
                };
                let weight = match s.get("weight") {
                    None => None,
                    Some(w) => {
                        let number = self.number(tile, text(w, "column"))?;
                        let pow10 = w.get("pow10").and_then(Value::as_f64);
                        let same = |o: &Weight| o.number == number && o.pow10 == pow10;
                        Some(weights.iter().position(same).unwrap_or_else(|| {
                            weights.push(Weight { number, pow10 });
                            weights.len() - 1
                        }))
                    }
                };
                let name = text(s, "name").unwrap_or_default().to_string();
                sums.push(Sum {
                    name,
                    number,
                    weight,
                });
            }
            grids.push(Grid { split, sums });
        }
        Ok(Area {
            half: cells.trailing_zeros(),
            grids,
            weights,
        })
    }

    pub fn column_lanes(&self) -> u64 {
        self.columns.len() as u64
    }

    /// Compresses the lanes of one tile, and takes note of its values for the summaries.
    pub fn pack(&self, batch: &RecordBatch, tid: u64, max_rows: u32) -> Result<Vec<PackedTile>> {
        let mut numbers = Vec::new();
        for &at in &self.number_at {
            let values = as_numbers(batch.column(at))?;
            let mut f = Found {
                missing: false,
                min: f64::INFINITY,
                max: f64::NEG_INFINITY,
            };
            for v in values {
                if v.is_finite() {
                    (f.min, f.max) = (f.min.min(v), f.max.max(v));
                } else {
                    f.missing = true;
                }
            }
            numbers.push(f);
        }
        let mut groups = Vec::new();
        for (_, at) in &self.groups {
            let codes = cast(batch.column(*at), &DataType::UInt16)?;
            let codes = codes.as_primitive::<UInt16Type>();
            let mut rows = vec![0_u32; 1 << 8];
            let mut missing = 0;
            for code in codes {
                match code {
                    None => missing += 1,
                    Some(c) => {
                        let c = c as usize;
                        if c >= rows.len() {
                            rows.resize(1 << 16, 0);
                        }
                        rows[c] += 1;
                    }
                }
            }
            let found = rows.into_iter().enumerate().map(|(c, n)| (c as u32, n));
            let found = found.chain([(NO_CODE, missing)]).filter(|f| f.1 > 0);
            groups.push(found.map(|(c, n)| (tid, c, n)).collect::<Vec<_>>());
        }
        {
            let mut seen = self.seen.lock().unwrap();
            for (all, f) in seen.numbers.iter_mut().zip(numbers) {
                all.missing |= f.missing;
                (all.min, all.max) = (all.min.min(f.min), all.max.max(f.max));
            }
            for (all, found) in seen.groups.iter_mut().zip(groups) {
                for &(_, code, n) in found.iter().filter(|f| f.1 != NO_CODE) {
                    if all.whole.len() <= code as usize {
                        all.whole.resize(code as usize + 1, 0);
                    }
                    all.whole[code as usize] += n as u64;
                }
                all.too_long |= all.tiles.len() + found.len() > self.max_group_rows;
                if all.too_long {
                    all.tiles = Vec::new();
                } else {
                    all.tiles.extend(found);
                }
            }
        }
        self.columns
            .par_iter()
            .enumerate()
            .map(|(g, (picks, lane))| {
                let batch = batch.project(picks)?;
                let piece = compress_piece(&lane.schema, batch, lane.packing, tid, max_rows)?;
                Ok((g as u64 * LANE_STEP + tid, piece.1, piece.2))
            })
            .collect()
    }

    /// Writes the summaries. `tiles` are the pieces of the column lanes, in order of their id.
    /// Returns `lanes`, `area`, `groups` and the rows per group of the whole table as JSON.
    pub fn finish(
        self,
        path: &Path,
        tiles: &[TileEntry],
        sink: &mut TileSink,
        budget: u64,
        threads: usize,
    ) -> Result<String> {
        let mut free = Names(HashSet::new());
        let mut lanes = Vec::new();
        for (_, lane) in &self.columns {
            free.free(lane.name.clone());
        }
        let mut seen = self.seen.into_inner().unwrap();
        let mut meta = Map::new();
        if let Some((mut described, area)) = self.area {
            let first = self.columns.len();
            let grids = area.lanes(&self.numbers, &seen.numbers, tiles, first, &mut free)?;
            let mut at = first;
            for (g, d) in grids.iter().zip(described["grids"].as_array_mut().into_iter().flatten()) {
                d["lane"] = json!(at);
                for (i, s) in d["sums"].as_array_mut().into_iter().flatten().enumerate() {
                    s["lane"] = json!(at + 1 + i);
                }
                at += 1 + g.sums.len();
            }
            meta.insert("area".into(), described);
            let writer = AreaWriter {
                path,
                tiles,
                per_lane: tiles.len() / self.columns.len(),
                lanes_of: self.numbers.iter().map(|n| n.1).collect(),
                schemas: self
                    .columns
                    .iter()
                    .map(|c| Ok((schema_message(&c.1.schema)?, c.1.packing)))
                    .collect::<Result<_>>()?,
                area: &area,
                grids: &grids,
                nodes: Vec::new(),
                fine: 0,
                sink: Mutex::new(sink),
            };
            writer.run(budget, threads)?;
            for g in grids {
                lanes.push(g.lane);
                lanes.extend(g.sums.into_iter().map(|s| s.lane));
            }
        }
        let mut counts = Map::new();
        let mut groups = Map::new();
        for ((name, at), found) in self.groups.iter().zip(&mut seen.groups) {
            counts.insert(name.clone(), json!(found.whole));
            if found.too_long {
                continue;
            }
            let found = &mut found.tiles;
            found.par_sort_unstable();
            let column = self.columns.iter().find(|c| c.0 == [*at]);
            let code_type = column.map(|c| c.1.schema.field(0).data_type().clone());
            let code_type = code_type.ok_or_else(|| anyhow!("groups: '{name}' is not stored"))?;
            let schema = Arc::new(Schema::new(vec![
                Field::new("tile", DataType::UInt64, false),
                Field::new("code", code_type.clone(), true),
                Field::new("n", DataType::UInt32, false),
            ]));
            let code = |c: u32| (c != NO_CODE).then_some(c);
            let codes: ArrayRef = if code_type == DataType::UInt8 {
                let codes = found.iter().map(|f| code(f.1).map(|c| c as u8));
                Arc::new(codes.collect::<UInt8Array>())
            } else {
                let codes = found.iter().map(|f| code(f.1).map(|c| c as u16));
                Arc::new(codes.collect::<UInt16Array>())
            };
            let batch = RecordBatch::try_new(
                schema.clone(),
                vec![
                    Arc::new(UInt64Array::from_iter_values(found.iter().map(|f| f.0))),
                    codes,
                    Arc::new(UInt32Array::from_iter_values(found.iter().map(|f| f.2))),
                ],
            )?;
            let lane = self.columns.len() + lanes.len();
            let packing = Some(Packing::DeltaShuffle);
            let piece = compress_piece(&schema, batch, packing, 0, u32::MAX)
                .map_err(|e| anyhow!("Rows per group of '{name}': {e}"))?;
            sink.write((lane as u64 * LANE_STEP, piece.1, piece.2))?;
            groups.insert(name.clone(), json!({ "lane": lane }));
            lanes.push(Lane {
                name: free.free(format!("groups.{name}")),
                kind: "groups",
                schema,
                packing,
            });
        }
        if !groups.is_empty() {
            meta.insert("groups".into(), groups.into());
        }
        let lanes = self.columns.iter().map(|c| &c.1).chain(&lanes);
        let lanes = lanes.map(|l| {
            let schema = BASE64_STANDARD.encode(schema_message(&l.schema)?);
            let mut lane = json!({"name": l.name, "kind": l.kind, "schema": schema});
            if let Some(packing) = l.packing {
                lane["packing"] = json!(packing.name());
            }
            Ok(lane)
        });
        meta.insert("lanes".into(), lanes.collect::<Result<Vec<_>>>()?.into());
        meta.insert("counts".into(), counts.into());
        Ok(Value::Object(meta).to_string())
    }
}

// ---------------------------------------------------------------------------------------------
// Counts and sums per area
// ---------------------------------------------------------------------------------------------

struct SumLane {
    with_n: bool,
    with_weight: bool,
    double: bool,
    lane: Lane,
}

struct GridLane {
    /// Position of its lane in the archive. Its sums follow.
    at: u64,
    lane: Lane,
    sums: Vec<SumLane>,
}

impl Area {
    /// The columns of each summary lane, which depend on what the whole table holds (§7.5.5).
    fn lanes(
        &self,
        names: &[(String, usize)],
        found: &[Found],
        tiles: &[TileEntry],
        first: usize,
        free: &mut Names,
    ) -> Result<Vec<GridLane>> {
        let total: f64 = tiles.iter().take_while(|t| t.id < LANE_STEP).map(|t| t.rows as f64).sum();
        let mut at = first as u64;
        let mut out = Vec::new();
        for (i, g) in self.grids.iter().enumerate() {
            let mut sums = Vec::new();
            for s in &g.sums {
                let label = format!("area: sum '{}'", s.name);
                let most = |n: usize| {
                    let f = found[n];
                    if f.min > f.max {
                        0.0 // Every value is missing
                    } else {
                        f.min.abs().max(f.max.abs())
                    }
                };
                let value = s.number.map_or(1.0, most);
                let (mut weight, mut tiny) = (1.0, false);
                if let Some(w) = s.weight.map(|w| &self.weights[w]) {
                    weight = most(w.number);
                    let f = found[w.number];
                    if let (Some(k), true) = (w.pow10, f.min <= f.max) {
                        let ends = [libm::pow(10.0, k * f.min), libm::pow(10.0, k * f.max)];
                        weight = ends[0].max(ends[1]);
                        tiny = ends[0].min(ends[1]) < f32::MIN_POSITIVE as f64;
                    }
                    if !(weight * total).is_finite() {
                        bail!("{label}: its weight from '{}' becomes too large", names[w.number].0);
                    }
                }
                if !(value * weight * total).is_finite() {
                    bail!("{label} becomes too large for a Float64");
                }
                let missing = |n: Option<usize>| n.is_some_and(|n| found[n].missing);
                let of_weight = s.weight.map(|w| self.weights[w].number);
                let twin = |o: &Sum| o.number.is_none() && o.weight == s.weight;
                let largest = value.max(1.0) * weight * total;
                let with_n = missing(s.number) || missing(of_weight);
                let with_weight = s.number.is_some()
                    && s.weight.is_some()
                    && (missing(s.number) || !g.sums.iter().any(twin));
                let double = tiny || largest > f32::MAX as f64;
                let float = if double {
                    DataType::Float64
                } else {
                    DataType::Float32
                };
                let mut fields = vec![Field::new("sum", float.clone(), false)];
                if with_n {
                    fields.push(Field::new("n", DataType::UInt32, false));
                }
                if with_weight {
                    fields.push(Field::new("weight", float, false));
                }
                sums.push(SumLane {
                    with_n,
                    with_weight,
                    double,
                    lane: Lane {
                        name: free.free(format!("area.{i}.{}", s.name)),
                        kind: "area",
                        schema: Arc::new(Schema::new(fields)),
                        packing: Some(Packing::Shuffle),
                    },
                });
            }
            let mut fields = vec![
                Field::new("cell", DataType::UInt16, false),
                Field::new("n", DataType::UInt32, false),
            ];
            if g.split.is_some() {
                fields.insert(0, Field::new("range", DataType::Int16, true));
            }
            let used = 1 + sums.len() as u64;
            out.push(GridLane {
                at,
                lane: Lane {
                    name: free.free(format!("area.{i}")),
                    kind: "area",
                    schema: Arc::new(Schema::new(fields)),
                    packing: Some(Packing::DeltaShuffle),
                },
                sums,
            });
            at += used;
        }
        Ok(out)
    }
}

/// Mixes the bits of a cell key. The standard hasher is slower than all other work per row.
#[derive(Default)]
struct KeyHasher(u64);

impl Hasher for KeyHasher {
    fn finish(&self) -> u64 {
        self.0
    }
    fn write(&mut self, _: &[u8]) {
        unreachable!("keys are u64")
    }
    fn write_u64(&mut self, k: u64) {
        let h = k.wrapping_mul(0x9E37_79B9_7F4A_7C15);
        self.0 = h ^ (h >> 32);
    }
}

#[derive(Clone, Copy, Default)]
struct Added {
    sum: f64,
    weight: f64,
    n: u64,
}

/// The filled cells of one grid of one tile. A key is `range << 16 | cell`, which is their order.
#[derive(Default)]
struct Cells {
    at: HashMap<u64, u32, BuildHasherDefault<KeyHasher>>,
    keys: Vec<u64>,
    rows: Vec<u64>,
    /// `sums` entries per cell
    added: Vec<Added>,
}

impl Cells {
    fn slot(&mut self, key: u64, sums: usize) -> usize {
        let next = self.keys.len() as u32;
        let at = *self.at.entry(key).or_insert(next);
        if at == next {
            self.keys.push(key);
            self.rows.push(0);
            self.added.resize(self.added.len() + sums, Added::default());
        }
        at as usize
    }
}

/// The rows of one tile: position at the finest zoom of any cell, numbers and weights
struct TileRows {
    x: Vec<u32>,
    y: Vec<u32>,
    numbers: Vec<Vec<f64>>,
    weights: Vec<Vec<f64>>,
}

/// Some rows of a tile
#[derive(Clone)]
struct Part {
    rows: Arc<TileRows>,
    picks: Vec<u32>,
}

/// A tile with deeper tiles below it
struct Node {
    tid: u64,
    /// Its place among the tiles, if it holds rows
    tile: Option<usize>,
    z: u32,
    /// Child tiles that have deeper tiles themselves, by `2 * down + right`
    inner: [Option<usize>; 4],
    /// The other child tiles
    leaves: Vec<usize>,
}

struct AreaWriter<'a> {
    path: &'a Path,
    tiles: &'a [TileEntry],
    per_lane: usize,
    /// The lane of each number column
    lanes_of: Vec<usize>,
    /// The Arrow schema message of each column lane, and how it is packed
    schemas: Vec<(Vec<u8>, Option<Packing>)>,
    area: &'a Area,
    grids: &'a [GridLane],
    nodes: Vec<Node>,
    /// Zoom at which one tile is one cell of the deepest grids
    fine: u32,
    sink: Mutex<&'a mut TileSink>,
}

impl AreaWriter<'_> {
    fn run(mut self, budget: u64, threads: usize) -> Result<()> {
        let ids: Vec<u64> = self.tiles[..self.per_lane].iter().map(|t| t.id).collect();
        let mut above = HashSet::new();
        for &id in &ids {
            let mut id = id;
            while id > 0 {
                id = (id - 1) >> 2;
                if !above.insert(id) {
                    break;
                }
            }
        }
        if above.is_empty() {
            return Ok(());
        }
        let mut above: Vec<u64> = above.into_iter().collect();
        above.sort_unstable();
        for &tid in &above {
            let at: pmtiles::TileCoord = pmtiles::TileId::new(tid)?.into();
            let mut node = Node {
                tid,
                tile: ids.binary_search(&tid).ok(),
                z: at.z() as u32,
                inner: [None; 4],
                leaves: Vec::new(),
            };
            for child in 4 * tid + 1..=4 * tid + 4 {
                if let Ok(i) = above.binary_search(&child) {
                    let c: pmtiles::TileCoord = pmtiles::TileId::new(child)?.into();
                    node.inner[((c.y() & 1) * 2 + (c.x() & 1)) as usize] = Some(i);
                } else if let Ok(i) = ids.binary_search(&child) {
                    node.leaves.push(i);
                }
            }
            self.fine = self.fine.max(node.z + self.area.half);
            self.nodes.push(node);
        }
        // One thread holds the rows of a tile and all tiles above it, and their cells
        let mut most = [0_u64; 32];
        let mut leaf = 0;
        for n in &self.nodes {
            let rows = |i: usize| self.tiles[i].rows as u64;
            most[n.z as usize] = most[n.z as usize].max(n.tile.map_or(0, rows));
            leaf = n.leaves.iter().map(|&i| rows(i)).fold(leaf, u64::max);
        }
        let depth = most.iter().filter(|&&n| n > 0).count() as u64;
        let numbers = (self.lanes_of.len() + self.area.weights.len()) as u64;
        let row = 16 + 16 * numbers;
        let cell = |g: &Grid| CELL_BYTES + SUM_BYTES * g.sums.len() as u64;
        let held = most.iter().sum::<u64>() + leaf;
        let cells: u64 = self.area.grids.iter().map(cell).sum();
        let filled = (4_u64 << (2 * self.area.half)).min(held);
        let need = held * row + filled * cells * (depth + 1) * 2;
        let threads = (budget / need.max(1)).clamp(1, threads.max(1) as u64) as usize;
        let pool = crate::build_rayon_pool(Some(threads))?;
        pool.install(|| self.node(0, Vec::new())).map(|_| ())
    }

    fn piece(&self, file: &File, lane: usize, tile: usize) -> Result<RecordBatch> {
        let e = &self.tiles[lane * self.per_lane + tile];
        let mut packed = vec![0; e.len as usize];
        read_at(file, &mut packed, e.offset)?;
        let (schema, packing) = &self.schemas[lane];
        let mut raw = schema.clone();
        zstd::stream::copy_decode(&packed[..], &mut raw)?;
        let batch = StreamReader::try_new(Cursor::new(raw), None)?.next();
        let batch = batch.ok_or_else(|| anyhow!("Tile {} cannot be read back", e.id))??;
        let Some(how) = *packing else {
            return Ok(batch);
        };
        let columns = batch.columns().iter().map(|c| unpack(c, how));
        Ok(RecordBatch::try_new(batch.schema(), columns.collect::<Result<_>>()?)?)
    }

    fn load(&self, file: &File, tile: usize) -> Result<TileRows> {
        let tid = self.tiles[tile].id;
        let at: pmtiles::TileCoord = pmtiles::TileId::new(tid)?.into();
        let place = self.piece(file, 0, tile)?;
        let per_tile = 1_u64 << (self.fine - at.z() as u32);
        // The cell rule of SPEC §7.5, at the finest zoom. Coarser cells are this one, halved.
        let axis = |col: usize, tile: u32| -> Vec<u32> {
            let u = place.column(col).as_primitive::<UInt16Type>().values();
            let inside = |u: u16| (u as u64 * per_tile / 65535).min(per_tile - 1);
            u.iter().map(|&u| (tile as u64 * per_tile + inside(u)) as u32).collect()
        };
        let numbers = (self.lanes_of.iter())
            .map(|&lane| as_numbers(self.piece(file, lane, tile)?.column(0)))
            .collect::<Result<Vec<_>>>()?;
        let weights = (self.area.weights.iter())
            .map(|w| match w.pow10 {
                None => numbers[w.number].clone(),
                // Not `f64::powf`, whose last digit differs between operating systems
                Some(k) => {
                    let pow = |&v: &f64| if v.is_finite() { libm::pow(10.0, k * v) } else { v };
                    numbers[w.number].iter().map(pow).collect()
                }
            })
            .collect();
        Ok(TileRows {
            x: axis(0, at.x()),
            y: axis(1, at.y()),
            numbers,
            weights,
        })
    }

    /// Fills the grids of a tile and all tiles below it. `above` holds the rows of the tiles above
    /// that lie in this tile, in the order of those tiles.
    ///
    /// Each row is added once, to the deepest grid it lies in. A grid then adds the grids of its
    /// child tiles. Both happen in a fixed order.
    fn node(&self, at: usize, mut above: Vec<Part>) -> Result<Vec<Cells>> {
        let node = &self.nodes[at];
        let file = File::open(self.path)?;
        if let Some(tile) = node.tile {
            let rows = Arc::new(self.load(&file, tile)?);
            let picks = (0..rows.x.len() as u32).collect();
            above.push(Part { rows, picks });
        }
        let mut below: [Vec<Part>; 4] = Default::default();
        if node.inner.iter().any(Option::is_some) {
            let shift = self.fine - node.z - 1;
            for part in &mut above {
                let mut split: [Vec<u32>; 5] = Default::default();
                for &i in &part.picks {
                    let (x, y) = (part.rows.x[i as usize], part.rows.y[i as usize]);
                    let child = (((y >> shift) & 1) * 2 + ((x >> shift) & 1)) as usize;
                    split[if node.inner[child].is_some() { child } else { 4 }].push(i);
                }
                part.picks = std::mem::take(&mut split[4]);
                for (to, picks) in below.iter_mut().zip(split) {
                    if !picks.is_empty() {
                        let rows = part.rows.clone();
                        to.push(Part { rows, picks });
                    }
                }
            }
        }
        let mut cells: Vec<Cells> = self.grids.iter().map(|_| Cells::default()).collect();
        for part in &above {
            self.add(node, &mut cells, &part.rows, part.picks.iter().map(|&i| i as usize))?;
        }
        drop(above);
        for &leaf in &node.leaves {
            let rows = self.load(&file, leaf)?;
            self.add(node, &mut cells, &rows, 0..rows.x.len())?;
        }
        let children: Vec<_> = (node.inner.into_iter().zip(below).enumerate())
            .filter_map(|(quarter, (child, rows))| child.map(|c| (quarter, c, rows)))
            .collect();
        let children: Vec<(usize, Vec<Cells>)> = children
            .into_par_iter()
            .with_max_len(1)
            .map(|(quarter, child, rows)| Ok((quarter, self.node(child, rows)?)))
            .collect::<Result<_>>()?;
        for (quarter, child) in children {
            self.merge(&mut cells, quarter as u64, child);
        }
        self.write(node.tid, &cells)?;
        Ok(cells)
    }

    fn add(
        &self,
        node: &Node,
        cells: &mut [Cells],
        rows: &TileRows,
        picks: impl Iterator<Item = usize> + Clone,
    ) -> Result<()> {
        let half = self.area.half;
        let (shift, mask) = (self.fine - node.z - half, (1_u32 << half) - 1);
        for (grid, cells) in self.area.grids.iter().zip(cells) {
            let sums = grid.sums.len();
            for i in picks.clone() {
                let (x, y) = ((rows.x[i] >> shift) & mask, (rows.y[i] >> shift) & mask);
                let range = match grid.split {
                    None => 0,
                    Some((n, step)) => {
                        let v = rows.numbers[n][i];
                        let r = (v / step).floor();
                        if !v.is_finite() {
                            NO_RANGE
                        } else if (-32768.0..=32767.0).contains(&r) {
                            (r as i64 + 32768) as u64
                        } else {
                            bail!("area: step {step} is too small, value {v} does not fit in an Int16 range");
                        }
                    }
                };
                let slot = cells.slot(range << 16 | ((y << half) | x) as u64, sums);
                cells.rows[slot] += 1;
                for (s, to) in grid.sums.iter().zip(&mut cells.added[slot * sums..]) {
                    let v = s.number.map_or(1.0, |n| rows.numbers[n][i]);
                    let w = s.weight.map_or(1.0, |w| rows.weights[w][i]);
                    if v.is_finite() && w.is_finite() {
                        to.sum += w * v;
                        to.weight += w;
                        to.n += 1;
                    }
                }
            }
        }
        Ok(())
    }

    /// Adds the grids of a child tile: four of its cells make one.
    fn merge(&self, cells: &mut [Cells], quarter: u64, child: Vec<Cells>) {
        let half = self.area.half;
        let mask = (1_u64 << half) - 1;
        for ((grid, to), from) in self.area.grids.iter().zip(cells).zip(child) {
            let sums = grid.sums.len();
            for (i, key) in from.keys.iter().enumerate() {
                let x = (((quarter & 1) << half) + (key & mask)) >> 1;
                let y = (((quarter >> 1) << half) + ((key & 0xFFFF) >> half)) >> 1;
                let slot = to.slot((key >> 16) << 16 | y << half | x, sums);
                to.rows[slot] += from.rows[i];
                let from = &from.added[i * sums..(i + 1) * sums];
                for (to, from) in to.added[slot * sums..].iter_mut().zip(from) {
                    to.sum += from.sum;
                    to.weight += from.weight;
                    to.n += from.n;
                }
            }
        }
    }

    fn write(&self, tid: u64, cells: &[Cells]) -> Result<()> {
        let mut pieces = Vec::new();
        let mut piece = |lane: &Lane, at: u64, cols: Vec<ArrayRef>| -> Result<()> {
            let batch = RecordBatch::try_new(lane.schema.clone(), cols)?;
            let p = compress_piece(&lane.schema, batch, lane.packing, tid, u32::MAX)?;
            pieces.push((at * LANE_STEP + tid, p.1, p.2));
            Ok(())
        };
        let count = |n: u64| {
            u32::try_from(n).map_err(|_| anyhow!("area: more than 4,294,967,295 rows in one cell"))
        };
        for ((grid, lanes), cells) in self.area.grids.iter().zip(self.grids).zip(cells) {
            let mut order: Vec<usize> = (0..cells.keys.len()).collect();
            order.sort_unstable_by_key(|&i| cells.keys[i]);
            let counts = |n: &dyn Fn(usize) -> u64| -> Result<ArrayRef> {
                let n = order.iter().map(|&i| count(n(i))).collect::<Result<Vec<_>>>()?;
                Ok(Arc::new(UInt32Array::from(n)))
            };
            let mut cols: Vec<ArrayRef> = Vec::new();
            if grid.split.is_some() {
                let range = |&i: &usize| cells.keys[i] >> 16;
                let range = |i| Some(range(i)).filter(|&r| r != NO_RANGE);
                let ranges = order.iter().map(|i| range(i).map(|r| (r as i64 - 32768) as i16));
                cols.push(Arc::new(ranges.collect::<Int16Array>()));
            }
            let cell = order.iter().map(|&i| (cells.keys[i] & 0xFFFF) as u16);
            cols.push(Arc::new(UInt16Array::from_iter_values(cell)));
            cols.push(counts(&|i| cells.rows[i])?);
            piece(&lanes.lane, lanes.at, cols)?;
            for (k, s) in lanes.sums.iter().enumerate() {
                let added = |i: usize| cells.added[i * lanes.sums.len() + k];
                let floats = |v: &dyn Fn(usize) -> f64| -> ArrayRef {
                    let v = order.iter().map(|&i| v(i));
                    if s.double {
                        Arc::new(Float64Array::from_iter_values(v))
                    } else {
                        Arc::new(Float32Array::from_iter_values(v.map(|v| v as f32)))
                    }
                };
                let mut cols = vec![floats(&|i| added(i).sum)];
                if s.with_n {
                    cols.push(counts(&|i| added(i).n)?);
                }
                if s.with_weight {
                    cols.push(floats(&|i| added(i).weight));
                }
                piece(&s.lane, lanes.at + 1 + k as u64, cols)?;
            }
        }
        let mut sink = self.sink.lock().unwrap();
        pieces.into_iter().try_for_each(|p| sink.write(p))
    }
}
