- Typical fixes: a function defined in a header without `inline` (two definitions at link time), a missing
  `#include`, a static initialisation order problem between files (a function-local static), a name outside the
  library's namespace.
