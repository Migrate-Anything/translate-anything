- pytest functions / unittest methods → one `#[test] fn` per case; `assert x == y` → `assert_eq!`,
  `pytest.raises(E)` → assert the matching `Err` variant; `parametrize` → one test per parameter set.
  Fixtures → plain helper functions; `tmp_path` → `tempfile` only if allowed, else
  `std::env::temp_dir()` + a unique name.
- Tests that mock a third-party library: test the code against the facade (with a fake implementation of
  the facade's trait if the contract has one), never against the crate.
