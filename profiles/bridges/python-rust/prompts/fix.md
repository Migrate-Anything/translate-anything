- Compare against the Python implementation for the failing behaviour; mismatches are usually in
  string/number formatting, dict ordering, integer division/modulo, default arguments, or exception paths.
- If the failure is inside a third-party behaviour, fix it in the facade, not in the caller.
