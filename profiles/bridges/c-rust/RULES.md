# C → Rust bridge rules

How C maps to Rust. They add to the Rust target rulebook.

## Memory & ownership
- `malloc`/`free` pairs → owned values (`Box`, `Vec`); lifetimes follow the C ownership contract documented in the
  source. Borrowed pointer params → `&T` / `&mut T` / slices.
- Pointer + length → slice. Out-parameters → return values (tuples/structs); keep argument order for the remaining
  params.
- A caller's own allocator: when the source lets the caller give allocation functions (a struct of
  `malloc`/`calloc`/`realloc`/`free` pointers, a hook set at start), the target's own heap blocks (the chunks of an
  arena, the buffers it grows, what it hands back) are allocated through them, in a small layer allowed to use
  `unsafe`. Rust's `Vec` cannot take an allocator on stable Rust, so the count of calls may differ from C, but the
  caller's functions are used, and memory they gave is given back to them. ROOT's `alloc` decision says which
  allocations go through it.

## Errors
- A C function returning an error code/NULL + `errno` → `Result<T, ModError>`; keep the numeric codes
  available (`ModError::code()`) when callers or output depend on them.

## Numbers & overflow
- Integer overflow semantics count as behaviour: use `wrapping_*`/`checked_*` to match C where it matters. {ex: wrap-add} {ex: byte-unsigned}

## Strings & bytes
- A `char*` is bytes: C never promises UTF-8. It becomes `&[u8]` / `Vec<u8>`, also in the types between units
  (a renderer writes into a `Vec<u8>`, a node keeps its text as bytes). `&str` / `String` only where the C code
  itself makes the text valid UTF-8 on every path (it checks UTF-8 and rejects or replaces bad input with no option
  to turn the check off, or it builds the text only from fixed strings): a check that runs only behind an option
  or a flag does not count. ROOT's `text` decision says which.
- Never `String::from_utf8_lossy`, `from_utf8(..).unwrap_or(..)` or `str::from_utf8` on input bytes: they replace or
  drop what C prints as it is. Output is written as bytes (`Write::write_all`), not through `String`.
- NUL-terminated `char*` with no length: the bytes up to the first NUL. With a length: the slice, NUL bytes included.

## Collections
- Intrusive linked lists / manual trees → `Vec` + indices or `Option<Box<Node>>`; graphs with
  back-pointers → arena (`Vec<Node>` + `usize` ids). Never `Rc<RefCell<_>>` unless ROOT.md allows it.
- `union` → `enum` with data; tagged unions → `enum`.

## Generics, templates & macros
- `#define` constants → `const`; function-like macros → `#[inline] fn` or `macro_rules!` when generic.
- `#ifdef` feature switches → cargo features only if ROOT.md lists them; otherwise translate the
  default configuration and note the others in the plan.
- Function pointers → `fn` types or `&dyn Fn`/generic `F: Fn`.

## Concurrency
- C objects are plain memory any thread may use; keep that: what C lets a caller use from another thread (an
  object made in one thread, used in another) works the same in Rust. ROOT's `threads` decision says what the
  source allows; never tie an object to the thread that made it (no `thread_local!` lookup tables).

## I/O & output format
- `printf`-family output must match byte-for-byte; `%g`/`%e` need a helper (shared utility module).

## Globals
- `static` and file-level variables follow the target rulebook's rule on global state; ROOT's `globals` decision
  says which stay global (tables filled once → `const`/`static`, settings → a context value).

## Structure
- No `libc` in the translated code (crates). Only the C-ABI export layer may use it (the c-abi out face's `crates`
  in the target's target.toml), and not in a std_only run, where it declares the C functions itself.
- Public C API (functions in public headers) → `pub` items in the crate root re-exports.
- `main` → a `[[bin]]` with the same name as the C binary.

## Tests
- The tests stage translates or keeps the C tests (its brief says how); C test programs that call the public API
  through the export layer stay C when the analysis keeps them.

## Export layer (c-abi): handles and memory given to C
- A handle C holds (`T*`) is `Box::into_raw` of the Rust object (or a pointer into an arena that object owns); the
  layer turns it back with `&*ptr` / `Box::from_raw`. Never a key into a `thread_local!` table: another thread
  would not find the object.
- Data handed to C (a `const char*` it reads, a buffer) is owned by the Rust object it belongs to (a `CString`
  field, kept until the next change or until that object is freed) and dropped with it. Never `Box::leak`,
  `mem::forget` or a `'static` made by leaking.

## Grammar files
A grammar file (`.y` for bison, `.re` or `.l` for re2c) is C code to migrate: its rules stay, the C code inside
them becomes Rust, and the crate's `build.rs` makes the parser from it, as the old build made C from it. Never
translate the C file bison or re2c generated (tables of a state machine).
- re2c: keep the `.re`/`.l` file and every rule block as it is (named definitions, conditions, rules in the same
  order, re2c's own settings as the Rust API needs them); translate the code in each action to Rust. `build.rs` runs
  `re2c --lang rust` with the flags the old build gives the file ( `-c`, `-F`, `--case-inverted`...)
  into `OUT_DIR`, and the crate `include!`s the result. Flags that only lay out C code (`-b`, `-g`) have no Rust form:
  re2c refuses `-b` with `--lang rust`.
- bison: rewrite the grammar for grmtools (`lrpar`, `YaccKind::Grmtools`; build with `lrpar::CTParserBuilder` in
  `build.rs`): the same rule names, the same token names, the same `%expect`, each action in Rust. grmtools has no
  `%precedence`: write `%nonassoc` (the same parser when bison reports no conflict). A quoted `'\''` token is `"'"`;
  leave out token numbers (`%token END 0`), aliases (`"end of file"`) and `<types>`. The lexer (re2c) gives the
  parser its tokens. `lalrpop` instead needs a reason in the plan.
- A mid-rule action (code between symbols of a production) has no grmtools form: move it into a helper rule (an
  empty rule, or one holding the part before it); a production with `error` has no grmtools form either (grmtools
  repairs errors itself).

## Code generators rewritten in Rust (phase gen)
A source file made by the repo's own generator (php-src's `_arginfo.h` from a `.stub.php`) is never translated:
the generator was rewritten in Rust before any module (`gen/<id>`, checked to make the old files byte for byte).
A module that used such a file calls the generator's library from its `build.rs` (a build-dependency by path) on
its own inputs and `include!`s the `<input>.rs` it writes into `OUT_DIR`. The C side of a mixed build keeps
including the generated C files in git as before.
