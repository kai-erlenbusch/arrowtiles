//! Rearranges the bytes of number columns so that Zstd finds more that repeats (docs/SPEC.md §7.2).
//! Nothing is rounded: every bit comes back.

use anyhow::Result;
use arrow::array::{make_array, ArrayData, ArrayRef};
use arrow::buffer::MutableBuffer;
use arrow::datatypes::DataType;

#[derive(Clone, Copy, PartialEq)]
pub enum Packing {
    /// All first bytes, then all second bytes, and so on
    Shuffle,
    /// The same, on the difference to the row before. For sorted columns.
    DeltaShuffle,
}

impl Packing {
    pub fn name(self) -> &'static str {
        match self {
            Packing::Shuffle => "shuffle",
            Packing::DeltaShuffle => "delta-shuffle",
        }
    }
}

/// Bytes per value, for the types that are packed
pub fn width(t: &DataType) -> Option<usize> {
    use DataType::*;
    match t {
        Int16 | UInt16 | Float16 => Some(2),
        Int32 | UInt32 | Float32 | Date32 | Time32(_) => Some(4),
        Int64 | UInt64 | Float64 | Date64 | Time64(_) | Timestamp(_, _) | Duration(_) => Some(8),
        _ => None,
    }
}

macro_rules! rearrange {
    ($t:ty, $src:expr, $out:expr, $delta:expr, $undo:expr) => {{
        const W: usize = size_of::<$t>();
        let n = $src.len() / W;
        let mut last: $t = 0;
        if $undo {
            for (i, to) in $out.chunks_exact_mut(W).enumerate() {
                let mut v = <$t>::from_le_bytes(std::array::from_fn(|b| $src[b * n + i]));
                if $delta {
                    v = last.wrapping_add((v >> 1) ^ (0 as $t).wrapping_sub(v & 1));
                    last = v;
                }
                to.copy_from_slice(&v.to_le_bytes());
            }
        } else {
            for (i, from) in $src.chunks_exact(W).enumerate() {
                let mut v = <$t>::from_le_bytes(std::array::from_fn(|b| from[b]));
                if $delta {
                    let d = v.wrapping_sub(last);
                    last = v;
                    // Small steps down become small numbers too
                    v = (d << 1) ^ (0 as $t).wrapping_sub(d >> (8 * W - 1));
                }
                for (b, byte) in v.to_le_bytes().into_iter().enumerate() {
                    $out[b * n + i] = byte;
                }
            }
        }
    }};
}

fn rearrange(col: &ArrayRef, how: Packing, undo: bool) -> Result<ArrayRef> {
    let Some(w) = width(col.data_type()) else {
        return Ok(col.clone());
    };
    let data = col.to_data();
    let (at, n) = (data.offset(), data.len());
    let src = &data.buffers()[0].as_slice()[at * w..(at + n) * w];
    let mut out = MutableBuffer::from_len_zeroed(n * w);
    let to = out.as_slice_mut();
    let delta = how == Packing::DeltaShuffle;
    match w {
        2 => rearrange!(u16, src, to, delta, undo),
        4 => rearrange!(u32, src, to, delta, undo),
        _ => rearrange!(u64, src, to, delta, undo),
    }
    let packed = ArrayData::builder(col.data_type().clone())
        .len(n)
        .nulls(data.nulls().cloned())
        .add_buffer(out.into());
    Ok(make_array(packed.build()?))
}

/// Missing values must be zeroed before this, not after it.
pub fn pack(col: &ArrayRef, how: Packing) -> Result<ArrayRef> {
    rearrange(col, how, false)
}

pub fn unpack(col: &ArrayRef, how: Packing) -> Result<ArrayRef> {
    rearrange(col, how, true)
}
