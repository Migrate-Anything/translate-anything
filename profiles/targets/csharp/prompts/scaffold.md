- Stub bodies: `throw new NotImplementedException(); // tak: todo` (the stub marker tak looks for is
  `throw new NotImplementedException()`; an expression-bodied member can hold it too). Types keep all their members;
  constants and tables get their real values.
- `tak build` must succeed at the end of scaffolding (the gate): `dotnet build` of every project under src/.
