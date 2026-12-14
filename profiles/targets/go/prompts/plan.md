- The target is ONE Go module rooted at the target repo root: `go.mod` (module path from the spec, else
  `<source-name>` in lower case), with the `go` line ROOT.md sets. A node's `target_module` is a folder (a package);
  its files are `.go` files directly in that folder (a sub-folder is another package, so another node).
- Contracts are Go: exported `type` definitions with field types, `func` signatures with full parameter and result
  types (errors last), methods with their receivers, `const`/`var`. Name every exported item as the plan's `api`
  table says. Use `[]byte` for the source's bytes; `string` holds text (a Go string is bytes: ROOT's `text`
  decision says whether indices count bytes or characters).
- ROOT: put `go.mod`, `.gitignore`, and the package documentation file(s) in integration_files; executables in
  `cmd/<program>/`. Packages may not import each other in a cycle: shared types go to a package lower down, named
  in ROOT.md.
- Settings the source chooses when it is built (C `-D` macros, build tags) and the tests build with other values (the
  brief lists them): one build serves every test, so each becomes a field of an options struct (its zero value or a
  `Default...` constructor gives the source's defaults) taken by `...WithOptions` functions next to the plain ones.
