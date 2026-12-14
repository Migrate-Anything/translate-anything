- One file `tests/<Name>Test.php` per source test file: a class `<Name>Test` (no base class) with one `public function
  test<SourceCaseName>(): void` per source case, `setUp()`/`tearDown()` for a fixture. The kit's runner names a test
  `<Class> > testX` and loads the code with the repo's autoloader (or finds `Name.php` under src/).
- Checks: `assert($actual === $expected, 'message')`, or a helper class of the tests (`tests/Check.php`) that throws
  AssertionError with both values; a test that expects an exception catches it and fails when none is thrown. No
  PHPUnit (`$this->assertSame` does not exist here).
- Data files: by a path from the target root (`__DIR__ . '/fixtures/...'`). Never call `exit` in a test.
