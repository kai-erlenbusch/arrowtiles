//! Region-by-region pyramid build. No global sort: rows arrive in any order.
//!
//! 1. `scatter_regions` splits the input into quadtree regions on disk.
//! 2. `pack_regions` decides which rows the tiles above the regions keep, then builds every
//!    region on its own, in parallel, and writes compressed tiles to `tiles.bin`.
//!    For v0.2, `summaries.rs` cuts the tiles into lanes and adds counts and sums.
//! 3. `ArrowTilesPacker::append_tiles` copies those tiles into the archive in tile order.
//!
//! The rule is unchanged: in priority order, each row takes the first free place from zoom 0
//! down. A place always goes to its highest-priority contender, so the result can be found by
//! letting rows displace each other. It does not depend on arrival order, region size or threads.

use std::collections::{BinaryHeap, HashMap};
use std::fs::{File, OpenOptions};
use std::io::{BufReader, BufWriter, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc::sync_channel;
use std::sync::{Arc, Mutex};

use anyhow::{anyhow, bail, Result};
use arrow::array::{
    Array, ArrayRef, AsArray, Float64Array, RecordBatch, RecordBatchReader, UInt16Array,
    UInt32Array, UInt64Array, UInt8Array,
};
use arrow::compute::{cast, interleave, take_record_batch, SortOptions};
use arrow::datatypes::{DataType, Field, Float64Type, Int64Type, Schema, UInt64Type};
use arrow::ipc::reader::StreamReader;
use arrow::ipc::writer::StreamWriter;
use arrow::row::{RowConverter, SortField};
use pmtiles::PYRAMID_SIZE_BY_ZOOM;
use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;
use rayon::prelude::*;

use crate::summaries::{Format2, LANE_STEP};
use crate::{
    build_rayon_pool, compress_tile, export_schema_for, take_ffi_stream, PackedTile, COARSE_MAX_Z,
    MAX_SPILL_ZOOM, RESERVED_OUTPUT_COLUMNS,
};

const SORT_KEY: &str = "__at_sort_key";
const SCATTER_ROWS: usize = 4_000_000;
const SCATTER_BYTES: usize = 768 * 1024 * 1024;
const SCAN_ROWS: usize = 262_144;
/// Working memory per row beside the row itself: ordering key, positions and tile numbers.
const ROW_OVERHEAD_BYTES: u64 = 72;
/// The same for the search for look-alike rows: ordering key, position, position hash and lists.
const CHECK_OVERHEAD_BYTES: u64 = 88;

/// `(zoom, hilbert index at that zoom, rows)`
type RegionInfo = (u8, u64, u64);
/// Rows that may turn out to be repeats, as `(row, row id)`
type Held = Mutex<Vec<(u32, u64)>>;

fn region_paths(dir: &Path, z: u8, h: u64) -> (PathBuf, PathBuf) {
    (
        dir.join(format!("region_{z}_{h}.keys")),
        dir.join(format!("region_{z}_{h}.rows")),
    )
}

fn region_bytes(dir: &Path, r: &RegionInfo) -> Result<(u64, u64)> {
    let (k, p) = region_paths(dir, r.0, r.1);
    Ok((std::fs::metadata(k)?.len(), std::fs::metadata(p)?.len()))
}

/// Memory needed to build a region
fn region_memory(dir: &Path, r: &RegionInfo) -> Result<u64> {
    let (keys, rows) = region_bytes(dir, r)?;
    Ok((keys + rows) * 2 + r.2 * ROW_OVERHEAD_BYTES)
}

/// Memory needed to scan a region for the tiles above it. Looking for repeated rows also holds
/// the values of rows that share a position, which at worst is all of them.
fn scan_memory(dir: &Path, r: &RegionInfo, check_repeats: bool) -> Result<u64> {
    let (keys, rows) = region_bytes(dir, r)?;
    Ok(if check_repeats {
        keys * 2 + rows * 2 + r.2 * CHECK_OVERHEAD_BYTES
    } else {
        keys * 2 + r.2 * ROW_OVERHEAD_BYTES
    })
}

/// Appends one self-contained IPC stream. Files are opened per write, so the number of regions
/// is not limited by how many files a process may hold open.
fn append_batch(path: &Path, batch: &RecordBatch) -> Result<()> {
    let file = OpenOptions::new().create(true).append(true).open(path)?;
    let mut w = StreamWriter::try_new(BufWriter::with_capacity(1 << 20, file), batch.schema_ref())?;
    w.write(batch)?;
    w.finish()?;
    w.get_mut().flush()?;
    Ok(())
}

fn read_batches(path: &Path, mut each: impl FnMut(RecordBatch) -> Result<()>) -> Result<()> {
    let file = File::open(path)?;
    let len = file.metadata()?.len();
    let mut src = BufReader::with_capacity(1 << 20, file);
    while src.stream_position()? < len {
        for batch in StreamReader::try_new(&mut src, None)? {
            each(batch?)?;
        }
    }
    Ok(())
}

fn load_batches(path: &Path) -> Result<Vec<RecordBatch>> {
    let mut out = Vec::new();
    read_batches(path, |b| {
        out.push(b);
        Ok(())
    })?;
    Ok(out)
}

// ---------------------------------------------------------------------------------------------
// Positions
// ---------------------------------------------------------------------------------------------

#[derive(Clone, Copy)]
struct Place {
    ix: u32,
    iy: u32,
    h: u64,
}

fn place(x: f64, y: f64) -> Place {
    let n20 = (1_u64 << MAX_SPILL_ZOOM) as f64;
    let max_idx = ((1_u32 << MAX_SPILL_ZOOM) - 1) as f64;
    let ix = (x * n20).min(max_idx) as u32;
    let iy = (y * n20).min(max_idx) as u32;
    Place {
        ix,
        iy,
        h: fast_hilbert::xy2h(ix, iy, MAX_SPILL_ZOOM),
    }
}

fn hilbert_at(h20: u64, z: u8) -> u64 {
    if z == 0 {
        0
    } else {
        h20 >> (2 * (MAX_SPILL_ZOOM - z))
    }
}

fn tile_id(z: u8, h: u64) -> u64 {
    PYRAMID_SIZE_BY_ZOOM[z as usize] + h
}

fn local_xy(x: f64, y: f64, p: Place, z: u8) -> (f64, f64) {
    let shift = MAX_SPILL_ZOOM - z;
    let n = (1_u64 << z) as f64;
    (
        (x * n - ((p.ix >> shift) as f64)).clamp(0.0, 1.0),
        (y * n - ((p.iy >> shift) as f64)).clamp(0.0, 1.0),
    )
}

fn grid_cell(lx: f64, ly: f64, grid: usize) -> usize {
    let gx = ((lx * grid as f64) as usize).min(grid - 1);
    let gy = ((ly * grid as f64) as usize).min(grid - 1);
    gy * grid + gx
}

fn quantize(v: f64) -> u16 {
    (v * 65535.0).round().clamp(0.0, 65535.0) as u16
}

// ---------------------------------------------------------------------------------------------
// Priority keys: smaller is drawn first. NULLs last, ties broken by row_id.
// ---------------------------------------------------------------------------------------------

trait KeyValue: Ord + Clone + Send + Sync + Default {
    fn encode(col: &ArrayRef, descending: bool) -> Result<Vec<(u8, Self)>>;
}

type Key<V> = (u8, V, u64);
const NO_KEY: u8 = u8::MAX;

fn fits_u64(dt: &DataType) -> bool {
    dt.is_integer()
        || matches!(
            dt,
            DataType::Float16
                | DataType::Float32
                | DataType::Float64
                | DataType::Boolean
                | DataType::Date32
                | DataType::Date64
                | DataType::Time32(_)
                | DataType::Time64(_)
                | DataType::Timestamp(_, _)
                | DataType::Dictionary(_, _)
        )
}

impl KeyValue for u64 {
    fn encode(col: &ArrayRef, descending: bool) -> Result<Vec<(u8, u64)>> {
        // An ENUM sorts by position in its list, which is what the dictionary keys hold.
        let col = match col.data_type() {
            DataType::Dictionary(_, _) => arrow::array::make_array(
                col.as_any_dictionary().keys().to_data(),
            ),
            _ => col.clone(),
        };
        let flip = if descending { u64::MAX } else { 0 };
        let raw: Vec<u64> = match col.data_type() {
            DataType::Float16 | DataType::Float32 | DataType::Float64 => {
                let c = cast(&col, &DataType::Float64)?;
                let v = c.as_primitive::<Float64Type>().values().to_vec();
                v.into_iter()
                    .map(|f| {
                        let bits = if f == 0.0 { 0 } else { f.to_bits() };
                        if bits >> 63 == 1 {
                            !bits
                        } else {
                            bits | (1 << 63)
                        }
                    })
                    .collect()
            }
            DataType::Boolean | DataType::UInt8 | DataType::UInt16 | DataType::UInt32
            | DataType::UInt64 => {
                let c = cast(&col, &DataType::UInt64)?;
                c.as_primitive::<UInt64Type>().values().to_vec()
            }
            DataType::Date32 | DataType::Time32(_) => {
                let c = cast(&cast(&col, &DataType::Int32)?, &DataType::Int64)?;
                let v = c.as_primitive::<Int64Type>().values().to_vec();
                v.into_iter().map(|i| (i as u64) ^ (1 << 63)).collect()
            }
            _ => {
                let c = cast(&col, &DataType::Int64)?;
                let v = c.as_primitive::<Int64Type>().values().to_vec();
                v.into_iter().map(|i| (i as u64) ^ (1 << 63)).collect()
            }
        };
        Ok(raw
            .into_iter()
            .enumerate()
            .map(|(i, v)| if col.is_null(i) { (1, 0) } else { (0, v ^ flip) })
            .collect())
    }
}

impl KeyValue for Box<[u8]> {
    fn encode(col: &ArrayRef, descending: bool) -> Result<Vec<(u8, Box<[u8]>)>> {
        let opts = SortOptions {
            descending,
            nulls_first: false,
        };
        let conv = RowConverter::new(vec![SortField::new_with_options(
            col.data_type().clone(),
            opts,
        )])?;
        let rows = conv.convert_columns(std::slice::from_ref(col))?;
        Ok(rows
            .iter()
            .enumerate()
            .map(|(i, r)| {
                if col.is_null(i) {
                    (1, Box::default())
                } else {
                    (0, Box::from(r.as_ref()))
                }
            })
            .collect())
    }
}

struct KeyRows<V> {
    x: Vec<f64>,
    y: Vec<f64>,
    keys: Vec<Key<V>>,
}

fn column<'a>(b: &'a RecordBatch, name: &str) -> Result<&'a ArrayRef> {
    b.column_by_name(name)
        .ok_or_else(|| anyhow!("Column '{}' missing", name))
}

