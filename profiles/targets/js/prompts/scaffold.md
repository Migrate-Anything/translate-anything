- Stub bodies: `throw null; // tak: todo` (the stub marker tak looks for is `throw null`). Exports are written now
  (every name the contract lists), constants and tables get their real values.
- `tak build` must succeed at the end of scaffolding (the gate): every file passes `node --check`.
