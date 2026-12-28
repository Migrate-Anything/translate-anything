- Stub bodies: `todo!() // tak: todo` (functions; the stub marker tak looks for is `todo!(`), `Default`-free structs keep
  all fields. Constants get their real values.
- Integration files: `pub mod x;` declarations, `pub use` re-exports, `Cargo.toml` members/[[bin]] targets.
  Crates in manifests must come from `.tak/deps/DEPS.md` or ROOT `extra_packages`.
- Add `#![allow(dead_code, unused_variables)]` only in stub files if needed to keep warnings sane — never
  `#![allow(warnings)]`, and implementers remove it.
- `tak build` must succeed for the whole workspace at the end of scaffolding (the gate).
