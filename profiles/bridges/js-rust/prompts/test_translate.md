- `describe`/`it`/`test`/`t.test` → one `#[test] fn` per case (snake_case of the description); `beforeEach` →
  a helper called at the start of each test; tap's `t.plan(n)` → nothing (the loop checks every row).
- Fixture modules and tables (`test/fixtures/*.js`, one module per case) → Rust tables in a shared test helper
  module or data files in `tests/fixtures/`; keep every row.
- Tests that check TS types only (`tsc --noEmit`, `expectType`) are not run-time tests: list them as dropped.