fn load_keys<V: KeyValue>(path: &Path, rows: usize, descending: bool) -> Result<KeyRows<V>> {
    let mut out = KeyRows {
        x: Vec::with_capacity(rows),
        y: Vec::with_capacity(rows),
        keys: Vec::with_capacity(rows),
    };
    read_batches(path, |b| {
        out.x
            .extend_from_slice(b.column(0).as_primitive::<Float64Type>().values());
        out.y
            .extend_from_slice(b.column(1).as_primitive::<Float64Type>().values());
        let ids = b.column(2).as_primitive::<UInt64Type>().values();
        let enc = V::encode(b.column(3), descending)?;
        out.keys
            .extend(enc.into_iter().zip(ids).map(|((n, v), id)| (n, v, *id)));
        Ok(())
    })?;
    if out.keys.len() != rows {
        bail!(
            "Region file {} holds {} rows, expected {}",
            path.display(),
            out.keys.len(),
            rows
        );
    }
    Ok(out)
}

// ---------------------------------------------------------------------------------------------
// Step 1: scatter
// ---------------------------------------------------------------------------------------------

struct Scatter {
    dir: PathBuf,
    /// Zoom of the regions being written, and the index range they may fall in.
    zoom: u8,
    first: u64,
    rows: Vec<AtomicU64>,
    pending: Vec<(RecordBatch, RecordBatch)>,
    pending_rows: usize,
    pending_bytes: usize,
}

impl Scatter {
    fn new(dir: &Path, parent: (u8, u64), zoom: u8) -> Self {
        let children = 1_usize << (2 * (zoom - parent.0));
        Scatter {
            dir: dir.to_path_buf(),
            zoom,
            first: parent.1 * children as u64,
            rows: (0..children).map(|_| AtomicU64::new(0)).collect(),
            pending: Vec::new(),
            pending_rows: 0,
            pending_bytes: 0,
        }
    }

    fn push(&mut self, pool: &rayon::ThreadPool, keys: RecordBatch, rows: RecordBatch) -> Result<()> {
        self.pending_rows += keys.num_rows();
        self.pending_bytes += keys.get_array_memory_size() + rows.get_array_memory_size();
        self.pending.push((keys, rows));
        if self.pending_rows >= SCATTER_ROWS || self.pending_bytes >= SCATTER_BYTES {
            self.flush(pool)?;
        }
        Ok(())
    }

    fn flush(&mut self, pool: &rayon::ThreadPool) -> Result<()> {
        let pending = std::mem::take(&mut self.pending);
        self.pending_rows = 0;
        self.pending_bytes = 0;
        if pending.is_empty() {
            return Ok(());
        }
        let n = self.rows.len();
        pool.install(|| -> Result<()> {
            // Row positions of each batch, grouped by region
            let grouped: Vec<Vec<Vec<u32>>> = pending
                .par_iter()
                .map(|(keys, _)| {
                    let x = keys.column(0).as_primitive::<Float64Type>().values();
                    let y = keys.column(1).as_primitive::<Float64Type>().values();
                    let mut groups = vec![Vec::new(); n];
                    for i in 0..x.len() {
                        let h = hilbert_at(place(x[i], y[i]).h, self.zoom);
                        groups[(h - self.first) as usize].push(i as u32);
                    }
                    groups
                })
                .collect();
            (0..n).into_par_iter().try_for_each(|r| -> Result<()> {
                let picks: Vec<(usize, usize)> = grouped
                    .iter()
                    .enumerate()
                    .flat_map(|(b, g)| g[r].iter().map(move |&i| (b, i as usize)))
                    .collect();
                if picks.is_empty() {
                    return Ok(());
                }
                let (kp, rp) = region_paths(&self.dir, self.zoom, self.first + r as u64);
                let keys: Vec<&RecordBatch> = pending.iter().map(|p| &p.0).collect();
                let rows: Vec<&RecordBatch> = pending.iter().map(|p| &p.1).collect();
                append_batch(&kp, &gather(&keys, &picks)?)?;
                append_batch(&rp, &gather(&rows, &picks)?)?;
                self.rows[r].fetch_add(picks.len() as u64, Ordering::Relaxed);
                Ok(())
            })
        })
    }

    fn finish(mut self, pool: &rayon::ThreadPool) -> Result<Vec<RegionInfo>> {
        self.flush(pool)?;
        Ok(self
            .rows
            .iter()
            .enumerate()
            .map(|(i, n)| (self.zoom, self.first + i as u64, n.load(Ordering::Relaxed)))
            .filter(|r| r.2 > 0)
            .collect())
    }
}

