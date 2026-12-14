- One file `test/<name>_test.dart` per source test file: one top-level `void test<SourceCaseName>()` (or
  `Future<void> ... async`) per source case; a fixture → top-level `setUp()` / `tearDown()`. The kit's runner finds the
  `test*` functions through dart:mirrors and runs each in its own process with assertions on.
- Checks: `assert(actual == expected, 'message')`, or a helper of the tests that throws `StateError` with both values;
  a test that expects an error catches it and throws when none came. No package:test (`test()`, `expect`, `group`).
- Import the library as `package:<name>/<name>.dart`; data files by a path from the target root.
