- Stub bodies: `raise NotImplementedError # tak: todo` (the stub marker tak looks for is `raise NotImplementedError`).
  Modules and classes keep all their methods; constants and tables get their real values; the requires between files
  are written now.
- `tak build` must succeed at the end of scaffolding (the gate): every file passes `ruby -wc`.
