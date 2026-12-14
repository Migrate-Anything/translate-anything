- One test, by hand (from the target root): run tak's test command with `--only '<test file>#<test name>'` (the
  runner: `java <kit>/profiles/targets/java/runner/TakTest.java --classes .tak-test/main --tests src/test/java --out
  .tak-test/tests --only ...`, after compiling the program into `.tak-test/main`).
- No stubs, no classes beyond the JDK (std_only) or `.tak/deps/DEPS.md` and ROOT `extra_packages`.
