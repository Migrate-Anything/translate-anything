- `TestX` → `#[test] fn test_x`; table-driven tests keep every row (a loop that names the failing row, or one
  test per row); `t.Run(name, ...)` subtests → one test each or named rows.
- `Example*` functions with an `// Output:` comment → a test that captures the output and compares it.
- Benchmarks (`BenchmarkX`) and fuzz targets are dropped; helpers with `t.Helper()` → plain functions.
