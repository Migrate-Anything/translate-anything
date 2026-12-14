- Stub bodies: `__builtin_trap(); // tak: todo` (the stub marker tak looks for is `__builtin_trap()`; it never
  returns, so it fits any return type). Classes keep all their members; constants and tables get their real values.
- `tak build` must succeed at the end of scaffolding (the gate): every `.cpp` file compiles with -Wall -Wextra.
