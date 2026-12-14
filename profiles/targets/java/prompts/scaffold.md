- Stub bodies: `throw null; // tak: todo` (the stub marker tak looks for is `throw null`); it compiles in any method
  or constructor, of any return type (a `static {}` block cannot hold it: fill a table's initializer for real).
  Types keep all their members, fields their types; constants and tables get their real values.
- A class with only static members gets its `private` constructor now; `final` fields a constructor stub never
  assigns are fine (the stub throws).
- `tak build` must succeed for the whole module at the end of scaffolding (the gate): javac compiles every `.java`
  outside `src/test/` and `examples/` as one module, then the tests against it.
