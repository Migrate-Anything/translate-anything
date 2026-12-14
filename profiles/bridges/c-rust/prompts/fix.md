- Compare what the C code does with what the Rust code does on the failing input (the values, the branches taken,
  what it prints), at the place they part; the Rust code need not follow the C's statements. Mismatches are usually in
  integer types/overflow, formatting of floats, string termination/lengths, off-by-one loops, or error paths.
