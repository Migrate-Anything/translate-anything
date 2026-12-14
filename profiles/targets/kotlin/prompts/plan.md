- The target is one Kotlin source tree at the target repo root: packages under `src/main/kotlin/` (a node's
  `target_module` is a package folder or one `.kt` file of one); programs may get their own source root
  (`src/<name>/kotlin/`) when the spec keeps them out of the library.
- Contracts are Kotlin: public classes, objects and top-level functions with every signature (parameter and return
  types, nullability), properties that cross a module with their types, `const val` constants with their values.
  Name every item as the plan's `api` table says; `internal` for what only the module uses.
- ROOT: put `build.gradle.kts` (the Kotlin JVM plugin, no dependency in a std_only run) and `.gitignore` in
  integration_files; name the packages of the public API in ROOT.md.
