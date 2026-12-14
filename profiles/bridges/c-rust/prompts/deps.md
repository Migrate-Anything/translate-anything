- C libraries: check for a maintained `-sys`-free Rust crate first (`swap`); for libraries with existing
  safe bindings use them (`binding`); `unsafe` is forbidden, so raw FFI is not an option.
- Probes are small C programs: `#include` the library, call it with realistic inputs, `printf` results.
  Put link flags (e.g. `-lz`) in the decision's `probe_flags`.
- System headers that are part of libc/POSIX are not dependencies; the scanner already skips them.
