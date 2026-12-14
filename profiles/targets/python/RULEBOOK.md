# Python target rulebook

The kit's notes on writing Python 3 code, the same for every source language: a hint for every agent. The bridge
notes (composed in the run from the two languages' cards, or `profiles/bridges/<lang>-python/RULES.md`) add how the
source language maps to Python. Follow them where they fit the code; where the code in front of you needs something
else, do what the code needs and list the note in `hints_ignored` of your result, with why. A public signature, a
set of public names or a ban the run's spec pins wins over every note here and in the bridge notes. Where two agents
could reasonably translate a construct differently, the planners' ROOT.md › Conventions says which way; every unit
follows it.

## Safety & style
- The standard library only unless `.tak/deps/DEPS.md` or the ROOT sidecar's `extra_packages` name a package; a
  std_only run has none. No `eval`/`exec` of built text, no `from x import *`, no bare `except:`, no `ctypes`, unless
  the spec asks for it or in the boundary layer's files.
- Type hints on every public function and class (checked by nobody at run time, read by the next agent and the
  reviewer); dataclasses or plain classes for records.
- Python finds a wrong name only when the line runs: the check reads syntax only, so every branch the source has
  needs a test or a difftest case that runs it.

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr bytes, exit codes (`sys.exit(n)`), error messages, files
  written, numeric results.
- Bytes stay bytes (`bytes`, `sys.stdout.buffer`, files opened `"rb"`/`"wb"`); text files name their encoding
  (`encoding="utf-8"`), never the platform default; `print` adds `\n` and may be buffered: flush before an exit that
  skips cleanup (`os._exit`).
- Integers have no limit and never wrap: where the source's integers wrap (C, Java, Go), mask the result
  (`& 0xFFFFFFFF`, then the sign) as the source's width does. `//` floors toward minus infinity and `%` takes the
  divisor's sign: C's and Java's division truncates toward zero (`int(a / b)` is wrong for big values: use
  `-(-a // b)` forms). Floats print with `repr` (shortest round-trip), not C's `%g`.

## Data
- A dict keeps insertion order; a set has none: sort a set before its order reaches output. Mutable defaults
  (`def f(x=[])`) are shared between calls: use `None`.
- Module-level state only where the source has process-wide state, set when the module is imported.

## Structure
- One package (a folder with `__init__.py`) at the target root or under `src/`, named as the spec says; modules split
  by role; `_name` for what is private. Programs: a module with `def main(argv=None) -> int` and
  `if __name__ == "__main__": sys.exit(main())`, or the package's `__main__.py`.
- `pyproject.toml` describes the package (name, version, `[project.scripts]` for the programs); it is the delivery's.

## Tests
- Test translation writes `tests/test_<name>.py` files the kit's runner runs: unittest classes (`class
  XTest(unittest.TestCase)`, `def test_<source name>(self)`, setUp/tearDown) or plain `def test_<source name>():`
  functions with `assert` (pytest is a package: the runner is unittest-based). Keep every assertion and expected
  value; a test never calls `sys.exit`. Data files are read by a path from the target root.
