- C test runners (a `main` calling `test_*` functions, assert macros, minunit/cmocka/Unity/greatest, shell scripts
  diffing output) → one `public void test<Name>()` per C test case; a C test function that checks several things
  stays one test with the same checks in the same order.
- Golden-output tests: copy the fixture files under `src/test/resources/` (register them too) and compare the bytes.
- Tests of `static` functions are tests in the package of the class that holds them (package-private access).
