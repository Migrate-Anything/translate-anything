- Stub bodies: `panic(nil) // tak: todo` (the stub marker tak looks for is `panic(nil)`); functions with results
  still need it as the last statement. Types keep all their fields; constants and tables get their real values.
- Integration files: `go.mod` (no `require` unless DEPS.md lists the module), package documentation files.
- Unused imports and variables are compile errors in Go: a stub file imports only what its signatures use.
- `tak build` must succeed for the whole module at the end of scaffolding (the gate).
