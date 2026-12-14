# Python → Rust bridge rules

How Python maps to Rust. They add to the Rust target rulebook.

## Memory & ownership
- Classes → `struct` + `impl`; `@dataclass` / pydantic models → plain structs with
  `#[derive(Debug, Clone, PartialEq)]` (+ serde derives when serialised).
- `None` → `Option`; values of mixed types → an `enum`; free-form JSON-like data → `serde_json::Value`.
- Python shares objects by reference: an object two owners change → one owner and `&mut` borrows, or ids into a
  store; `Rc<RefCell<_>>` only where the plan says so.

## Errors
- Exceptions → `Result<T, E>` with one error enum per module (`thiserror` if allowed). Exceptions that
  reach the user keep their message text and exit code. `try/except/finally` → `match`/`?` + RAII/guards.
- Never `unwrap()` on input-dependent values in library code; `expect` only for true invariants.

## Numbers & overflow
- Integers: Python ints are unbounded. Use `i64` by default; `u64`/`i128` or a big-int crate only where the
  source really exceeds that range. Division: `//` floors (use `div_euclid` / explicit floor for negatives), `%`
  follows the divisor's sign.

## Strings & bytes
- `str` → `String` / `&str`; `bytes` / `bytearray` → `Vec<u8>` / `&[u8]`. A `str` may hold lone surrogates (made by
  `errors="surrogateescape"` or `surrogatepass`): where the source decodes that way, keep the bytes (`Vec<u8>` or
  `OsString`), since `String` cannot hold them. ROOT's `text` decision says which.
- A function that takes `str` or `bytes` (and decodes the bytes) becomes one entry per form (`&str` and `&[u8]`);
  only the bytes form can meet bytes that are not valid UTF-8, and it decodes them as the source does.
- Decoding follows the source: the same encoding and the same error rule (`strict` raises, `replace` gives U+FFFD,
  `ignore` drops). `len()` and indexing count code points, not bytes: use `chars()` where the source counts.

## Collections
- `dict`/`list`/`tuple`/`set` → `HashMap`/`Vec`/tuples/`HashSet`.
- Dicts keep insertion order: use `indexmap::IndexMap` when iteration order reaches output
  (it must be in DEPS.md or `extra_packages`), `HashMap` otherwise. Sets that are printed → sort or `IndexSet`.

## Generics, templates & macros
- Inheritance → traits (shared behaviour) or enums (closed set of subclasses); mixins → traits with default
  methods. Duck typing → a trait with the methods actually called; `**kwargs` → an options struct with `Default`.

## Concurrency
- `async`/`await` → the async runtime chosen in DEPS.md (usually `tokio`); keep sync code sync.
- `threading`/`multiprocessing` → `std::thread` / `rayon` (if allowed) with the same observable ordering.

## I/O & output format
- Reproduce observable behaviour, including HTTP responses.
- f-strings / `%` / `str.format` → `format!` with the same widths and precision. `repr()`/`str()` of
  floats, lists and dicts need a helper that copies Python's output (shared utility module);
  `json.dumps` defaults (`", "`, `": "`, `ensure_ascii=True`) differ from `serde_json` — match them when
  the output is observable.
- Paths → `std::path::PathBuf`; `open()` → `std::fs` with the encoding the source uses.
- Environment / config: read the same env var names the source reads.

## Globals
- Module-level mutable globals → the target's context-struct rule.

## Structure
- Frameworks follow the conventions in `.tak/deps/DEPS.md` instead of facades.
- A module is a package or a file.
- Console entry points (`[project.scripts]`, `if __name__ == "__main__"`) → `[[bin]]` targets with the
  same name.

## Tests
- pytest/unittest cases → one `#[test] fn` each. Fixtures → helper functions; `parametrize` → one test
  per parameter set (or a loop that names the failing case).
