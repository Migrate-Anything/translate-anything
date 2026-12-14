- Stub bodies: `??? // tak: todo` (the stub marker tak looks for is `???`; Predef's, it throws
  NotImplementedError); it fits any def of any return type. A val's right-hand side or an object's body needs a real
  value. Types keep all their members; constants and tables get their real values.
- `tak build` must succeed at the end of scaffolding (the gate): scalac compiles every `.scala` outside `src/test/`
  and `examples/` together, then the tests against it.
