- One file `tests/test_<name>.cpp` per source test file: one free function `void test_<source case name>()` in the
  global namespace per source case, checking with `assert` (`#include <cassert>`); an exception the test does not
  catch fails it. No GoogleTest or Catch2 (libraries): a source `TEST(Suite, Name)` becomes `test_Suite_Name()`.
- Shared helpers go in a file of `tests/` that defines no `test_` function. Data files: by a path from the target
  root.
- Never call `exit(0)` in a test, never print instead of checking.
