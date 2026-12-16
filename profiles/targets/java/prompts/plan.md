- The target is ONE JPMS module rooted at the target repo root: `src/main/java/module-info.java` and its packages
  under `src/main/java/`. A node's `target_module` is a package (a folder under `src/main/java/`) or one `.java` file
  of one; programs may get their own source root (`src/<name>/java/`) when the spec keeps them out of the library.
- Contracts are Java: public types with every member's signature (parameter and return types, checked exceptions),
  fields that cross a module with their types, `static final` constants with their values. Name every item as the
  plan's `api` table says. A package-private member is fine for what only one package uses.
- ROOT: put `src/main/java/module-info.java` (`exports` only the public API's packages, `requires` only the JDK
  modules the code uses), `pom.xml` when the run chose libraries (one `<dependency>` each: the kit's build reads
  only these entries) and `.gitignore` in integration_files; name the module and its exported packages in ROOT.md,
  with the release level (`$TAK_JAVA_RELEASE`, 17 when unset) when the spec sets one.
