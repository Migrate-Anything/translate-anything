- Stub bodies: `throw new \LogicException(); // tak: todo` (the stub marker tak looks for is
  `throw new \LogicException()`). Classes keep all their methods and properties; constants get their real values.
- `tak build` must succeed at the end of scaffolding (the gate): every file passes `php -l`.
