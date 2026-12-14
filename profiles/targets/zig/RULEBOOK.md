# Zig target rulebook

The kit's notes on writing Zig code, the same for every source language and every release from 0.14: a hint for every agent. The bridge
notes (composed in the run from the two languages' cards, or `profiles/bridges/<lang>-zig/RULES.md`) add how the
source language maps to Zig. Follow them where they fit the code; where the code in front of you needs something
else, do what the code needs and list the note in `hints_ignored` of your result, with why. A public signature, a set
of public names or a ban the run's spec pins wins over every note here and in the bridge notes. Where two agents
could reasonably translate a construct differently, the planners' ROOT.md › Conventions says which way; every unit
follows it.

## Safety & style
- Zig's standard library only, unless `.tak/deps/DEPS.md` or the ROOT sidecar's `extra_packages` name a package; a
  std_only run has none and links no C library (no `@cImport`). No `@ptrCast`/`@ptrFromInt` tricks, no `undefined`
  read before it is written, no `unreachable` where the source can get there, unless the spec asks for it or in the
  boundary layer's files.
- Zig's standard library changes between releases (0.x), and the code is built by the `zig` of the run: write for
  that one. `zig version` says which; the repo's build.zig.zon may pin it (`minimum_zig_version`), and the spec may
  name one. The library's source comes with the compiler (`zig env`: `lib_dir`, then `std/`): read a function's
  signature there before you call it, not from memory of another release. The big changes:
  - 0.15: new readers and writers, `std.Io.Reader` and `std.Io.Writer`, over a buffer you give and must flush
    (`std.fs.File.stdout().writer(&buf)`, then `.interface`); `std.io.getStdOut()` is gone. `std.ArrayList` no longer
    holds its allocator: `.empty`, and the allocator passed to each call that allocates (`list.append(gpa, x)`).
  - 0.16: `std.Io`, an `io` passed to everything that does I/O (`std.Io.File`, `std.Io.Dir.cwd()`; `std.fs.cwd()`
    and `std.posix.write` are gone); `pub fn main(init: std.process.Init) !void` gets `init.io`, `init.gpa` and the
    arguments; `std.heap.GeneralPurposeAllocator` is gone (`std.heap.DebugAllocator`).
  - 0.17: `std.testing.allocator` is a `std.heap.SafeAllocator`.
  `zig fmt` formats the code.
- Every function that allocates takes an `std.mem.Allocator`; memory is freed with `defer`/`errdefer`; a returned
  slice's owner is said in a doc comment. std.testing.allocator finds leaks in the tests.

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr bytes, exit codes (main's return value or
  `std.process.exit`), error messages, files written, numeric results.
- Integers: write the width the source has (`u32`, `i64`); overflow panics in safe builds: where the source's
  arithmetic wraps, use the wrapping operators (`+%`, `*%`) and `@truncate`; signed division says how
  (`@divTrunc` for C's and Java's, `@divFloor` for Python's). Floats print with `{d}`; match the source's format.
- Errors: an error set per API (`error{BadNumber}`), returned with `try`; a program prints the source's message and
  exits with its status. An error carries no message: keep the detail in a diagnostics struct when callers need it.

## Data
- Slices and structs; `std.ArrayList`, `std.StringHashMap`, `std.AutoHashMap` (no iteration order: an
  `ArrayHashMap` keeps insertion order where it reaches output); optionals `?T` for absence; tagged unions for a kind
  with data.

## Structure
- One library module: `src/root.zig` (its public API; other files are imported from it), named by build.zig.zon's
  `.name`; programs `src/<name>.zig` with `pub fn main`. build.zig (the delivery's) builds the library, the programs
  and the `test` step. Names keep the source's (the plan's `api` table) in Zig's case: functions `camelCase`, types
  `UpperCamel`, constants and variables `snake_case`.

## Tests
- Test translation writes `tests/<name>_test.zig` files that `@import` the library by its module name and hold `test
  "<source case name>" { ... }` blocks with `std.testing.expect*`, using `std.testing.allocator` for anything allocated.
  The kit's runner runs each test alone. Keep every assertion and expected value. Data files are read by a path from the
  target root.
