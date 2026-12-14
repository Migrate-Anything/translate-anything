- The target is ONE npm package rooted at the target repo root: `package.json` (its name from the spec, else the
  source's), `tsconfig.json` and `tsconfig.test.json`. A node's `target_module` is a `.ts` file or a folder with
  `index.ts`; sources live under `src/` unless ROOT.md says else.
- Contracts are TypeScript: exported functions with full parameter and return types, classes with their members'
  types, interfaces and type aliases for every object that crosses a module, `const`s. Name every exported item as the
  plan's `api` table says. A value the source keeps dynamic is `unknown` at the edge, never `any`.
- ROOT: put `package.json`, `tsconfig.json`, `tsconfig.test.json`, `.gitignore` and the hand-written `.d.ts` of outside
  APIs (std_only: Node's) in integration_files. Choose the module format once (the source's: CommonJS or ES modules)
  and say it in ROOT.md, with how one module imports another (`import x = require("./x")` for `export =`).
- When the spec asks for the package's declaration file at a set path (`dist/<name>.d.ts`), the file whose emit it is
  (`src/<name>.ts`) is planned for its shape: what it exports, as the spec says (`export =` of a function merged with a
  namespace of its types, for one).
