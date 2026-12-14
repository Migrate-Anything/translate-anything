- Match C integer semantics deliberately: pick `i32`/`u32`/`usize` per the C type, and use
  `wrapping_*` where C relies on wraparound.