fn gather_columns(batches: &[&RecordBatch], picks: &[(usize, usize)]) -> Result<Vec<ArrayRef>> {
    (0..batches[0].num_columns())
        .map(|c| {
            let cols: Vec<&dyn Array> = batches.iter().map(|b| b.column(c).as_ref()).collect();
            Ok(interleave(&cols, picks)?)
        })
        .collect()
}

fn gather(batches: &[&RecordBatch], picks: &[(usize, usize)]) -> Result<RecordBatch> {
    Ok(RecordBatch::try_new(
        batches[0].schema(),
        gather_columns(batches, picks)?,
    )?)
}

/// Splits one input batch into ordering columns and the columns stored in tiles.
struct InputSplitter {
    x: String,
    y: String,
    keys: Arc<Schema>,
    rows: Arc<Schema>,
}

impl InputSplitter {
    fn new(input: &Schema, x: &str, y: &str) -> Result<Self> {
        let row_id = input.field_with_name("row_id").map_err(|_| {
            anyhow!("Required 'row_id' (UInt64) column missing from the input stream")
        })?;
        if row_id.data_type() != &DataType::UInt64 {
            bail!(
                "Column 'row_id' must have Arrow DataType::UInt64, found {:?}",
                row_id.data_type()
            );
        }
        let mut stored = Vec::new();
        for f in input.fields() {
            let name = f.name().as_str();
            if name == x || name == y || name == SORT_KEY {
                continue;
            }
            if RESERVED_OUTPUT_COLUMNS.contains(&name) {
                bail!("Input column '{name}' collides with a reserved ArrowTiles column name");
            }
            if name.starts_with("__at_") {
                bail!("Input column '{name}' uses reserved '__at_' prefix");
            }
            // The row id comes first, so tiles can start with row_id, x_u16, y_u16, z
            let at = if name == "row_id" { 0 } else { stored.len() };
            stored.insert(at, f.clone());
        }
        let key_type = input.field_with_name(SORT_KEY)?.data_type().clone();
        Ok(InputSplitter {
            x: x.to_string(),
            y: y.to_string(),
            keys: Arc::new(Schema::new(vec![
                Field::new("x", DataType::Float64, false),
                Field::new("y", DataType::Float64, false),
                Field::new("row_id", DataType::UInt64, false),
                Field::new(SORT_KEY, key_type, true),
            ])),
            rows: export_schema_for(&Schema::new(stored))?,
        })
    }

    fn coordinate(&self, b: &RecordBatch, name: &str) -> Result<ArrayRef> {
        const BAD: &str = "Non-finite or NULL coordinate encountered; filter coordinates first";
        let col = column(b, name)?;
        if col.null_count() > 0 {
            bail!(BAD);
        }
        let v = cast(col, &DataType::Float64)?;
        let v = v.as_primitive::<Float64Type>().values();
        if v.iter().any(|f| !f.is_finite()) {
            bail!(BAD);
        }
        Ok(Arc::new(Float64Array::from_iter_values(
            v.iter().map(|f| f.clamp(0.0, 1.0)),
        )))
    }

    fn split(&self, b: &RecordBatch) -> Result<(RecordBatch, RecordBatch)> {
        let ids = column(b, "row_id")?;
        if ids.null_count() > 0 {
            bail!("Column 'row_id' contains NULL values");
        }
        let keys = RecordBatch::try_new(
            self.keys.clone(),
            vec![
                self.coordinate(b, &self.x)?,
                self.coordinate(b, &self.y)?,
                ids.clone(),
                column(b, SORT_KEY)?.clone(),
            ],
        )?;
        let cols = self
            .rows
            .fields()
            .iter()
            .map(|f| {
                let c = column(b, f.name())?;
                Ok(if c.data_type() == f.data_type() {
                    c.clone()
                } else {
                    cast(c, f.data_type())?
                })
            })
            .collect::<Result<Vec<_>>>()?;
        Ok((keys, RecordBatch::try_new(self.rows.clone(), cols)?))
    }
}

/// Step 1. Regions that would need more than `max_region_bytes` to build are split again.
#[pyfunction]
#[pyo3(signature = (stream_ptr, dir, region_zoom, max_region_bytes, x_col, y_col, rayon_threads=None))]
#[allow(clippy::too_many_arguments)]
pub fn scatter_regions(
    py: Python,
    stream_ptr: usize,
    dir: String,
    region_zoom: u8,
    max_region_bytes: u64,
    x_col: String,
    y_col: String,
    rayon_threads: Option<usize>,
) -> PyResult<Vec<RegionInfo>> {
    let run = || -> Result<Vec<RegionInfo>> {
        let mut reader = take_ffi_stream(stream_ptr)?;
        let pool = Arc::new(build_rayon_pool(rayon_threads)?);
        let splitter = InputSplitter::new(&reader.schema(), &x_col, &y_col)?;
        let dir = PathBuf::from(&dir);
        let zoom = region_zoom.min(MAX_SPILL_ZOOM);

        // Read from DuckDB here while a second thread sorts rows into regions
        let (send, recv) = sync_channel::<RecordBatch>(16);
        let worker = {
            let (pool, dir) = (pool.clone(), dir.clone());
            std::thread::spawn(move || -> Result<Vec<RegionInfo>> {
                let mut scatter = Scatter::new(&dir, (0, 0), zoom);
                for batch in recv {
                    let (keys, rows) = splitter.split(&batch)?;
                    scatter.push(&pool, keys, rows)?;
                }
                scatter.finish(&pool)
            })
        };
        let mut read_error: Option<anyhow::Error> = None;
        loop {
            if let Err(e) = py.check_signals() {
                read_error = Some(e.into());
                break;
            }
            match py.allow_threads(|| reader.next()) {
                Some(Ok(b)) if b.num_rows() == 0 => {}
                Some(Ok(b)) => {
                    if py.allow_threads(|| send.send(b)).is_err() {
                        break; // The worker stopped; its error is reported below
                    }
                }
                Some(Err(e)) => {
                    read_error = Some(e.into());
                    break;
                }
                None => break,
            }
        }
        drop(send);
        let done = py
            .allow_threads(|| worker.join())
            .map_err(|_| anyhow!("Region writer stopped unexpectedly"))?;
        if let Some(e) = read_error {
            return Err(e);
        }

        let mut queue = done?;
        let mut regions = Vec::new();
        while let Some(r) = queue.pop() {
            if r.0 >= MAX_SPILL_ZOOM || region_memory(&dir, &r)? <= max_region_bytes {
                regions.push(r);
                continue;
            }
            py.check_signals()?;
            queue.extend(py.allow_threads(|| split_region(&dir, &pool, r))?);
        }
        regions.sort_unstable();
        Ok(regions)
    };
    run().map_err(to_py_err)
}

fn split_region(dir: &Path, pool: &rayon::ThreadPool, r: RegionInfo) -> Result<Vec<RegionInfo>> {
    let (kp, rp) = region_paths(dir, r.0, r.1);
    let mut scatter = Scatter::new(dir, (r.0, r.1), (r.0 + 2).min(MAX_SPILL_ZOOM));
    // Both files were written together, so their batches line up
    let (send, recv) = sync_channel::<RecordBatch>(4);
    let keys = std::thread::spawn(move || {
        read_batches(&kp, |b| send.send(b).map_err(|_| anyhow!("Region split stopped")))
    });
    read_batches(&rp, |rows| {
        let k = recv.recv().map_err(|_| anyhow!("Region files do not match"))?;
        scatter.push(pool, k, rows)
    })?;
    drop(recv);
    keys.join().map_err(|_| anyhow!("Region reader stopped unexpectedly"))??;
    let children = scatter.finish(pool)?;
    let (kp, rp) = region_paths(dir, r.0, r.1);
    std::fs::remove_file(kp)?;
    std::fs::remove_file(rp)?;
    Ok(children)
}

