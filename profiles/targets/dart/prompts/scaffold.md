- Stub bodies: `throw UnimplementedError(); // tak: todo` (the stub marker tak looks for is
  `throw UnimplementedError()`). Classes keep all their members; constants and tables get their real values; a
  `final` field a stub constructor cannot set gets a placeholder initializer the implementer replaces.
- `tak build` must succeed at the end of scaffolding (the gate): `dart analyze` reports no error.
