- Stub bodies: `throw null; // tak: todo` (the stub marker tak looks for is `throw null`); it type-checks in a function
  with any return type. Types keep all their members; constants and tables get their real values.
- Integration files: `package.json` (the spec's fields; `"scripts": {"build": "tsc -p tsconfig.json"}` unless the spec
  says else; no dependencies unless DEPS.md lists them), `tsconfig.json` with `strict`, `noEmitOnError`,
  `declaration` (a library), `rootDir`, `outDir: "dist"` and the module format of ROOT.md, and `tsconfig.test.json`:
  `{"extends": "./tsconfig.json", "compilerOptions": {"rootDir": ".", "noEmit": true, "declaration": false},
  "include": [<the program's folders>, "test/**/*.ts", "**/*.test.ts"]}` (tak compiles the tests with it into
  .tak-test/).
- Leave `noUnusedLocals` and `noUnusedParameters` off unless the spec asks for them: a stub never reads its
  parameters, so with them on every stub is a build error (TS6133). When the spec asks for them, a stub reads each
  parameter before the marker (`void a; void b; throw null; // tak: todo`; a private parameter property:
  `void this.raw;`) and imports only what its signatures use; the implementer removes those `void` lines.
- `tak build` must succeed for the whole package at the end of scaffolding (the gate).