pub fn to_py_err(e: anyhow::Error) -> PyErr {
    match e.downcast::<PyErr>() {
        Ok(p) => p,
        Err(e) => PyRuntimeError::new_err(e.to_string()),
    }
}

// ---------------------------------------------------------------------------------------------
// Step 2a: tiles above the regions
// ---------------------------------------------------------------------------------------------

#[derive(Clone, Copy)]
struct Rules {
    even: bool,
    nominal_zoom: u8,
    tile_cap: usize,
    leaf_cap: usize,
    grid: usize,
    descending: bool,
    allow_oversize: bool,
}

impl Rules {
    fn uses_grid(&self, z: u8) -> bool {
        self.even && z <= COARSE_MAX_Z && z < self.nominal_zoom
    }
    fn cap(&self, z: u8) -> usize {
        if z == MAX_SPILL_ZOOM {
            usize::MAX
        } else if z < self.nominal_zoom {
            self.tile_cap
        } else {
            self.leaf_cap
        }
    }
}

#[derive(Clone)]
struct Entry<V> {
    key: Key<V>,
    x: f64,
    y: f64,
}
impl<V: Ord> PartialEq for Entry<V> {
    fn eq(&self, o: &Self) -> bool {
        self.key == o.key
    }
}
impl<V: Ord> Eq for Entry<V> {}
impl<V: Ord> PartialOrd for Entry<V> {
    fn partial_cmp(&self, o: &Self) -> Option<std::cmp::Ordering> {
        Some(self.cmp(o))
    }
}
impl<V: Ord> Ord for Entry<V> {
    fn cmp(&self, o: &Self) -> std::cmp::Ordering {
        self.key.cmp(&o.key)
    }
}

enum TopTile<V> {
    /// One row per grid cell, locked by grid row so threads rarely wait for each other
    Grid(Vec<Mutex<Vec<Entry<V>>>>),
    /// The best `cap` rows, worst on top
    Best(Mutex<BinaryHeap<Entry<V>>>, usize),
}

struct Top<V> {
    rules: Rules,
    index: HashMap<(u8, u64), usize>,
    tiles: Vec<TopTile<V>>,
}

impl<V: KeyValue> Top<V> {
    fn new(regions: &[RegionInfo], rules: Rules) -> Self {
        let mut top = Top {
            rules,
            index: HashMap::new(),
            tiles: Vec::new(),
        };
        for &(zr, h, _) in regions {
            for z in 0..zr {
                let id = (z, h >> (2 * (zr - z)));
                if top.index.contains_key(&id) {
                    continue;
                }
                top.index.insert(id, top.tiles.len());
                top.tiles.push(if rules.uses_grid(z) {
                    let empty = Entry {
                        key: (NO_KEY, V::default(), 0),
                        x: 0.0,
                        y: 0.0,
                    };
                    TopTile::Grid(
                        (0..rules.grid)
                            .map(|_| Mutex::new(vec![empty.clone(); rules.grid]))
                            .collect(),
                    )
                } else {
                    TopTile::Best(Mutex::new(BinaryHeap::new()), rules.cap(z))
                });
            }
        }
        top
    }

    fn above(&self, region: RegionInfo) -> Vec<&TopTile<V>> {
        (0..region.0)
            .map(|z| &self.tiles[self.index[&(z, region.1 >> (2 * (region.0 - z)))]])
            .collect()
    }

    /// Offers a row to the tiles above its region. It takes the first place it can win; the row it
    /// displaces moves on in the same way. Safe to call from many threads.
    fn offer(&self, above: &[&TopTile<V>], cutoffs: &[Option<Key<V>>], mut e: Entry<V>) {
        let mut p = place(e.x, e.y);
        // Tiles above `e`, looked up again only once it is a displaced row from another region
        let mut moved = false;
        for z in 0..MAX_SPILL_ZOOM {
            let tile = if !moved {
                match above.get(z as usize) {
                    Some(t) => *t,
                    None => return,
                }
            } else {
                match self.index.get(&(z, hilbert_at(p.h, z))) {
                    Some(&i) => &self.tiles[i],
                    None => return, // Reached its region, which places it
                }
            };
            match tile {
                TopTile::Grid(rows) => {
                    let (lx, ly) = local_xy(e.x, e.y, p, z);
                    let cell = grid_cell(lx, ly, self.rules.grid);
                    let mut row = rows[cell / self.rules.grid].lock().unwrap();
                    let held = &mut row[cell % self.rules.grid];
                    if e < *held {
                        std::mem::swap(held, &mut e);
                        if e.key.0 == NO_KEY {
                            return;
                        }
                        moved = true;
                    }
                }
                TopTile::Best(heap, cap) => {
                    // A full tile only gets harder to enter, so an old cutoff is still safe
                    if !moved && matches!(&cutoffs[z as usize], Some(c) if e.key > *c) {
                        continue;
                    }
                    let mut heap = heap.lock().unwrap();
                    heap.push(e);
                    if heap.len() <= *cap {
                        return;
                    }
                    e = heap.pop().expect("heap is not empty");
                    moved = true;
                }
            }
            if moved {
                p = place(e.x, e.y);
            }
        }
    }

    /// The worst row each full tile currently holds
    fn cutoffs(&self, above: &[&TopTile<V>]) -> Vec<Option<Key<V>>> {
        above
            .iter()
            .map(|t| match t {
                TopTile::Best(heap, cap) => {
                    let heap = heap.lock().unwrap();
                    (heap.len() >= *cap)
                        .then(|| heap.peek().map(|w| w.key.clone()))
                        .flatten()
                }
                TopTile::Grid(_) => None,
            })
            .collect()
    }
}

/// Finished tiles above the regions: which row, if any, holds each place
struct Settled<V> {
    grid: usize,
    index: HashMap<(u8, u64), usize>,
    tiles: Vec<SettledTile<V>>,
}

enum SettledTile<V> {
    Grid(Vec<Key<V>>),
    /// Cutoff, or `None` if the tile is not full
    Best(Option<Key<V>>),
}

impl<V: KeyValue> Settled<V> {
    fn from(top: Top<V>) -> Self {
        let tiles = top.tiles.into_iter().map(|t| match t {
            TopTile::Grid(rows) => SettledTile::Grid(
                rows.into_iter()
                    .flat_map(|r| r.into_inner().unwrap())
                    .map(|e| e.key)
                    .collect(),
            ),
            TopTile::Best(heap, cap) => {
                let heap = heap.into_inner().unwrap();
                SettledTile::Best(if heap.len() < cap {
                    None
                } else {
                    heap.peek().map(|w| w.key.clone())
                })
            }
        });
        Settled {
            grid: top.rules.grid,
            tiles: tiles.collect(),
            index: top.index,
        }
    }

    fn above(&self, region: RegionInfo) -> Vec<&SettledTile<V>> {
        (0..region.0)
            .map(|z| &self.tiles[self.index[&(z, region.1 >> (2 * (region.0 - z)))]])
            .collect()
    }

    /// The zoom above the region that keeps this row, if any
    fn kept_at(&self, above: &[&SettledTile<V>], key: &Key<V>, x: f64, y: f64) -> Option<u8> {
        let p = place(x, y);
        let kept = above.iter().enumerate().position(|(z, tile)| match tile {
            SettledTile::Grid(cells) => {
                let (lx, ly) = local_xy(x, y, p, z as u8);
                *key == cells[grid_cell(lx, ly, self.grid)]
            }
            SettledTile::Best(None) => true,
            SettledTile::Best(Some(worst)) => key <= worst,
        });
        kept.map(|z| z as u8)
    }
}

// ---------------------------------------------------------------------------------------------
// Repeated rows
// ---------------------------------------------------------------------------------------------

