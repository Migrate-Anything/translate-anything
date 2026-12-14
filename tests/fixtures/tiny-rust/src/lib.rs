//! Adds the numbers in a comma-separated list.
mod fmt;

use std::num::ParseIntError;

pub use crate::fmt::show;

/// Adds the numbers in list ("1,2,3" -> 6).
pub fn sum(list: &str) -> Result<i64, String> {
    let mut total = 0;
    for item in list.split(',') {
        let v: i64 = item.trim().parse().map_err(|e: ParseIntError| format!("bad number: {item:?} ({e})"))?;
        total += v;
    }
    Ok(total)
}
