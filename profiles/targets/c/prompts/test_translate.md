- One file `tests/test_<name>.c` per source test file: one `void test_<source case name>(void)` per source case,
  checking with `assert` (`#include <assert.h>`; a message: `assert(x == 3 && "want 3")`), or printing why to
  stderr and calling `abort()`. The kit's runner finds the `test_` functions and runs each in its own process.
- A fixture is a helper function the tests call; shared helpers go in a file of `tests/` that defines no `test_`
  function. Data files: by a path from the target root.
- Never call `exit(0)` in a test (it passes whatever happened), never print instead of checking.
