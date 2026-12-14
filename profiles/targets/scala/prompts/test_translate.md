- One class `<Name>Test` per source test file, in `src/test/scala/<package path>/<Name>Test.scala` (the file named
  after the class), with a no-argument constructor; one `def test<SourceCaseName>(): Unit` per source test case;
  a source fixture → `def setUp(): Unit` / `def tearDown(): Unit`. Only those methods run (no munit, no scalatest).
- Asserts: `assert(cond, message)` (Predef: throws AssertionError), or a helper object of the tests
  (`src/test/scala/<package>/Check.scala`: `eq(expected, actual, what)` throwing `AssertionError` with both values),
  written once and shared. A test that expects a failure checks it as the source does (`intercept`-style: a
  try/catch that fails when nothing is thrown).
- Data files: by a path from the target root. Never call `sys.exit` in a test, never print instead of checking.
