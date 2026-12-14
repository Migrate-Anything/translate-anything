# Dart target rulebook

The kit's notes on writing Dart 3 code (on the VM), the same for every source language: a hint for every agent. The
bridge notes (composed in the run from the two languages' cards, or `profiles/bridges/<lang>-dart/RULES.md`) add how
the source language maps to Dart. Follow them where they fit the code; where the code in front of you needs something
else, do what the code needs and list the note in `hints_ignored` of your result, with why. A public signature, a set
of public names or a ban the run's spec pins wins over every note here and in the bridge notes. Where two agents could
reasonably translate a construct differently, the planners' ROOT.md › Conventions says which way; every unit follows
it.

## Safety & style
- The SDK's libraries (dart:core, dart:io, dart:convert, dart:collection, dart:math); a pub package only from
  `.tak/deps/DEPS.md` plus the ROOT sidecar's `extra_packages` (a std_only run has none). No `dynamic` where a type is
  known, no `!` on a value that may be null (handle it), no `// ignore:` comments to silence the analyzer, no dart:ffi,
  unless the spec asks for it or in the boundary layer's files.
- Errors: exceptions of a class per kind a caller catches (FormatException, ArgumentError, StateError, or the plan's
  own `implements Exception` classes); never catch `Object` without rethrowing or a comment that says why the source
  ignores the failure.

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr bytes, exit codes (`exit(n)`, `exitCode`), error
  messages, files written, numeric results.
- Bytes are `Uint8List`; text encodes with `utf8` (dart:convert), never the platform's. `print` adds a newline: write
  exact output with `stdout.write`.
- int is 64-bit on the VM and wraps silently; mask where the source's width is smaller (`& 0xFFFFFFFF`, `toSigned`).
  `~/` truncates toward zero, `%` is never negative for a positive divisor (`remainder` keeps the dividend's sign).
  `double.toString()` prints the shortest form: format as the source prints.

## Data
- `List`, `Map` (LinkedHashMap: insertion order), `Set`; records and sealed classes with switch patterns; `T?` for
  absence; `final` fields and `const` constructors where values do not change.

## Structure
- One package: pubspec.yaml, the public library `lib/<name>.dart` exporting the API, private parts under `lib/src/`,
  programs under `bin/`. Names keep the source's (the plan's `api` table) in Dart's case: `lowerCamelCase` functions
  and variables, `UpperCamelCase` types, `_name` for what is private to its library.

## Tests
- Test translation writes `test/<name>_test.dart` files of top-level functions `void test<SourceName>()` (or
  `Future<void>` for async code) that import the package as `package:<name>/...` and throw on a failure (`assert(cond,
  'message')`, assertions are on, or a helper that throws `StateError` with both values); top-level
  `setUp()`/`tearDown()` run around each test. No package:test (`test(...)`, `expect` are a pub package's). Keep every
  assertion and expected value. Data files are read by a path from the target root.
