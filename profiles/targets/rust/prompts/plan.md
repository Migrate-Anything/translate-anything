- Target layout is yours to decide (ROOT) but must be a Cargo workspace or single package rooted at the
  target repo root; name crates/modules in idiomatic snake_case derived from the module's role.
- Contracts are Rust: `pub struct`/`pub enum`/`pub trait` definitions with field types, `pub fn` signatures
  with full parameter/return types, `pub const`, error enums. Use slices at API boundaries (`&[u8]` for the source's
  bytes; `&str` only for text ROOT's `text` decision says is valid UTF-8); no raw pointers.
- ROOT: put `Cargo.toml` (workspace or package), `.gitignore`, `src/lib.rs`/`src/main.rs` (or crate roots)
  in integration_files. External crates come from `.tak/deps/DEPS.md`; small helpers go in the ROOT
  sidecar's `extra_packages` (default: none). Place the `deps` subtree (dependency facades) if it exists.
- Settings the source chooses when it is built (C `-D` macros, build tags) and the tests build with other values
  (the brief lists them): a Rust crate is built once, so each becomes a runtime setting with the same default, a
  field of an options struct (`Default` gives the source's defaults), for example taken by entry points next to
  the plain ones. Not a cargo feature: one build must serve every test. List each in "api" (source = the name).