/// Rows of a region that look the same as another one: equal position and equal stored values.
/// Returns `(group, row)`, by group and then by row_id. Whether they are the same row can only be
/// told from the source, which may hold more columns, or more precise ones, than the tiles do.
/// Maps cannot be compared here, so they are left to the source as well.
fn find_lookalikes<V: KeyValue>(k: &KeyRows<V>, rows_path: &Path) -> Result<Vec<(u32, u32)>> {
    let spot = |i: usize| {
        let h = k.x[i].to_bits().wrapping_mul(0x9E37_79B9_7F4A_7C15)
            ^ k.y[i].to_bits().wrapping_mul(0xC2B2_AE3D_27D4_EB4F);
        h ^ (h >> 29)
    };
    let mut spots: Vec<u64> = (0..k.x.len()).into_par_iter().map(spot).collect();
    spots.par_sort_unstable();
    let mut twice: Vec<u64> = spots
        .par_windows(2)
        .filter(|w| w[0] == w[1])
        .map(|w| w[0])
        .collect();
    drop(spots);
    twice.dedup();
    if twice.is_empty() {
        return Ok(Vec::new());
    }
    let shared: Vec<u32> = (0..k.x.len() as u32)
        .into_par_iter()
        .filter(|&i| twice.binary_search(&spot(i as usize)).is_ok())
        .collect();
    drop(twice);

    // Keep the values of only those rows that share a position with another
    let mut values = None;
    let (mut row, mut next) = (0_usize, 0_usize);
    read_batches(rows_path, |b| {
        let end = row + b.num_rows();
        let to = next + shared[next..].partition_point(|&i| (i as usize) < end);
        let picks = shared[next..to].iter().map(|&i| i - row as u32);
        let picks = UInt32Array::from_iter_values(picks);
        (row, next) = (end, to);
        if picks.is_empty() {
            return Ok(());
        }
        let picked = take_record_batch(&b, &picks)?;
        let cols: Vec<ArrayRef> = (picked.schema().fields().iter().zip(picked.columns()))
            .filter(|(f, _)| f.name() != "row_id")
            .map(|(_, c)| c.clone())
            .filter(|c| RowConverter::supports_fields(&[SortField::new(c.data_type().clone())]))
            .collect();
        if cols.is_empty() {
            return Ok(());
        }
        if values.is_none() {
            let sorts = cols.iter().map(|c| SortField::new(c.data_type().clone()));
            let conv = RowConverter::new(sorts.collect())?;
            let rows = conv.empty_rows(shared.len(), 0);
            values = Some((conv, rows));
        }
        let (conv, rows) = values.as_mut().expect("set above");
        Ok(conv.append(rows, &cols)?)
    })?;
    let values = values.map(|v| v.1);

    let mut order: Vec<u32> = (0..shared.len() as u32).collect();
    let same = |a: u32, b: u32| {
        let (i, j) = (shared[a as usize] as usize, shared[b as usize] as usize);
        (k.x[i].to_bits(), k.y[i].to_bits())
            .cmp(&(k.x[j].to_bits(), k.y[j].to_bits()))
            .then_with(|| match &values {
                Some(v) => v.row(a as usize).cmp(&v.row(b as usize)),
                None => std::cmp::Ordering::Equal,
            })
    };
    let id = |a: u32| k.keys[shared[a as usize] as usize].2;
    order.par_sort_unstable_by(|&a, &b| same(a, b).then_with(|| id(a).cmp(&id(b))));
    Ok(order
        .chunk_by(|&a, &b| same(a, b).is_eq())
        .filter(|g| g.len() > 1)
        .enumerate()
        .flat_map(|(n, g)| g.iter().map(move |&a| (n as u32, a)))
        .map(|(n, a)| (n, shared[a as usize]))
        .collect())
}

/// Look-alike rows of all regions, written to a file for the builder to compare in the source.
struct Lookalikes {
    path: PathBuf,
    file: Option<StreamWriter<BufWriter<File>>>,
    groups: u64,
}

impl Lookalikes {
    fn add<V>(&mut self, found: &[(u32, u32)], k: &KeyRows<V>) -> Result<()> {
        let Some(last) = found.last() else {
            return Ok(());
        };
        let groups = found.iter().map(|f| self.groups + f.0 as u64);
        let batch = RecordBatch::try_from_iter([
            ("grp", Arc::new(UInt64Array::from_iter_values(groups)) as ArrayRef),
            ("row_id", row_ids(found, k)),
        ])?;
        self.groups += last.0 as u64 + 1;
        if self.file.is_none() {
            let file = BufWriter::with_capacity(1 << 20, File::create(&self.path)?);
            self.file = Some(StreamWriter::try_new(file, batch.schema_ref())?);
        }
        Ok(self.file.as_mut().expect("opened above").write(&batch)?)
    }

    /// Asks the builder which of these rows repeat an earlier one. Returns their row ids, sorted.
    fn confirm(self, py: Python, compare: &Bound<'_, PyAny>) -> Result<Vec<u64>> {
        let Some(mut file) = self.file else {
            return Ok(Vec::new());
        };
        file.finish()?;
        file.get_mut().flush()?;
        drop(file);
        let answer = self.path.with_file_name("repeats.arrow");
        compare.call1((
            self.path.to_string_lossy().as_ref(),
            answer.to_string_lossy().as_ref(),
        ))?;
        let mut ids: Vec<u64> = Vec::new();
        read_batches(&answer, |b| {
            ids.extend_from_slice(b.column(0).as_primitive::<UInt64Type>().values());
            Ok(())
        })?;
        std::fs::remove_file(&answer)?;
        std::fs::remove_file(&self.path)?;
        py.allow_threads(|| ids.par_sort_unstable());
        Ok(ids)
    }
}

fn row_ids<V>(found: &[(u32, u32)], k: &KeyRows<V>) -> ArrayRef {
    let ids = found.iter().map(|f| k.keys[f.1 as usize].2);
    Arc::new(UInt64Array::from_iter_values(ids))
}

fn batch_starts(batches: &[RecordBatch]) -> Vec<usize> {
    batches
        .iter()
        .scan(0, |at, b| {
            let start = *at;
            *at += b.num_rows();
            Some(start)
        })
        .collect()
}

fn locate(starts: &[usize], row: u32) -> (usize, usize) {
    let b = starts.partition_point(|&s| s <= row as usize) - 1;
    (b, row as usize - starts[b])
}

// ---------------------------------------------------------------------------------------------
// Step 2b: build regions
// ---------------------------------------------------------------------------------------------

/// Free places in the tiles of one region, filled in strict priority order.
struct Places {
    rules: Rules,
    zoom: u8,
    root: u64,
    counts: Vec<HashMap<u64, usize>>,
    dense: Vec<Vec<u32>>,
    /// Taken grid cells, one bit each, by depth and tile
    cells: Vec<Vec<Vec<u64>>>,
}

const DENSE_LEVELS: u8 = 6;

impl Places {
    fn new(region: RegionInfo, rules: Rules) -> Self {
        Places {
            rules,
            zoom: region.0,
            root: region.1,
            counts: vec![HashMap::new(); MAX_SPILL_ZOOM as usize + 1],
            dense: vec![Vec::new(); DENSE_LEVELS as usize],
            cells: vec![Vec::new(); COARSE_MAX_Z as usize + 1],
        }
    }

