- Typical fixes: a circular import (move the shared name to a module both import, or import inside the function), a
  name `__init__.py` does not re-export that callers import from the package, a module-level object made at import
  time that reads another module's state that is not set yet, a program entry missing from `[project.scripts]`.
