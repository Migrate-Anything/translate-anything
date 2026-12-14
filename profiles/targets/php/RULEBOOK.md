# PHP target rulebook

The kit's notes on writing PHP 8 code, the same for every source language: a hint for every agent. The bridge notes
(composed in the run from the two languages' cards, or `profiles/bridges/<lang>-php/RULES.md`) add how the source
language maps to PHP. Follow them where they fit the code; where the code in front of you needs something else, do
what the code needs and list the note in `hints_ignored` of your result, with why. A public signature, a set of public
names or a ban the run's spec pins wins over every note here and in the bridge notes. Where two agents could
reasonably translate a construct differently, the planners' ROOT.md › Conventions says which way; every unit follows
it.

## Safety & style
- PHP and its bundled extensions; a Composer package only from `.tak/deps/DEPS.md` plus the ROOT sidecar's
  `extra_packages` (a std_only run has none). No `eval`, no `@` to silence an error, no `extract`, no `global`, no
  FFI, unless the spec asks for it or in the boundary layer's files.
- `declare(strict_types=1);` in every file; typed parameters, returns and properties; `final` classes unless the
  source extends them.
- PHP finds a wrong name only when the line runs: the check reads syntax only, so every branch the source has needs a
  test or a difftest case that runs it.
- Errors: exceptions of a class per kind a caller catches (extending the SPL ones: InvalidArgumentException,
  RuntimeException); never `catch (\Throwable)` without rethrowing or a comment that says why the source ignores it.

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr bytes, exit codes (`exit(n)`), error messages, files
  written, numeric results.
- Strings are bytes: `strlen` counts bytes, `mb_*` functions count UTF-8 characters, as the source counts. `==`
  compares loosely: use `===`.
- int is 64-bit and turns into a float on overflow: where the source's integers wrap, mask the result
  (`& 0xFFFFFFFF`, then the sign) as its width does; `intdiv` truncates toward zero, `%` keeps the dividend's sign.
  Floats print with `var_export`-style precision only when told: format as the source prints.

## Data
- Arrays are both lists and ordered maps (`'1'` keys become ints): a list stays a list (`array_values` after
  filtering); readonly classes for records, enums for fixed sets, `null` (a `?T` type) for absence.

## Structure
- PSR-4: code under `src/`, one class per file named after it, namespaces from the spec (else the source project's in
  CamelCase); programs in `bin/<name>` (a shebang `#!/usr/bin/env php`). composer.json (autoload map, bin) is the
  delivery's. Names keep the source's (the plan's `api` table): `camelCase` methods, `PascalCase` classes,
  `UPPER_SNAKE` constants.

## Tests
- Test translation writes `tests/<Name>Test.php`: a class `<Name>Test` with one `public function test<SourceName>():
  void` per source case (setUp/tearDown for a fixture), checked with `assert(..., 'message')` (the kit's runner turns
  assertions on) or a helper of the tests that throws AssertionError: no PHPUnit (a package). Keep every assertion and
  expected value; a test never calls `exit`.
