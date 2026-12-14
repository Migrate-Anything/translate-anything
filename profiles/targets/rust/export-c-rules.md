# Boundary rules: c-abi, Rust target

A module whose callers are still in C (or another language with a C FFI) is called through C symbols. Its Rust
crate keeps a safe core and adds a thin export layer, so the old build links the crate in place of the old code.
These rules add to the target rulebook; they replace only its `unsafe` rule, and only inside the export layer.

## The export layer
- The crate builds as `rlib` (Rust callers, later) and `staticlib` (the C callers now): `crate-type = ["rlib",
  "staticlib"]` in its manifest.
- Every name in the edge's surface is exported with the same C name and signature: `#[no_mangle] pub unsafe extern
  "C" fn` for functions, `#[repr(C)]` for types and structs the callers see, the same values for constants and
  enums. The header the callers include stays as it is: the layer must match it exactly (sizes, field order,
  calling convention).
- The layer lives in `src/ffi/` of the module's crate. `unsafe` is allowed there and nowhere else; every `unsafe`
  block has a `// SAFETY:` comment. The layer turns raw pointers into safe core types at the edge, calls the core,
  and turns results back (except the struct types below, which C reads in place). A panic must never cross the C
  boundary (catch it and return the C error value).
- Memory the C side frees with the module's own free functions is allocated by the layer with a matching
  allocator; memory the C side frees with `free()` must come from `libc::malloc`.
- `libc` is allowed for the layer; nothing else beyond the crate's other rules. (A run that allows no crate at all
  says so in your brief, with what to use instead.)
- Settings the C code chose when it was built (`-D` macros the tests vary; the plan makes them runtime options):
  one way: the layer also exports a form of each entry point that takes a `#[repr(C)]` options struct that the
  kept header declares. The header fills it from the macros (each `#ifndef X` / `#define X <default>` as the old
  header had), so a C program built with `-DX=...` still gets its value.
- C code also reads some structs straight from memory (`item->valuedouble`, a header's macros and inline
  functions), at byte offsets its header fixed. The plan lists these types (the layout table, from the old build's
  debug info): each is a `#[repr(C)]` struct or `#[repr(C)] union` in `src/ffi/`, with the SAME type name and the
  SAME field names as in C (a Rust keyword as a raw identifier: `r#type`; a typedef name may be a `type` alias of
  the tag's struct), its fields `pub`. A C enum is a type alias of its integer type (`pub type Kind = u32;`) with
  each value a `pub const` named as the C enumerator, in the same file (a Rust `enum` would make any other value C
  writes undefined behaviour).
- `src/ffi/layout.rs` (declared by `mod layout;` in `src/ffi/mod.rs`) holds compile-time checks of each type's
  size, alignment, field offsets and enum values. tak drafts it from the old build (the hint `layout.draft`) and the
  scaffolder of the unit that owns it writes it as drafted. When a check fails, the message names the type and
  field: fix the struct, not the number.
- The core works on these structs themselves, not on copies made at each call: C reads the memory Rust writes
  (and writes memory Rust reads). `bindgen` may generate them from the kept header (allowed, not required); what it
  generates still has to pass `layout.rs`.
- Only the types of the layout table keep C's names and layout, and only for what C reads. The code that works on
  them is still Rust: methods on the struct or a safe handle over it, a `match` on the kind, iterators instead of
  pointer walks, and it lives in the core, not in the export layer (the layer only converts at the edge). A type C
  does not read (not in the table: a parser's state, an iterator, a buffer) is designed the Rust way, whatever the
  C struct looked like.

## Threads and memory
Output that matches on one thread is not enough: C programs keep objects for a long time and pass them between
threads, and the layer is where that breaks.
- A pointer the layer hands to C (a handle to an object, a string, a buffer) works in every thread, exactly as the
  old library's did: C turns it back into the object from the pointer alone, never through state kept per thread.
  Only when the old API's docs bind an object to the thread that made it may the layer do the same.
- Memory the layer hands to C lives as long as the old API's docs say (most often until C frees the object that
  owns it, or until the next call on that object), and no longer: the layer frees it then. Never leak memory to
  make a lifetime easy; a C program that runs for days would grow without end.
- tak checks both, against the old library: each API case (the same C program on the old library and on the
  target) runs once more under a memory checker (a leak or a bad free the old library does not have fails it), and
  one case of each API unit makes an object in one thread and uses and frees it in another.

## Runtime libraries
A shared library that replaces the old one is loaded by programs built for the old one: by the dynamic linker at
start, and by `dlopen` later (Python's ctypes, Ruby's FFI, a plugin host).
- It needs no library at run time that the old one did not (`readelf -d`, `NEEDED`), except the loader
  (`ld-linux*`): Rust's std needs it for thread-local variables, and every process that loads a library has it.
- Every name it uses resolves from the libraries it says it needs. A C program linked to it by `cc` can hide a
  missing one (the compiler adds libgcc_s to the program), so link tests pass while every `dlopen` fails.
- Build it from the crate's staticlib with the C compiler, not with `ld` alone: `cc -shared -o <lib>
  -Wl,--whole-archive lib<crate>.a -Wl,--no-whole-archive -Wl,--gc-sections -static-libgcc`, plus
  `-Wl,-soname,<soname>` and the version script that exports only the public names. The unwinder then sits inside,
  so the library needs only the C library and the loader. `ld -shared ... -lc` leaves the unwinder's names
  (`_Unwind_*`) undefined; a `cdylib` always needs libgcc_s.
- It takes from the C library only what the old one takes, plus what Rust's runtime needs (the allocator, threads,
  the unwinder, a panic's message). `--whole-archive` alone pulls in all of std: the library then takes `execvp`,
  `fork`, `posix_spawn*` and `dlsym` though no exported function reaches them, and names an older C library lacks
  (`pidfd_spawnp`), so it looks like it runs other programs and fails to load elsewhere. `--gc-sections` drops them.
- tak checks all three at delivery, against the old library: the libraries each delivered one needs, the names it
  takes from them (`nm -D --undefined-only`), and that a C program with only the C library loads it (`dlopen`,
  every name resolved now).

## When the callers move to Rust
The final wire step drops the export layer when nothing outside the migrated code needs it any more (no kept
suite, spec or native group calls it); Rust callers then use the core API directly.

## Code that stays in C for good (native groups)
Some code never moves (role `boundary`: hand-written asm, a copied C library that must stay native). It is built as
it is by a crate of its own, `native/<group>` (tak/boundary/native.py).
- When this module's code calls it, declare each function `extern "C"` in `src/ffi/` (bindgen may generate them from
  its header), call it only from there, and make the crate depend on `native-<group>`.
- When it calls this module, the export layer serves it like any other C caller, and it is never dropped: those
  callers stay in C, so the final wire keeps the layer.
