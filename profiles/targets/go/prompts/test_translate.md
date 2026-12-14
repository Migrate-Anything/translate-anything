- One top-level `func TestXxx(t *testing.T)` per source test case, named after it (`test_parse_where` →
  `TestParseWhere`); equality asserts → `if got != want { t.Errorf("...: got %q, want %q", got, want) }` (or
  `reflect.DeepEqual` for slices and maps) with the same expected values.
- Tests driving an executable build it once in `TestMain` (`go build -o` into `t.TempDir()`-like folder) or call the
  program's `run(args, stdin, stdout, stderr) int` function when the plan has one; compare stdout, stderr and exit
  code as the source test does.
- Public-API tests → `<pkg>/<name>_test.go` in `package <pkg>_test`; tests of unexported functions → `package <pkg>`.
- Test data files go in `<pkg>/testdata/` (Go's tools ignore that folder).
