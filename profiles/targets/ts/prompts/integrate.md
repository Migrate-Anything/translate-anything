- Typical fixes: an import path (relative, no extension under CommonJS), `export =` imported with `import x = require()`
  (or `esModuleInterop` for a default import), a type used across modules but not exported, a cycle between modules
  that read each other's values at load time (move the shared part down), tsconfig `include`/`rootDir`.