    fn take(&mut self, x: f64, y: f64) -> (u8, u64) {
        let p = place(x, y);
        for z in self.zoom..=MAX_SPILL_ZOOM {
            let h = hilbert_at(p.h, z);
            if self.rules.uses_grid(z) {
                let (lx, ly) = local_xy(x, y, p, z);
                let grid = self.rules.grid;
                let cell = grid_cell(lx, ly, grid);
                let depth = z - self.zoom;
                let level = &mut self.cells[depth as usize];
                if level.is_empty() {
                    level.resize(1 << (2 * depth), Vec::new());
                }
                let bits = &mut level[(h - (self.root << (2 * depth))) as usize];
                if bits.is_empty() {
                    bits.resize((grid * grid).div_ceil(64), 0);
                }
                let mask = 1_u64 << (cell & 63);
                if bits[cell >> 6] & mask == 0 {
                    bits[cell >> 6] |= mask;
                    return (z, h);
                }
                continue;
            }
            let cap = self.rules.cap(z);
            let depth = z - self.zoom;
            if depth < DENSE_LEVELS {
                let level = &mut self.dense[depth as usize];
                if level.is_empty() {
                    level.resize(1 << (2 * depth), 0);
                }
                let count = &mut level[(h - (self.root << (2 * depth))) as usize];
                if (*count as usize) < cap {
                    *count += 1;
                    return (z, h);
                }
            } else {
                let count = self.counts[z as usize].entry(h).or_insert(0);
                if *count < cap {
                    *count += 1;
                    return (z, h);
                }
            }
        }
        unreachable!("the deepest zoom has no limit")
    }
}

/// Rows of a region that belong to tiles above it
struct TopRows<V> {
    batches: Vec<RecordBatch>,
    rows: Vec<(u64, Key<V>, u32)>,
}

/// A compressed tile on disk, or in v0.2 one piece of it
#[derive(Clone, Copy)]
pub struct TileEntry {
    pub id: u64,
    pub rows: u32,
    pub offset: u64,
    pub len: u32,
}

/// Reads at a position. Several threads may use the same file.
pub fn read_at(file: &File, buf: &mut [u8], offset: u64) -> Result<()> {
    #[cfg(unix)]
    std::os::unix::fs::FileExt::read_exact_at(file, buf, offset)?;
    #[cfg(windows)]
    {
        let mut done = 0;
        while done < buf.len() {
            let at = offset + done as u64;
            match std::os::windows::fs::FileExt::seek_read(file, &mut buf[done..], at)? {
                0 => bail!("Unexpected end of file"),
                n => done += n,
            }
        }
    }
    Ok(())
}

/// Compressed tiles waiting on disk to be copied into the archive in order.
#[pyclass]
pub struct PackedTiles {
    path: PathBuf,
    entries: Vec<TileEntry>,
    #[pyo3(get)]
    max_zoom: u8,
    #[pyo3(get)]
    max_rows_deepest: u32,
    #[pyo3(get)]
    total_rows: u64,
    #[pyo3(get)]
    repeated_rows: u64,
    /// NULLs in rows that were dropped as repeats, by column
    #[pyo3(get)]
    dropped_nulls: HashMap<String, u64>,
    /// v0.2: `lanes`, `area` and `groups` of the metadata, and `counts` for its stats, as JSON
    #[pyo3(get)]
    v02_metadata: Option<String>,
    /// Lanes that hold rows of the table. The others hold counts and sums.
    pub column_lanes: u64,
}

impl PackedTiles {
    pub fn for_each(&self, mut f: impl FnMut(u64, u32, &[u8]) -> Result<()>) -> Result<()> {
        let mut file = File::open(&self.path)?;
        let mut buf = Vec::new();
        let mut at = u64::MAX;
        for e in &self.entries {
            if e.offset != at {
                file.seek(SeekFrom::Start(e.offset))?;
            }
            buf.resize(e.len as usize, 0);
            file.read_exact(&mut buf)?;
            at = e.offset + e.len as u64;
            f(e.id, e.rows, &buf)?;
        }
        Ok(())
    }
}

pub struct TileSink {
    file: BufWriter<File>,
    offset: u64,
    entries: Vec<TileEntry>,
}

impl TileSink {
    pub fn write(&mut self, (id, rows, bytes): PackedTile) -> Result<()> {
        self.file.write_all(&bytes)?;
        self.entries.push(TileEntry {
            id,
            rows,
            offset: self.offset,
            len: bytes.len() as u32,
        });
        self.offset += bytes.len() as u64;
        Ok(())
    }
}

/// The columns of a tile: row_id, x_u16, y_u16, z, then the stored values.
fn tile_schema(stored: &Schema) -> Result<Arc<Schema>> {
    let mut fields: Vec<_> = stored.fields().iter().cloned().collect();
    let places = [
        ("x_u16", DataType::UInt16),
        ("y_u16", DataType::UInt16),
        ("z", DataType::UInt8),
    ];
    fields.splice(
        1..1,
        places.map(|(name, dt)| Arc::new(Field::new(name, dt, false))),
    );
    export_schema_for(&Schema::new(fields))
}

/// Builds one tile from rows already in drawing order.
fn build_tile(
    schema: &Arc<Schema>,
    batches: &[&RecordBatch],
    picks: &[(usize, usize)],
    x: Vec<u16>,
    y: Vec<u16>,
    z: u8,
) -> Result<RecordBatch> {
    let mut cols = gather_columns(batches, picks)?;
    let places: [ArrayRef; 3] = [
        Arc::new(UInt16Array::from(x)),
        Arc::new(UInt16Array::from(y)),
        Arc::new(UInt8Array::from(vec![z; picks.len()])),
    ];
    cols.splice(1..1, places);
    Ok(RecordBatch::try_new(schema.clone(), cols)?)
}

fn zoom_of(tid: u64) -> u8 {
    (0..=MAX_SPILL_ZOOM)
        .rev()
        .find(|&z| PYRAMID_SIZE_BY_ZOOM[z as usize] <= tid)
        .unwrap_or(0)
}

struct Build<'a, V> {
    dir: &'a Path,
    rules: Rules,
    max_rows: u32,
    schema: Arc<Schema>,
    /// `None` for v0.1
    lanes: Option<&'a Format2>,
    top: &'a Settled<V>,
    sink: &'a Mutex<TileSink>,
    top_rows: &'a Mutex<Vec<TopRows<V>>>,
    dropped_nulls: &'a Mutex<HashMap<String, u64>>,
    remove_inputs: bool,
}

