- One Rust `#[test] fn` per source test case, with the same name; equality asserts → `assert_eq!` with the
  same expected values.
- Tests driving an executable → integration tests using `std::process::Command::new(env!("CARGO_BIN_EXE_<name>"))`.
- Public-API tests → `<crate>/tests/<source_test_name>.rs`; tests of internal functions →
  `#[cfg(test)] mod tests` at the bottom of the module file that owns the function.
- A source test built with another value of a build-time setting (`-DINI_MAX_LINE=20`) sets that field of the
  runtime setting the plan made for it (for example an options struct and an entry point that takes it); same name and expected values otherwise.
