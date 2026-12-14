- One test, by hand (from the target root): run tak's test command with `--only '<test file>#<test name>'` (the kit's
  JVM runner, `<kit>/profiles/targets/scala/runner/TakTest.java --ext .scala --compile 'scalac ... -cp @cp@ -d @out@
  @files@' --cp <scala library>`, after compiling the program into `.tak-test/main`).
- No stubs left, no library beyond the standard library (std_only) or `.tak/deps/DEPS.md` and ROOT `extra_packages`.
