- Stub bodies: `@panic(""); // tak: todo` (the stub marker tak looks for is `@panic("")`; it is noreturn, so it fits
  any return type). Parameters a stub does not use need `_ = name;`. Types keep all their fields; constants get their
  real values.
- `tak build` must succeed at the end of scaffolding (the gate): the library and every test file compile.
