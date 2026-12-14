# JavaScript target rulebook

The kit's notes on writing JavaScript for Node, the same for every source language: a hint for every agent. The
bridge notes (composed in the run from the two languages' cards, or `profiles/bridges/<lang>-js/RULES.md`) add how
the source language maps to JavaScript. Follow them where they fit the code; where the code in front of you needs
something else, do what the code needs and list the note in `hints_ignored` of your result, with why. A public
signature, a set of public names or a ban the run's spec pins wins over every note here and in the bridge notes.
Where two agents could reasonably translate a construct differently, the planners' ROOT.md › Conventions says which
way; every unit follows it.

## Safety & style
- Node's own modules (`node:fs`, `node:path`...) and packages in `.tak/deps/DEPS.md` plus the ROOT sidecar's
  `extra_packages`; a std_only run has no package at all. No `eval`, `new Function`, `with`, no native addons, unless
  the spec asks for it or in the boundary layer's files.
- One module system for the package, as ROOT.md says: CommonJS (`require`, `module.exports`) or ES modules
  (`"type": "module"`, `import`/`export`); `"use strict"` semantics either way.
- JSDoc on every public function (its parameter and return types): nothing else checks them. Node finds a wrong name
  only when the line runs: the check reads syntax only, so every branch needs a test or a difftest case.
- Errors: `Error` subclasses with a `name` (and a `code` where callers tell kinds apart); a rejected promise for async
  code; never swallow an error without a comment that says why the source ignores the same failure.

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr bytes, exit codes (`process.exitCode`), error messages,
  files written, numeric results.
- Bytes are `Buffer`/`Uint8Array`; text names its encoding (`"utf8"`); `console.log` formats objects for a human:
  write exact output with `process.stdout.write`. Set `process.exitCode` and let pending writes finish rather than
  `process.exit()` mid-write.
- Numbers are doubles: integers are exact only to 2^53 (use `BigInt` where the source's 64-bit values go past it);
  bit operators work on 32-bit signed integers (`>>> 0` for unsigned). Integer division truncates with
  `Math.trunc(a / b)`. `==` converts types: use `===`.

## Data
- `Map`/`Set` for keyed data (insertion order, any key); plain objects order integer-like keys first. `Array.sort`
  compares as strings unless given a comparator.
- `undefined` for absence unless the source distinguishes two kinds of absence (then `null` too, documented).

## Structure
- One npm package at the target root: `package.json` (`main`/`exports`, `bin` for programs), code under `src/` (or
  `lib/`), tests under `test/`. Programs: a file with a shebang `#!/usr/bin/env node` named in `bin`.

## Tests
- Test translation writes `test/<name>.test.js` files with `node:test` (`test`, `describe`/`it`) and
  `node:assert/strict`, run by `node --test`: no Jest, Mocha or Vitest (packages). Keep every assertion and expected
  value; a test never calls `process.exit`. Data files are read by a path from the target root (or `__dirname`).