impl<V: KeyValue> Build<'_, V> {
    /// Compresses a finished tile, whole or as one piece per lane, and writes it to disk.
    fn write(&self, batch: RecordBatch, tid: u64) -> Result<()> {
        let pieces = match self.lanes {
            None => vec![compress_tile(&self.schema, batch, tid, self.max_rows)?],
            Some(lanes) => lanes.pack(&batch, tid, self.max_rows)?,
        };
        let mut sink = self.sink.lock().unwrap();
        pieces.into_iter().try_for_each(|p| sink.write(p))
    }

    fn region(&self, region: RegionInfo, repeats: &[u32]) -> Result<()> {
        let (kp, rp) = region_paths(self.dir, region.0, region.1);
        let k: KeyRows<V> = load_keys(&kp, region.2 as usize, self.rules.descending)?;
        let batches = load_batches(&rp)?;
        let refs: Vec<&RecordBatch> = batches.iter().collect();
        let starts = batch_starts(&batches);
        let above = self.top.above(region);

        let kept: Vec<Option<u8>> = (0..k.x.len())
            .into_par_iter()
            .with_min_len(65_536)
            .map(|i| self.top.kept_at(&above, &k.keys[i], k.x[i], k.y[i]))
            .collect();
        let mut dropped = vec![false; if repeats.is_empty() { 0 } else { k.x.len() }];
        repeats.iter().for_each(|&i| dropped[i as usize] = true);
        let is_dropped = |i: u32| !dropped.is_empty() && dropped[i as usize];
        for &i in repeats {
            let (b, row) = locate(&starts, i);
            for (f, c) in batches[b].schema().fields().iter().zip(batches[b].columns()) {
                if c.is_null(row) {
                    let mut nulls = self.dropped_nulls.lock().unwrap();
                    *nulls.entry(f.name().clone()).or_insert(0) += 1;
                }
            }
        }

        // Rows for the tiles above, with their final position in that tile
        let up: Vec<u32> = (0..k.x.len() as u32)
            .filter(|&i| kept[i as usize].is_some() && !is_dropped(i))
            .collect();
        if !up.is_empty() {
            let picks: Vec<_> = up.iter().map(|&i| locate(&starts, i)).collect();
            let mut cols = gather_columns(&refs, &picks)?;
            let (mut xs, mut ys, mut zs) = (Vec::new(), Vec::new(), Vec::new());
            let mut rows = Vec::with_capacity(up.len());
            for (n, &i) in up.iter().enumerate() {
                let i = i as usize;
                let z = kept[i].expect("filtered above");
                let p = place(k.x[i], k.y[i]);
                let (lx, ly) = local_xy(k.x[i], k.y[i], p, z);
                xs.push(quantize(lx));
                ys.push(quantize(ly));
                zs.push(z);
                rows.push((tile_id(z, hilbert_at(p.h, z)), k.keys[i].clone(), n as u32));
            }
            let places: [ArrayRef; 3] = [
                Arc::new(UInt16Array::from(xs)),
                Arc::new(UInt16Array::from(ys)),
                Arc::new(UInt8Array::from(zs)),
            ];
            cols.splice(1..1, places);
            let batch = RecordBatch::try_new(self.schema.clone(), cols)?;
            self.top_rows.lock().unwrap().push(TopRows {
                batches: vec![batch],
                rows,
            });
        }

        // The rest, highest priority first, each taking the first free place
        let mut order: Vec<(Key<V>, u32)> = (0..k.x.len() as u32)
            .filter(|&i| kept[i as usize].is_none() && !is_dropped(i))
            .map(|i| (k.keys[i as usize].clone(), i))
            .collect();
        drop(kept);
        order.par_sort_unstable();
        let mut places = Places::new(region, self.rules);
        let mut placed: Vec<(u64, u32)> = order
            .into_iter()
            .map(|(_, i)| {
                let (z, h) = places.take(k.x[i as usize], k.y[i as usize]);
                (tile_id(z, h), i)
            })
            .collect();
        placed.par_sort_by_key(|p| p.0); // Stable: keeps priority order inside a tile

        let tiles: Vec<&[(u64, u32)]> = placed.chunk_by(|a, b| a.0 == b.0).collect();
        tiles.into_par_iter().try_for_each(|rows| {
            let tid = rows[0].0;
            let z = zoom_of(tid);
            if z == MAX_SPILL_ZOOM && rows.len() > self.max_rows as usize {
                bail!(
                    "Leaf tile at z=20 exceeded max_tile_rows ({}) with {} rows (exact-duplicate coordinates). Pass --allow-oversize-leaves to permit.",
                    self.max_rows,
                    rows.len()
                );
            }
            let mut picks = Vec::with_capacity(rows.len());
            let (mut xs, mut ys) = (Vec::with_capacity(rows.len()), Vec::with_capacity(rows.len()));
            for &(_, i) in rows {
                picks.push(locate(&starts, i));
                let (x, y) = (k.x[i as usize], k.y[i as usize]);
                let (lx, ly) = local_xy(x, y, place(x, y), z);
                xs.push(quantize(lx));
                ys.push(quantize(ly));
            }
            self.write(build_tile(&self.schema, &refs, &picks, xs, ys, z)?, tid)
        })?;
        if self.remove_inputs {
            std::fs::remove_file(kp)?;
            std::fs::remove_file(rp)?;
        }
        Ok(())
    }

    fn top_tiles(&self) -> Result<()> {
        let chunks = std::mem::take(&mut *self.top_rows.lock().unwrap());
        let batches: Vec<&RecordBatch> = chunks.iter().flat_map(|c| &c.batches).collect();
        let mut rows: Vec<(u64, &Key<V>, usize, u32)> = chunks
            .iter()
            .enumerate()
            .flat_map(|(c, t)| t.rows.iter().map(move |(tid, key, i)| (*tid, key, c, *i)))
            .collect();
        rows.par_sort_unstable();
        let tiles: Vec<_> = rows.chunk_by(|a, b| a.0 == b.0).collect();
        tiles.into_par_iter().try_for_each(|rows| {
            let tid = rows[0].0;
            let picks: Vec<_> = rows.iter().map(|r| (r.2, r.3 as usize)).collect();
            self.write(gather(&batches, &picks)?, tid)
        })
    }
}

