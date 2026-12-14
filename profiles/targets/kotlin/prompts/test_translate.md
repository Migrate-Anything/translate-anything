- One class `<Name>Test` per source test file, in `src/test/kotlin/<package path>/<Name>Test.kt` (the file named
  after the class), with a no-argument constructor; one `fun test<SourceCaseName>()` per source test case (the
  source's name in lowerCamel after `test`); a source fixture → `fun setUp()` / `fun tearDown()`. Only those
  functions run: no `@Test` annotation is read.
- Assert with kotlin.test (`assertEquals(expected, actual, message)`, `assertFailsWith<E> { }`, `assertTrue`,
  `assertNull`); it comes with the compiler. A test that expects a failure checks it as the source does.
- Tests are compiled as another module: they reach the program's public names only (not `internal`). Data files: by
  a path from the target root (copy the source's fixtures under `src/test/resources/`).
- Never call `exitProcess` in a test, never print instead of checking.
