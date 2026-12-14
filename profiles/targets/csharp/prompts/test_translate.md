- One file `tests/<Name>Tests.cs` per source test file: a public class `<Name>Tests` with a public no-argument
  constructor and one `public void Test<SourceCaseName>()` (or `public async Task ...`) per source case; a fixture →
  `public void SetUp()` / `public void TearDown()`. The kit's runner names a test `<Class> > TestX`.
- Checks: a helper of the tests (`tests/Check.cs`: `Eq(expected, actual, what)` throwing an `AssertException` it
  declares, with both values), written once and shared; a test that expects an exception catches it and fails when
  none is thrown. No xUnit/NUnit/MSTest attributes or asserts.
- Data files: by a path from the target root. Never call `Environment.Exit` in a test.