/// Runs `work` on regions, given as `(memory, region)`, largest first, keeping the memory of
/// those in progress under `budget`.
fn in_groups(
    py: Python,
    pool: &rayon::ThreadPool,
    mut sized: Vec<(u64, usize)>,
    budget: u64,
    work: impl Fn(usize) -> Result<()> + Sync,
) -> Result<()> {
    sized.sort_unstable_by(|a, b| b.cmp(a));
    let mut at = 0;
    while at < sized.len() {
        py.check_signals()?;
        let (mut end, mut used) = (at, 0);
        while end < sized.len() && (end == at || used + sized[end].0 <= budget) {
            used += sized[end].0;
            end += 1;
        }
        let group = &sized[at..end];
        py.allow_threads(|| {
            pool.install(|| group.par_iter().with_max_len(1).try_for_each(|&(_, i)| work(i)))
        })?;
        at = end;
    }
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn pack_typed<V: KeyValue>(
    py: Python,
    pool: &rayon::ThreadPool,
    dir: &Path,
    regions: &[RegionInfo],
    rules: Rules,
    repeated: &str,
    compare: &Bound<'_, PyAny>,
    budget: u64,
    remove_inputs: bool,
    v02: &Option<V02Options>,
) -> Result<PackedTiles> {
    // 2a. Which rows the tiles above the regions keep, and which rows look the same
    let (check, dropping) = (repeated != "keep", repeated == "drop");
    let top = Top::<V>::new(regions, rules);
    let lookalikes = Mutex::new(Lookalikes {
        path: dir.join("lookalikes.arrow"),
        file: None,
        groups: 0,
    });
    // Rows that may be dropped are offered later if they turn out to differ from the others.
    // That gives the same result, because rows may arrive in any order.
    let held: Vec<Held> = regions.iter().map(|_| Held::default()).collect();
    let offer = |region: RegionInfo, k: &KeyRows<V>, rows: &[u32]| {
        let above = top.above(region);
        rows.par_chunks(SCAN_ROWS).for_each(|rows| {
            let cutoffs = top.cutoffs(&above);
            for &i in rows {
                let i = i as usize;
                let entry = Entry {
                    key: k.keys[i].clone(),
                    x: k.x[i],
                    y: k.y[i],
                };
                top.offer(&above, &cutoffs, entry);
            }
        });
    };
    let sizes = (regions.iter().enumerate())
        .map(|(i, r)| Ok((scan_memory(dir, r, check)?, i)))
        .collect::<Result<Vec<_>>>()?;
    in_groups(py, pool, sizes, budget, |i| {
        let region = regions[i];
        let (kp, rp) = region_paths(dir, region.0, region.1);
        let k: KeyRows<V> = load_keys(&kp, region.2 as usize, rules.descending)?;
        let mut hold = Vec::new();
        if check {
            let found = find_lookalikes(&k, &rp)?;
            lookalikes.lock().unwrap().add(&found, &k)?;
            if dropping {
                // The first of each group stays whatever the source says
                hold = found
                    .windows(2)
                    .filter(|w| w[0].0 == w[1].0)
                    .map(|w| (w[1].1, k.keys[w[1].1 as usize].2))
                    .collect();
                hold.sort_unstable();
            }
        }
        if region.0 > 0 {
            let rows: Vec<u32> = (0..k.x.len() as u32)
                .filter(|r| hold.is_empty() || hold.binary_search_by_key(r, |h| h.0).is_err())
                .collect();
            offer(region, &k, &rows);
        }
        *held[i].lock().unwrap() = hold;
        Ok(())
    })?;

    // Only the source can tell whether they are repeated rows
    let same = lookalikes.into_inner().unwrap().confirm(py, compare)?;
    let repeated_rows = same.len() as u64;
    if repeated == "error" && repeated_rows > 0 {
        bail!("Input contains {repeated_rows} repeated row(s): same position and same values in every column");
    }
    let is_repeat = |h: &(u32, u64)| same.binary_search(&h.1).is_ok();
    let mut sizes = Vec::new();
    for (i, h) in held.iter().enumerate() {
        if regions[i].0 > 0 && !h.lock().unwrap().iter().all(is_repeat) {
            sizes.push((scan_memory(dir, &regions[i], false)?, i));
        }
    }
    in_groups(py, pool, sizes, budget, |i| {
        let region = regions[i];
        let (kp, _) = region_paths(dir, region.0, region.1);
        let k: KeyRows<V> = load_keys(&kp, region.2 as usize, rules.descending)?;
        let hold = held[i].lock().unwrap();
        let differ: Vec<u32> = hold.iter().filter(|h| !is_repeat(h)).map(|h| h.0).collect();
        offer(region, &k, &differ);
        Ok(())
    })?;
    let repeats: Vec<Mutex<Vec<u32>>> = held
        .into_iter()
        .map(|h| h.into_inner().unwrap())
        .map(|h| Mutex::new(h.iter().filter(|h| is_repeat(h)).map(|h| h.0).collect()))
        .collect();
    drop(same);
    let top = Settled::from(top);

    // 2b. Build every region
    let (_, rp) = region_paths(dir, regions[0].0, regions[0].1);
    let stored = StreamReader::try_new(BufReader::new(File::open(rp)?), None)?.schema();
    let schema = tile_schema(&stored)?;
    let lanes = match v02 {
        None => None,
        Some((area, groups, max_group_rows)) => {
            Some(Format2::new(&schema, area.as_deref(), groups, *max_group_rows)?)
        }
    };
    let path = dir.join("tiles.bin");
    let sink = Mutex::new(TileSink {
        file: BufWriter::with_capacity(1 << 20, File::create(&path)?),
        offset: 0,
        entries: Vec::new(),
    });
    let top_rows = Mutex::new(Vec::new());
    let dropped_nulls = Mutex::new(HashMap::new());
    let build = Build {
        dir,
        rules,
        max_rows: if rules.allow_oversize {
            u32::MAX
        } else {
            rules.leaf_cap as u32
        },
        schema,
        lanes: lanes.as_ref(),
        top: &top,
        sink: &sink,
        top_rows: &top_rows,
        dropped_nulls: &dropped_nulls,
        remove_inputs,
    };
    let sizes = (regions.iter().enumerate())
        .map(|(i, r)| Ok((region_memory(dir, r)?, i)))
        .collect::<Result<Vec<_>>>()?;
    in_groups(py, pool, sizes, budget, |i| {
        let dropped = std::mem::take(&mut *repeats[i].lock().unwrap());
        build.region(regions[i], &dropped)
    })?;
    py.allow_threads(|| pool.install(|| build.top_tiles()))?;

    let mut sink = sink.into_inner().unwrap();
    sink.file.flush()?;
    let mut entries = std::mem::take(&mut sink.entries);
    entries.sort_unstable_by_key(|e| e.id);
    let tiles = &entries[..entries.partition_point(|e| e.id < LANE_STEP)];
    let deepest = tiles.iter().filter(|e| zoom_of(e.id) == MAX_SPILL_ZOOM);
    let mut packed = PackedTiles {
        path,
        max_zoom: tiles.last().map_or(0, |e| zoom_of(e.id)),
        max_rows_deepest: deepest.map(|e| e.rows).max().unwrap_or(0),
        total_rows: tiles.iter().map(|e| e.rows as u64).sum(),
        repeated_rows,
        dropped_nulls: dropped_nulls.into_inner().unwrap(),
        v02_metadata: None,
        column_lanes: lanes.as_ref().map_or(1, |l| l.column_lanes()),
        entries,
    };
    if let Some(lanes) = lanes {
        let threads = pool.current_num_threads();
        let meta = py.allow_threads(|| {
            pool.install(|| lanes.finish(&packed.path, &packed.entries, &mut sink, budget, threads))
        })?;
        packed.v02_metadata = Some(meta);
        sink.file.flush()?;
        packed.entries.append(&mut sink.entries);
        packed.entries.sort_unstable_by_key(|e| e.id);
    }
    Ok(packed)
}

/// v0.2 only: `metadata.area` without lane numbers as JSON, the columns to count by group, and the
/// most rows such a count may have
type V02Options = (Option<String>, Vec<String>, usize);

/// Step 2. `repeated` says what to do with rows equal in position and every column:
/// "warn" counts them, "drop" keeps one of each, "error" stops, "keep" skips the check.
/// `compare(rows, answer)` settles which look-alike rows are equal in the source. It reads
/// `(grp, row_id)` from the first Arrow file and writes the ids of the repeats to the second.
/// `v02` makes v0.2 tiles; without it they are v0.1.
#[pyfunction]
#[pyo3(signature = (
    dir, regions, sampling, nominal_max_zoom, tile_capacity, max_tile_rows, grid_size,
    allow_oversize_leaves, descending, repeated, compare, memory_budget, remove_inputs,
    rayon_threads=None, v02=None
))]
#[allow(clippy::too_many_arguments)]
pub fn pack_regions(
    py: Python,
    dir: String,
    regions: Vec<RegionInfo>,
    sampling: String,
    nominal_max_zoom: u8,
    tile_capacity: u32,
    max_tile_rows: u32,
    grid_size: usize,
    allow_oversize_leaves: bool,
    descending: bool,
    repeated: String,
    compare: Bound<'_, PyAny>,
    memory_budget: u64,
    remove_inputs: bool,
    rayon_threads: Option<usize>,
    v02: Option<V02Options>,
) -> PyResult<PackedTiles> {
    let run = || -> Result<PackedTiles> {
        let even = match sampling.as_str() {
            "even_coverage" => true,
            "proportional" => false,
            other => bail!(
                "Unsupported sampling_mode '{}': expected 'even_coverage' or 'proportional'",
                other
            ),
        };
        if !matches!(repeated.as_str(), "warn" | "drop" | "error" | "keep") {
            bail!("Unsupported repeated-row setting '{repeated}'");
        }
        if regions.is_empty() {
            bail!("No regions to build");
        }
        let tile_cap = tile_capacity.max(1);
        let rules = Rules {
            even,
            nominal_zoom: nominal_max_zoom.min(MAX_SPILL_ZOOM),
            tile_cap: tile_cap as usize,
            leaf_cap: max_tile_rows.max(tile_cap) as usize,
            grid: grid_size.clamp(16, 512),
            descending,
            allow_oversize: allow_oversize_leaves,
        };
        let pool = build_rayon_pool(rayon_threads)?;
        let dir = PathBuf::from(&dir);
        let (kp, _) = region_paths(&dir, regions[0].0, regions[0].1);
        let schema = StreamReader::try_new(BufReader::new(File::open(kp)?), None)?.schema();
        let args = (&pool, dir.as_path(), regions.as_slice());
        if fits_u64(schema.field(3).data_type()) {
            pack_typed::<u64>(
                py, args.0, args.1, args.2, rules, &repeated, &compare, memory_budget, remove_inputs, &v02,
            )
        } else {
            pack_typed::<Box<[u8]>>(
                py, args.0, args.1, args.2, rules, &repeated, &compare, memory_budget, remove_inputs, &v02,
            )
        }
    };
    run().map_err(to_py_err)
}
