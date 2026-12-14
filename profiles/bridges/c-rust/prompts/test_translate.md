- C test runners (custom `main` calling `test_*` functions, assert macros, minunit/cmocka/Unity/greatest,
  shell scripts diffing output) → one `#[test] fn` per C test case; C `assert(x)` → `assert!(x)`.
- Golden-output tests: copy fixture files into `tests/fixtures/` (register them too) and compare exactly.
- Tests of `static` functions are internal tests.
