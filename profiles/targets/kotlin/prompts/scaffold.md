- Stub bodies: `TODO() // tak: todo` (the stub marker tak looks for is `TODO()`); it compiles in any function of any
  return type (it returns Nothing). A property's initializer or an `init` block needs a real value, not a stub.
  Types keep all their members; constants and tables get their real values.
- `tak build` must succeed at the end of scaffolding (the gate): kotlinc compiles every `.kt` outside `src/test/`
  and `examples/` together, then the tests against it.
