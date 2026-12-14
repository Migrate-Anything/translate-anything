- The target is one npm package at the target repo root: `package.json`, modules under `src/`; a node's
  `target_module` is a module file or a folder of them.
- Contracts are JavaScript with JSDoc: each exported function and class with its parameters, return value and the
  errors it throws (their `name`/`code`), exported constants with their values. Name every item as the plan's `api`
  table says.
- ROOT: put `package.json` (name, `main`/`exports`, `bin`, `"type"` for the module system, no dependencies in a
  std_only run) and `.gitignore` in integration_files; say in ROOT.md › Conventions whether the package is CommonJS
  or ES modules.
