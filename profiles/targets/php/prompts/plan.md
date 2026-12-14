- The target is one PHP package: classes under `src/` in the spec's namespace (PSR-4, one class per file), programs in
  `bin/`; a node's `target_module` is a class file or a folder of them.
- Contracts are PHP: each class with every public method's typed signature, constants with their values, the
  exceptions each method throws (documented). Name every item as the plan's `api` table says.
- ROOT: put composer.json (the PSR-4 autoload map, `bin`, no require but php/ext-* in a std_only run) and
  `.gitignore` in integration_files.
