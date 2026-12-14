# Ruby target rulebook

The kit's notes on writing Ruby code, the same for every source language: a hint for every agent. The bridge notes
(composed in the run from the two languages' cards, or `profiles/bridges/<lang>-ruby/RULES.md`) add how the source
language maps to Ruby. Follow them where they fit the code; where the code in front of you needs something else, do
what the code needs and list the note in `hints_ignored` of your result, with why. A public signature, a set of public
names or a ban the run's spec pins wins over every note here and in the bridge notes. Where two agents could
reasonably translate a construct differently, the planners' ROOT.md › Conventions says which way; every unit follows
it.

## Safety & style
- Ruby and its default and bundled gems; other gems only from `.tak/deps/DEPS.md` plus the ROOT sidecar's
  `extra_packages` (a std_only run has none). No `eval` of built text, no `send` to reach private methods, no
  monkey-patching of core classes (String, Integer, Hash...), no Fiddle, unless the spec asks for it or in the
  boundary layer's files.
- `# frozen_string_literal: true` at the top of every file; keyword arguments for options.
- Ruby finds a wrong name only when the line runs: the check reads syntax (and warnings) only, so every branch the
  source has needs a test or a difftest case that runs it.
- Errors: a class per kind a caller rescues (a subclass of StandardError, under the gem's module); never `rescue
  Exception`, never swallow an error without a comment that says why the source ignores the same failure.

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr bytes, exit codes (`exit n`), error messages, files
  written, numeric results.
- Bytes are a String in BINARY (`b`, `File.binread`, `$stdout.binmode`); text is UTF-8 and names it
  (`File.read(p, encoding: "UTF-8")`). `puts` adds a newline only when the text has none.
- Integers have no limit and never wrap: where the source's integers wrap, mask the result as its width does.
  Integer division floors (`-7 / 2 == -4`) and `%` takes the divisor's sign: C's and Java's truncate (`a.fdiv(b)`,
  `Integer#truncate`, `a.remainder(b)`).

## Data
- Hashes keep insertion order; Symbols for fixed names; `nil` for absence (only nil and false are falsy).
- Strings are mutable unless frozen: `dup` before changing a string a caller passed in.

## Structure
- A gem layout: `lib/<name>.rb` requires `lib/<name>/*.rb` (`require_relative`), everything inside `module
  <Name>`; programs in `exe/<name>` (a shebang `#!/usr/bin/env ruby`, `require "<name>"`). The Gemfile (and a
  gemspec) are the delivery's. Names keep the source's (the plan's `api` table): `snake_case` methods,
  `CamelCase` classes and modules, `UPPER` constants.

## Tests
- Test translation writes `test/<name>_test.rb` files of minitest classes (`class XTest < Minitest::Test`, `def
  test_<source name>`, setup/teardown), `require "minitest/autorun"` and `require "<gem name>"` (lib/ is on the load
  path); assertions `assert_equal`, `assert_raises`, `assert_nil`. No RSpec (a gem). Keep every assertion and expected
  value; a test never calls `exit`.
