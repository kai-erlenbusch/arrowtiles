use std::fs::File;
use std::io::BufWriter;
use std::sync::Arc;

use anyhow::Result;
use arrow::array::{
    make_array, new_empty_array, Array, MutableArrayData, RecordBatch, RecordBatchReader,
    UInt64Array,
};
use arrow::compute::cast;
use arrow::datatypes::{DataType, Field, Schema};
use arrow::ipc::writer::{IpcWriteOptions, StreamWriter};
use base64::prelude::BASE64_STANDARD;
use base64::Engine;
use pmtiles::{Compression, Compressor, PmTilesWriter, TileType, PYRAMID_SIZE_BY_ZOOM};
use pyo3::exceptions::{PyIOError, PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use rayon::prelude::*;
use serde_json::json;

mod packing;
mod regions;
mod summaries;

const MAX_SPILL_ZOOM: u8 = 20;
const COARSE_MAX_Z: u8 = 6;

const MAX_COMPRESSED_TILE_BYTES: usize = 64 * 1024 * 1024;

const RESERVED_OUTPUT_COLUMNS: &[&str] = &["x_u16", "y_u16", "z", "final_tile_id"];

const RESERVED_METADATA_KEYS: &[&str] = &[
    "format",
    "version",
    "tiling",
    "required_features",
    "arrow_schema",
    "bounds",
    "priority",
    "sampling",
    "grid_size",
    "nominal_max_zoom",
    "tile_capacity",
    "max_tile_rows",
    "total_rows",
    "dropped_rows",
    "dropped_columns",
    "stats",
    "tile_stats",
    "view",
    "layers",
    "edges",
];

/// Set by the builder in v0.2 archives (SPEC §7). Free for custom use in v0.1.
const V02_METADATA_KEYS: &[&str] = &["lanes", "area", "groups", "block_rows"];

fn take_ffi_stream(stream_ptr: usize) -> Result<arrow::ffi_stream::ArrowArrayStreamReader> {
    if stream_ptr == 0 {
        anyhow::bail!("Null FFI_ArrowArrayStream pointer passed across FFI boundary");
    }
    let ptr = stream_ptr as *mut arrow::ffi_stream::FFI_ArrowArrayStream;
    let stream =
        unsafe { std::ptr::replace(ptr, arrow::ffi_stream::FFI_ArrowArrayStream::empty()) };
    Ok(arrow::ffi_stream::ArrowArrayStreamReader::try_new(stream)?)
}

fn build_rayon_pool(rayon_threads: Option<usize>) -> Result<rayon::ThreadPool> {
    let mut builder = rayon::ThreadPoolBuilder::new();
    if let Some(n) = rayon_threads {
        builder = builder.num_threads(n.max(1));
    }
    builder
        .build()
        .map_err(|e| anyhow::anyhow!("Failed to initialize scoped Rayon thread pool: {}", e))
}

#[pyfunction]
fn init_threadpool(_threads: usize) -> PyResult<()> {
    Ok(())
}

struct PrecompressedZstd;

impl Compressor for PrecompressedZstd {
    fn compression(&self) -> Compression {
        Compression::Zstd
    }

    fn compress(
        &self,
        f: &mut dyn FnMut(&mut dyn std::io::Write) -> std::io::Result<()>,
        writer: &mut dyn std::io::Write,
    ) -> pmtiles::PmtResult<()> {
        f(writer)?;
        Ok(())
    }
}

/// Canonicalize an Arrow column before IPC serialization so `offset == 0`,
/// trailing validity/boolean padding bits are zeroed, and any `NULL` slots carry
/// deterministic zero bytes/empty slices regardless of upstream allocator scratch memory
/// (e.g. DuckDB 2.0 uninitialized flat-vector bytes at masked-out `NULL` positions).
fn canonicalize_tile_column(col: &Arc<dyn Array>) -> Arc<dyn Array> {
    let len = col.len();
    if len == 0 {
        return new_empty_array(col.data_type());
    }

    let null_count = col.null_count();
    if null_count == 0
        && col.nulls().is_none()
        && col.offset() == 0
        && !matches!(
            col.data_type(),
            DataType::Boolean
                | DataType::Utf8
                | DataType::LargeUtf8
                | DataType::Binary
                | DataType::LargeBinary
        )
    {
        return col.clone();
    }

    let data = col.to_data();
    if null_count == 0 {
        let mut mutable = MutableArrayData::new(vec![&data], false, len);
        mutable.extend(0, 0, len);
        return make_array(mutable.freeze());
    }

    let mut mutable = MutableArrayData::new(vec![&data], true, len);
    let mut idx = 0;
    while idx < len {
        if col.is_valid(idx) {
            let start = idx;
            idx += 1;
            while idx < len && col.is_valid(idx) {
                idx += 1;
            }
            mutable.extend(0, start, idx);
        } else {
            let start = idx;
            idx += 1;
            while idx < len && col.is_null(idx) {
                idx += 1;
            }
            mutable.extend_nulls(idx - start);
        }
    }
    make_array(mutable.freeze())
}

/// `(tile id, rows, compressed bytes)`
type PackedTile = (u64, u32, Vec<u8>);

/// Serializes one tile to a schema-stripped, Zstd-compressed Arrow IPC batch. The Zstd frame ends
/// with a checksum of the content, so readers notice a damaged tile.
fn compress_tile(
    schema: &Arc<Schema>,
    batch: RecordBatch,
    tid: u64,
    max_rows: u32,
) -> Result<PackedTile> {
    compress_piece(schema, batch, None, tid, max_rows)
}

/// The same for one piece of a v0.2 tile, whose columns may be packed first.
fn compress_piece(
    schema: &Arc<Schema>,
    batch: RecordBatch,
    packing: Option<packing::Packing>,
    tid: u64,
    max_rows: u32,
) -> Result<PackedTile> {
    let columns = batch.columns().iter().map(canonicalize_tile_column);
    let columns = match packing {
        None => columns.collect(),
        Some(how) => columns.map(|c| packing::pack(&c, how)).collect::<Result<_>>()?,
    };
    let batch = RecordBatch::try_new(schema.clone(), columns)?;

    let rows = u32::try_from(batch.num_rows())
        .map_err(|_| anyhow::anyhow!("Tile {} row count overflows u32", tid))?;
    if rows == 0 {
        anyhow::bail!("Refusing to write empty tile {}", tid);
    }
    if rows > max_rows {
        anyhow::bail!(
            "Tile {} has {} rows, exceeding declared max_tile_rows ({})",
            tid,
            rows,
            max_rows
        );
    }

    let mut sink = Vec::new();
    let mut writer =
        StreamWriter::try_new_with_options(&mut sink, schema, IpcWriteOptions::default())?;
    let schema_size = writer.get_ref().len();
    writer.write(&batch)?;
    writer.finish()?;
    if sink.get(schema_size..schema_size + 4) != Some(&[0xFF; 4][..]) {
        anyhow::bail!("Unexpected Arrow IPC layout on tile {}", tid);
    }

    let mut zstd = zstd::bulk::Compressor::new(3)?;
    zstd.include_checksum(true)?;
    let compressed = zstd
        .compress(&sink[schema_size..])
        .map_err(|e| anyhow::anyhow!("Zstd compression failed: {}", e))?;
    if compressed.len() > MAX_COMPRESSED_TILE_BYTES {
        anyhow::bail!(
            "Compressed tile {} ({} bytes) exceeds 64 MiB ArrowTiles v0.1 limit",
            tid,
            compressed.len()
        );
    }
    Ok((tid, rows, compressed))
}

/// The Arrow IPC schema message that readers put in front of a tile
fn schema_message(schema: &Schema) -> Result<Vec<u8>> {
    let mut out = Vec::new();
    StreamWriter::try_new_with_options(&mut out, schema, IpcWriteOptions::default())?;
    if out.is_empty() || out.len() % 8 != 0 {
        anyhow::bail!(
            "Serialized Arrow IPC Schema length ({}) is not 8-byte aligned",
            out.len()
        );
    }
    Ok(out)
}

/// The columns stored in tiles for a given input: internal columns removed, types settled.
fn export_schema_for(input: &Schema) -> Result<Arc<Schema>> {
    let mut out_fields = Vec::new();
    for f in input.fields() {
        let name = f.name().as_str();
        if name == "final_tile_id" || name.starts_with("__at_") {
            continue;
        }
        if matches!(f.data_type(), DataType::Dictionary(_, _)) {
            anyhow::bail!(
                "Column '{}' uses Arrow DictionaryType, which is forbidden in ArrowTiles v0.1 (use UInt8/UInt16 category codes)",
                name
            );
        }
        let target_dt = match f.data_type() {
            DataType::Utf8View => DataType::Utf8,
            DataType::BinaryView => DataType::Binary,
            DataType::Decimal128(_, scale) | DataType::Decimal256(_, scale) if *scale < 0 => {
                DataType::Float64
            }
            other => other.clone(),
        };
        if matches!(name, "row_id" | "x_u16" | "y_u16" | "z") {
            out_fields.push(Arc::new(Field::new(name, target_dt, false)));
        } else {
            out_fields.push(Arc::new(f.as_ref().clone().with_data_type(target_dt)));
        }
    }
    Ok(Arc::new(Schema::new(out_fields)))
}

#[allow(clippy::too_many_arguments)]
fn flush_chunk_buffer(
    py: Python,
    pool: &rayon::ThreadPool,
    buffer: &mut Vec<(u64, Vec<RecordBatch>)>,
    rows: &mut usize,
    writer: &mut pmtiles::PmTilesStreamWriter<BufWriter<File>>,
    export_schema: &Arc<Schema>,
    declared_max_tile_rows: u32,
    observed_max_tile_rows: &mut u32,
    max_compressed_tile_bytes: &mut usize,
    overview_compressed_bytes: &mut u64,
) -> Result<()> {
    if buffer.is_empty() {
        return Ok(());
    }

    let to_process = std::mem::take(buffer);
    *rows = 0;
    let schema = export_schema.clone();

    let processed_tiles = py.allow_threads(|| -> Result<Vec<PackedTile>> {
        pool.install(|| {
            to_process
                .into_par_iter()
                .map(|(tid, batches)| -> Result<PackedTile> {
                    let mut export_batches = Vec::with_capacity(batches.len());
                    for b in &batches {
                        let mut cols = Vec::with_capacity(schema.fields().len());
                        for f in schema.fields() {
                            let raw_col = b
                                .column_by_name(f.name())
                                .ok_or_else(|| anyhow::anyhow!("Missing column '{}'", f.name()))?;
                            if !f.is_nullable() && raw_col.null_count() > 0 {
                                anyhow::bail!(
                                    "Non-nullable column '{}' contains {} NULL value(s)",
                                    f.name(),
                                    raw_col.null_count()
                                );
                            }
                            let col = if raw_col.data_type() != f.data_type() {
                                cast(raw_col.as_ref(), f.data_type())?
                            } else {
                                raw_col.clone()
                            };
                            cols.push(col);
                        }
                        export_batches.push(RecordBatch::try_new(schema.clone(), cols)?);
                    }

                    let raw_single_batch = if export_batches.len() == 1 {
                        export_batches
                            .into_iter()
                            .next()
                            .ok_or_else(|| anyhow::anyhow!("Empty export_batches"))?
                    } else {
                        arrow::compute::concat_batches(&schema, &export_batches)?
                    };

                    compress_tile(&schema, raw_single_batch, tid, declared_max_tile_rows)
                })
                .collect()
        })
    })?;

    for (tid, tile_rows, compressed_bytes) in processed_tiles {
        if tile_rows > *observed_max_tile_rows {
            *observed_max_tile_rows = tile_rows;
        }
        if compressed_bytes.len() > *max_compressed_tile_bytes {
            *max_compressed_tile_bytes = compressed_bytes.len();
        }
        let tile_id = pmtiles::TileId::new(tid)?;
        let coord: pmtiles::TileCoord = tile_id.into();
        if coord.z() <= 2 {
            *overview_compressed_bytes += compressed_bytes.len() as u64;
        }
        writer.add_tile(coord, &compressed_bytes)?;
    }

    Ok(())
}

#[pyclass(unsendable)]
struct ArrowTilesPacker {
    writer: Option<pmtiles::PmTilesStreamWriter<BufWriter<File>>>,
    pool: rayon::ThreadPool,
    output_path: String,
    tmp_path: String,
    export_schema: Arc<Schema>,
    declared_max_tile_rows: u32,
    observed_max_tile_rows: u32,
    max_compressed_tile_bytes: usize,
    overview_compressed_bytes: u64,
    last_pushed_tid: Option<u64>,
    current_tile_id: Option<u64>,
    current_batches: Vec<RecordBatch>,
    chunk_buffer: Vec<(u64, Vec<RecordBatch>)>,
    chunk_buffer_rows: usize,
    row_count: u64,
    chunk_buffer_limit: usize,
}

impl ArrowTilesPacker {
    fn push_completed_tile(&mut self, tid: u64, batches: Vec<RecordBatch>) -> PyResult<usize> {
        if let Some(prev) = self.last_pushed_tid {
            if tid <= prev {
                return Err(PyValueError::new_err(format!(
                    "Tile IDs must strictly increase in Pass 2: got {} after {}",
                    tid, prev
                )));
            }
        }
        self.last_pushed_tid = Some(tid);
        let rows: usize = batches.iter().map(|b| b.num_rows()).sum();
        self.chunk_buffer.push((tid, batches));
        self.chunk_buffer_rows += rows;
        Ok(rows)
    }
}

impl Drop for ArrowTilesPacker {
    fn drop(&mut self) {
        // If aborted before finalize(), drop the open file handle first, then remove the .tmp file
        if self.writer.take().is_some() {
            let _ = std::fs::remove_file(&self.tmp_path);
        }
    }
}

#[pymethods]
impl ArrowTilesPacker {
    #[new]
    #[pyo3(signature = (
        output_path,
        schema_stream_ptr,
        chunk_buffer_limit,
        actual_max_zoom,
        declared_max_tile_rows,
        spec_metadata_json,
        custom_metadata=None,
        rayon_threads=None
    ))]
    #[allow(clippy::too_many_arguments)]
    fn new(
        output_path: String,
        schema_stream_ptr: usize,
        chunk_buffer_limit: usize,
        actual_max_zoom: u8,
        declared_max_tile_rows: u32,
        spec_metadata_json: String,
        custom_metadata: Option<String>,
        rayon_threads: Option<usize>,
    ) -> PyResult<Self> {
        let reader = take_ffi_stream(schema_stream_ptr)
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
        let pool = build_rayon_pool(rayon_threads)
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;

        let input_schema = reader.schema().clone();

        let export_schema = export_schema_for(&input_schema)
            .map_err(|e| PyValueError::new_err(e.to_string()))?;

        let schema = schema_message(&export_schema)
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
        let b64_schema = BASE64_STANDARD.encode(schema);

        let spec_val: serde_json::Value = serde_json::from_str(&spec_metadata_json)
            .map_err(|e| PyValueError::new_err(format!("Invalid spec_metadata_json: {}", e)))?;
        let mut metadata_obj = spec_val
            .as_object()
            .ok_or_else(|| PyValueError::new_err("spec_metadata_json must be a JSON object"))?
            .clone();
        let has_lanes = metadata_obj.contains_key("lanes");

        if let Some(meta_str) = custom_metadata {
            if !meta_str.trim().is_empty() {
                let custom_val: serde_json::Value = serde_json::from_str(&meta_str)
                    .map_err(|e| PyValueError::new_err(format!("Invalid custom_metadata JSON: {}", e)))?;
                let custom_obj = custom_val.as_object().ok_or_else(|| {
                    PyValueError::new_err("custom_metadata must be a JSON object")
                })?;
                for (k, v) in custom_obj {
                    if RESERVED_METADATA_KEYS.contains(&k.as_str())
                        || (has_lanes && V02_METADATA_KEYS.contains(&k.as_str()))
                    {
                        return Err(PyValueError::new_err(format!(
                            "Custom metadata key '{}' is reserved by the ArrowTiles specification",
                            k
                        )));
                    }
                    metadata_obj.insert(k.clone(), v.clone());
                }
            }
        }

        // Each lane has its own schema
        if !has_lanes {
            metadata_obj.insert("arrow_schema".to_string(), json!(b64_schema));
        }
        let metadata_json = serde_json::Value::Object(metadata_obj).to_string();

        let tmp_path = format!("{}.tmp", output_path);
        let out_file = File::create(&tmp_path)
            .map_err(|e| PyIOError::new_err(format!("Failed to create '{}': {}", tmp_path, e)))?;
        let buf_writer = BufWriter::new(out_file);
        let writer = PmTilesWriter::new(TileType::Unknown)
            .tile_codec(PrecompressedZstd)
            .min_zoom(0)
            .max_zoom(actual_max_zoom.min(MAX_SPILL_ZOOM))
            .metadata(&metadata_json)
            .create(buf_writer)
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;

        Ok(ArrowTilesPacker {
            writer: Some(writer),
            pool,
            output_path,
            tmp_path,
            export_schema,
            declared_max_tile_rows: declared_max_tile_rows.max(1),
            observed_max_tile_rows: 0,
            max_compressed_tile_bytes: 0,
            overview_compressed_bytes: 0,
            last_pushed_tid: None,
            current_tile_id: None,
            current_batches: Vec::new(),
            chunk_buffer: Vec::with_capacity(1000),
            chunk_buffer_rows: 0,
            row_count: 0,
            chunk_buffer_limit,
        })
    }

    #[getter]
    fn rayon_threads(&self) -> usize {
        self.pool.current_num_threads()
    }

    /// Copies tiles made by `pack_regions` into the archive, in order of their id. In v0.2 the id
    /// also says which lane a piece belongs to, and only the column lanes hold rows of the table.
    fn append_tiles(&mut self, py: Python, tiles: PyRef<'_, regions::PackedTiles>) -> PyResult<()> {
        let tiles = &*tiles;
        let writer = self
            .writer
            .as_mut()
            .ok_or_else(|| PyRuntimeError::new_err("writer already finalized"))?;
        let mut last = self.last_pushed_tid;
        let (limit, mut most, mut largest) = (
            self.declared_max_tile_rows,
            self.observed_max_tile_rows,
            self.max_compressed_tile_bytes,
        );
        let (mut overview, mut total) = (0_u64, 0_u64);
        tiles
            .for_each(|id, rows, bytes| {
                py.check_signals()?;
                let (lane, tid) = (id / summaries::LANE_STEP, id % summaries::LANE_STEP);
                let holds_rows = lane < tiles.column_lanes;
                if last.is_some_and(|prev| id <= prev) || (holds_rows && rows > limit) {
                    anyhow::bail!("Tile {} is out of order or holds too many rows ({})", id, rows);
                }
                last = Some(id);
                largest = largest.max(bytes.len());
                if holds_rows {
                    most = most.max(rows);
                    total += if lane == 0 { rows as u64 } else { 0 };
                    if tid < PYRAMID_SIZE_BY_ZOOM[3] {
                        overview += bytes.len() as u64;
                    }
                }
                Ok(writer.add_tile(pmtiles::TileId::new(id)?.into(), bytes)?)
            })
            .map_err(regions::to_py_err)?;
        self.last_pushed_tid = last;
        self.observed_max_tile_rows = most;
        self.max_compressed_tile_bytes = largest;
        self.overview_compressed_bytes += overview;
        self.row_count += total;
        Ok(())
    }

    fn process_batch(&mut self, py: Python, stream_ptr: usize) -> PyResult<()> {
        let mut reader = take_ffi_stream(stream_ptr)
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;

        if self.writer.is_none() {
            return Err(PyRuntimeError::new_err("writer already finalized"));
        }

        loop {
            py.check_signals()?;
            let batch_res = py.allow_threads(|| reader.next());
            let batch = match batch_res {
                Some(Ok(b)) => b,
                Some(Err(e)) => return Err(PyRuntimeError::new_err(e.to_string())),
                None => break,
            };

            if batch.num_rows() == 0 {
                continue;
            }

            self.row_count += batch.num_rows() as u64;

            let tile_ids_col = batch
                .column_by_name("final_tile_id")
                .ok_or_else(|| PyValueError::new_err("final_tile_id missing"))?;
            if tile_ids_col.null_count() > 0 {
                return Err(PyValueError::new_err("final_tile_id contains NULL values"));
            }
            let tile_ids = tile_ids_col
                .as_any()
                .downcast_ref::<UInt64Array>()
                .ok_or_else(|| PyValueError::new_err("final_tile_id must be UInt64"))?;

            let mut start_idx = 0;
            let mut last_tid = tile_ids.value(0);

            if let Some(ctid) = self.current_tile_id {
                if ctid != last_tid {
                    let batches = std::mem::take(&mut self.current_batches);
                    self.push_completed_tile(ctid, batches)?;

                    if self.chunk_buffer_rows >= self.chunk_buffer_limit
                        || self.chunk_buffer.len() >= 5000
                    {
                        let writer_ref = self
                            .writer
                            .as_mut()
                            .ok_or_else(|| PyRuntimeError::new_err("writer already finalized"))?;
                        flush_chunk_buffer(
                            py,
                            &self.pool,
                            &mut self.chunk_buffer,
                            &mut self.chunk_buffer_rows,
                            writer_ref,
                            &self.export_schema,
                            self.declared_max_tile_rows,
                            &mut self.observed_max_tile_rows,
                            &mut self.max_compressed_tile_bytes,
                            &mut self.overview_compressed_bytes,
                        )
                        .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
                    }
                    self.current_tile_id = Some(last_tid);
                }
            } else {
                self.current_tile_id = Some(last_tid);
            }

            for i in 1..batch.num_rows() {
                let tid = tile_ids.value(i);
                if tid != last_tid {
                    self.current_batches
                        .push(batch.slice(start_idx, i - start_idx));

                    let completed_tid = self
                        .current_tile_id
                        .ok_or_else(|| PyRuntimeError::new_err("missing current_tile_id"))?;
                    let batches = std::mem::take(&mut self.current_batches);
                    self.push_completed_tile(completed_tid, batches)?;

                    if self.chunk_buffer_rows >= self.chunk_buffer_limit
                        || self.chunk_buffer.len() >= 5000
                    {
                        let writer_ref = self
                            .writer
                            .as_mut()
                            .ok_or_else(|| PyRuntimeError::new_err("writer already finalized"))?;
                        flush_chunk_buffer(
                            py,
                            &self.pool,
                            &mut self.chunk_buffer,
                            &mut self.chunk_buffer_rows,
                            writer_ref,
                            &self.export_schema,
                            self.declared_max_tile_rows,
                            &mut self.observed_max_tile_rows,
                            &mut self.max_compressed_tile_bytes,
                            &mut self.overview_compressed_bytes,
                        )
                        .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
                    }

                    self.current_tile_id = Some(tid);
                    start_idx = i;
                    last_tid = tid;
                }
            }

            if start_idx < batch.num_rows() {
                self.current_batches
                    .push(batch.slice(start_idx, batch.num_rows() - start_idx));
            }
        }
        Ok(())
    }

    fn finalize(&mut self, py: Python) -> PyResult<(u64, u32, usize, u64)> {
        let mut writer = self
            .writer
            .take()
            .ok_or_else(|| PyRuntimeError::new_err("writer already finalized"))?;

        if let Some(tid) = self.current_tile_id.take() {
            let batches = std::mem::take(&mut self.current_batches);
            if !batches.is_empty() {
                self.push_completed_tile(tid, batches)?;
            }
        }

        if let Err(e) = flush_chunk_buffer(
            py,
            &self.pool,
            &mut self.chunk_buffer,
            &mut self.chunk_buffer_rows,
            &mut writer,
            &self.export_schema,
            self.declared_max_tile_rows,
            &mut self.observed_max_tile_rows,
            &mut self.max_compressed_tile_bytes,
            &mut self.overview_compressed_bytes,
        ) {
            drop(writer);
            let _ = std::fs::remove_file(&self.tmp_path);
            return Err(PyRuntimeError::new_err(e.to_string()));
        }

        if let Err(e) = writer.finalize() {
            let _ = std::fs::remove_file(&self.tmp_path);
            return Err(PyRuntimeError::new_err(e.to_string()));
        }

        std::fs::rename(&self.tmp_path, &self.output_path).map_err(|e| {
            PyIOError::new_err(format!(
                "Failed to rename '{}' -> '{}': {}",
                self.tmp_path, self.output_path, e
            ))
        })?;

        log::info!(
            "Packed {} rows (max_tile_rows={}, max_compressed_tile_bytes={})",
            self.row_count,
            self.observed_max_tile_rows,
            self.max_compressed_tile_bytes
        );

        Ok((
            self.row_count,
            self.observed_max_tile_rows,
            self.max_compressed_tile_bytes,
            self.overview_compressed_bytes,
        ))
    }
}

