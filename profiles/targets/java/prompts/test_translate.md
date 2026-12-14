- One class `<Name>Test` per source test file, in `src/test/java/<package path>/<Name>Test.java`, with a public
  no-argument constructor; one `public void test<SourceCaseName>()` per source test case (the source's name in
  lowerCamel after `test`); a source fixture → `public void setUp()` / `public void tearDown()`. Only those methods
  run: a helper is any other method, or a class whose name does not end in `Test`.
- Asserts: Java has no assert library in the JDK and `assert` is off unless the JVM is told: write the checks as a
  small helper class of the tests (`src/test/java/<package>/Check.java`: `eq(expected, actual, what)` throwing
  `AssertionError` with both values), written once and shared (the first translator writes it, the others add to
  it), or `throw new AssertionError(...)` inline. A test that expects a failure checks the status code, or catches
  the exception and checks it, as the source does.
- Put the test in the package of the code under test when it reaches package-private members; else import the public
  API. Data files: by a path from the target root (copy the source's fixtures under `src/test/resources/`).
- Never call `System.exit` in a test, never print instead of checking.
