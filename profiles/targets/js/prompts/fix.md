- One test, by hand (from the target root): `node --test --test-name-pattern='^<test name>$' test/<file>.test.js`
  (the name of a test inside `describe` is its own name).
- No stubs left, no package beyond Node's own modules (std_only) or `.tak/deps/DEPS.md` and ROOT `extra_packages`.
