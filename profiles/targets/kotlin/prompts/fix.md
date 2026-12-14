- One test, by hand (from the target root): run tak's test command with `--only '<test file>#<test name>'` (the kit's
  JVM runner: `java <kit>/profiles/targets/kotlin/runner/TakTest.java --ext .kt --compile 'kotlinc -nowarn -cp @cp@ -d
  @out@ @files@' --cp <kotlin-stdlib.jar:kotlin-test.jar> --classes .tak-test/main --tests src/test/kotlin --out
  .tak-test/tests --only ...`, after compiling the program into `.tak-test/main`).
- No stubs left, no library beyond the standard library (std_only) or `.tak/deps/DEPS.md` and ROOT `extra_packages`.
