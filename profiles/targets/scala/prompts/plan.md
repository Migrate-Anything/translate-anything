- The target is one Scala 3 source tree at the target repo root: packages under `src/main/scala/` (a node's
  `target_module` is a package folder or one `.scala` file of one); programs may get their own source root.
- Contracts are Scala: public classes, traits, objects, enums and case classes with every signature (parameter and
  return types), vals that cross a module with their types, constants with their values. Name every item as the
  plan's `api` table says; `private[pkg]` for what only one package uses.
- ROOT: put `build.sbt` (scalaVersion, no libraryDependencies in a std_only run) and `.gitignore` in
  integration_files; name the packages of the public API in ROOT.md.