#[pyfunction]
fn verify_hilbert_shift_invariants() -> PyResult<()> {
    // 1. Exhaustive verification for z = 1..=5 embedded at z = 20
    for z in 1_u8..=5_u8 {
        let shift = MAX_SPILL_ZOOM - z;
        let dim = 1_u32 << z;
        for ix in 0..dim {
            for iy in 0..dim {
                for (sub_x, sub_y) in [(0_u32, 0_u32), ((1_u32 << shift) - 1, (1_u32 << shift) - 1)] {
                    let ix_20 = (ix << shift) | sub_x;
                    let iy_20 = (iy << shift) | sub_y;
                    let h_20 = fast_hilbert::xy2h(ix_20, iy_20, MAX_SPILL_ZOOM);
                    let derived_tid = PYRAMID_SIZE_BY_ZOOM[z as usize] + (h_20 >> (2 * shift));
                    let coord = pmtiles::TileCoord::new(z, ix, iy)
                        .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
                    let expected_tid: u64 = pmtiles::TileId::from(coord).into();
                    if derived_tid != expected_tid {
                        return Err(PyRuntimeError::new_err(format!(
                            "Hilbert shift mismatch at z={}, ix={}, iy={}: derived {} != expected {}",
                            z, ix, iy, derived_tid, expected_tid
                        )));
                    }
                    let parent_tid = (derived_tid - 1) >> 2;
                    let parent_coord = pmtiles::TileCoord::new(z - 1, ix >> 1, iy >> 1)
                        .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
                    let expected_parent_tid: u64 = pmtiles::TileId::from(parent_coord).into();
                    if parent_tid != expected_parent_tid {
                        return Err(PyRuntimeError::new_err(format!(
                            "Parent TileId recurrence mismatch at z={}: (tid-1)>>2 = {} != {}",
                            z, parent_tid, expected_parent_tid
                        )));
                    }
                }
            }
        }
    }

    // 2. 20,000 deterministic SplitMix64 samples across all z = 0..=20
    let mask_20 = (1_u64 << MAX_SPILL_ZOOM) - 1;
    let mut state = 0x9E37_79B9_7F4A_7C15_u64;
    for sample_idx in 0..20_000_usize {
        state = state.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z1 = (state ^ (state >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z1 = (z1 ^ (z1 >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        let r = z1 ^ (z1 >> 31);

        let ix_20 = (r & mask_20) as u32;
        let iy_20 = ((r >> 20) & mask_20) as u32;
        let h_20 = fast_hilbert::xy2h(ix_20, iy_20, MAX_SPILL_ZOOM);

        for z in 0..=MAX_SPILL_ZOOM {
            let shift = MAX_SPILL_ZOOM - z;
            let ix = ix_20 >> shift;
            let iy = iy_20 >> shift;
            let h_z = if z == 0 { 0 } else { h_20 >> (2 * shift) };
            let derived_tid = PYRAMID_SIZE_BY_ZOOM[z as usize] + h_z;
            let coord = pmtiles::TileCoord::new(z, ix, iy)
                .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
            let expected_tid: u64 = pmtiles::TileId::from(coord).into();
            if derived_tid != expected_tid {
                return Err(PyRuntimeError::new_err(format!(
                    "Hilbert shift mismatch at sample {}, z={}, ix={}, iy={}: derived {} != expected {}",
                    sample_idx, z, ix, iy, derived_tid, expected_tid
                )));
            }
        }
    }
    Ok(())
}

#[inline]
pub fn splitmix64_mix(row_id: u64, seed_u64: u64) -> u64 {
    let z0 = row_id
        .wrapping_add(seed_u64)
        .wrapping_add(0x9E37_79B9_7F4A_7C15_u64);
    let z1 = (z0 ^ (z0 >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9_u64);
    let z2 = (z1 ^ (z1 >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB_u64);
    z2 ^ (z2 >> 31)
}

#[pyfunction]
fn splitmix64_hash(row_id: u64, seed: i128) -> u64 {
    splitmix64_mix(row_id, seed as u64)
}

#[pymodule]
#[pyo3(name = "_core")]
fn arrowtiles_core(_py: Python, m: &Bound<'_, PyModule>) -> PyResult<()> {
    let _ = pyo3_log::try_init();
    m.add_function(wrap_pyfunction!(init_threadpool, m)?)?;
    m.add_function(wrap_pyfunction!(regions::scatter_regions, m)?)?;
    m.add_function(wrap_pyfunction!(regions::pack_regions, m)?)?;
    m.add_class::<regions::PackedTiles>()?;
    m.add_function(wrap_pyfunction!(verify_hilbert_shift_invariants, m)?)?;
    m.add_function(wrap_pyfunction!(splitmix64_hash, m)?)?;
    m.add_class::<ArrowTilesPacker>()?;
    Ok(())
}
