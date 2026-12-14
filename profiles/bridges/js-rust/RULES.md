# JavaScript / TypeScript → Rust bridge rules

How JS and TS map to Rust. They add to profiles/targets/rust/RULEBOOK.md (do not repeat its rules).

## Memory & ownership
- Objects are shared by reference in JS: decide per value in the contract whether Rust owns it (a struct field),
  borrows it (`&T`), or really shares it (`Rc`/`Arc`, only when two owners mutate or outlive each other).
- Closures that capture and change outer variables → a struct with methods, or `FnMut`; callbacks passed in an
  options object → generic `F: Fn(..)` or `Box<dyn Fn(..)>`.

## Errors
- `throw` → `Result<T, E>` with one error enum per module; a thrown `TypeError`/custom error class keeps its
  message text when it reaches the user or a test. `try/catch` that recovers → `match`.
- Functions that return `null`/`undefined`/`false` on failure → `Option<T>` (keep the "no answer" path; do not
  turn it into an error).

## Numbers & overflow
- A JS `number` used as a count, index or length → `usize`/`u64`; used for values that may be fractional,
  negative or huge → `f64`. Version numbers, ids and parsed integers: choose the integer type the source's
  checks imply (e.g. `Number.MAX_SAFE_INTEGER` limits → `u64` with the same limit check).
- `parseInt`/`Number()`/unary `+` → helpers that copy JS rules (leading spaces, `""` → 0 or NaN, partial parses).
- Number → text must match JS (`String(1.0)` is `"1"`, `0.1 + 0.2`, exponent forms): a helper in the shared
  utility module when it reaches output.

## Strings & bytes
- `string` → `String`/`&str`. Code that indexes, slices or measures strings counts UTF-16 units: if the input can
  hold non-ASCII text, copy that (`encode_utf16`), otherwise note in the contract that ASCII is assumed.
- Template literals → `format!`. `toUpperCase`/`localeCompare` differ from Rust's on non-ASCII: match where tested.
- JS regexes → the `regex` crate when its syntax is enough (no lookaround, no backreferences); otherwise
  `fancy-regex` if DEPS.md allows it, or hand-written parsing. Keep the exact pattern semantics, flags and the
  stateful `g`/`lastIndex` behaviour where the code relies on it.

## Collections
- Arrays → `Vec`; `Map`/`Set` → `IndexMap`/`IndexSet` when iteration order reaches output (insertion order),
  else `HashMap`/`HashSet`. Plain objects used as maps → the same; objects with a fixed shape → structs.
- `Array.prototype.sort` is stable and, with no comparator, sorts by UTF-16 string order: match it.

## Generics, templates & macros
- TS types → Rust types: interfaces and type aliases of object shapes → structs (optional props → `Option`);
  union types → enums (string-literal unions → fieldless enums with the same spellings for output); generics →
  generics with the bounds the code uses; `any`/`unknown` → an enum of the shapes really used, or
  `serde_json::Value` only at JSON edges. Type guards → `match` / methods returning `Option`.
- Untyped JS: infer the types from how values are used and tested; write them in the contract once.
- Classes → struct + `impl`; `extends` → a trait (open set) or an enum (closed set); static members → associated
  fns/consts. Getters/setters → methods. `instanceof` checks → enum matches.
- Options objects with defaults → a struct with `Default`; variadic/overloaded signatures → separate functions or
  an enum argument; keep the common form under the original name.

## Concurrency
- `async`/`await` and Promises: keep sync Rust unless the code really waits on I/O concurrently; then the async
  runtime in DEPS.md (usually `tokio`). Event emitters → callbacks or channels. The output order must match.

## I/O & output format
- `console.log` of strings → `println!`; of objects/arrays → a helper that copies Node's `util.inspect` format only
  where it reaches tested output. `JSON.stringify` → `serde_json` with the same key order, spacing (`null, 2`
  indent) and number text.
- `process.argv`, `process.exit(code)`, `process.stdout.write` → `std::env::args`, `std::process::exit`,
  `print!`/`Write`. Same exit codes and messages.

## Globals
- Module-level state (caches, counters, config read at import) → the target rule (context struct, or
  `OnceLock`/`Mutex` in one module). Frozen constant tables → `const`/`static` arrays or `phf`-free matches.

## Structure
- One JS/TS file → one Rust module, located where the plan says; `index.js`/`index.ts` → `mod.rs` or the crate
  root. The package's main export (`module.exports`, the `exports`/`main` entry) → the crate's public API with
  the same names in snake_case.
- `bin` entries in package.json → `[[bin]]` targets with the same names.

## Tests
- mocha/jest/vitest/tap/`node:test` cases (`it`, `test`, `t.test`) → one `#[test] fn` each, keeping the description
  in the name; `describe` blocks → name prefixes or `mod`s. `expect(x).toBe(y)`/`t.equal` → `assert_eq!`;
  `toThrow` → assert the `Err` variant; snapshot tests → compare with the snapshot text copied to
  `tests/fixtures/`.
- Data-driven tests (fixture arrays, a folder of case modules) → a table in Rust iterated by one test per fixture
  group, naming the failing row; every row and expected value is kept.
