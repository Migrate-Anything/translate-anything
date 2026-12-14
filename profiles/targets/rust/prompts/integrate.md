- Typical fixes: missing `pub mod`, wrong `use` paths, visibility (`pub(crate)` vs `pub`), crate
  dependencies between workspace members (`foo = { path = "../foo" }`), `[[bin]]` entries.
- If `cargo check` suggests `cargo fix`, you may run `cargo fix --allow-dirty --lib -p <crate>` for that crate.
