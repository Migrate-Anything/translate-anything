- Stub bodies: `raise NotImplementedError  # tak: todo` (the stub marker tak looks for is `raise NotImplementedError`).
  Classes keep all their methods and attributes; constants and tables get their real values; imports between modules
  are written now (the check reads syntax only: a circular import shows when the tests run).
- `tak build` must succeed at the end of scaffolding (the gate): every file parses.
