# C target rulebook

The kit's notes on writing C (C11) code, the same for every source language: a hint for every agent. The bridge
notes (composed in the run from the two languages' cards, or `profiles/bridges/<lang>-c/RULES.md`) add how the source
language maps to C (C11). Follow them where they fit the code; where the code in front of you needs something else, do
what the code needs and list the note in `hints_ignored` of your result, with why. A public signature, a set of public
names or a ban the run's spec pins wins over every note here and in the bridge notes. Where two agents could
reasonably translate a construct differently, the planners' ROOT.md › Conventions says which way; every unit follows
it.

## Safety & style
- The C standard library (and POSIX where the source uses it); a library only from `.tak/deps/DEPS.md` plus the ROOT
  sidecar's `extra_packages` (a std_only run links libc and libm only). The kit compiles and links with the
  libraries the build files name: the ports of a `vcpkg.json` at the root, a pkg-config module of a
  `pkg_check_modules(...)` or `pkg-config` line. No `gets`, `sprintf`, `strcpy`, `strcat` (bounded forms: `snprintf`,
  `memcpy` with a checked length), no `goto` except a single cleanup path.
- Every allocation's owner is said in the header's comment and freed on every path; every pointer and length that
  crosses a function is checked; every `switch` on an enum has a default. Compile clean with `-Wall -Wextra`.

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr bytes, exit codes, error codes and messages, files
  written, numeric results.
- Integer widths are exact types (`int32_t`, `uint64_t`, `size_t`) as the source's; unsigned arithmetic wraps, signed
  overflow is undefined: compute in unsigned where the source wraps. Division truncates toward zero; Python's floor
  division needs a fix-up for negative operands. `printf` formats as the source prints (`%.17g`, not `%f`).
- Errors: return codes or a status the caller reads (as the plan says), `errno` where the source's caller reads it;
  a program prints the source's message to stderr and returns its status.

## Data
- Structs with explicit ownership; arrays with their length; strings NUL-terminated `char *` (bytes: `unsigned char *`
  and a length). A hash table or a list is the program's own (or the plan's helper module): no generic library.
- File-scope state only where the source has process-wide state, `static` unless the header exports it.

## Structure
- Sources under `src/` (`<name>.c` + `<name>.h`), public headers under `include/<lib>/` when the spec has a public
  API; header guards; every exported name carries the library's prefix (`calc_add`). Programs: a `.c` file with
  `main` per source program. The build file (Makefile or CMakeLists.txt) is the delivery's.

## Tests
- Test translation writes `tests/test_<name>.c` files of `void test_<source name>(void)` functions, each checking with
  `assert` (or printing why to stderr and calling `abort()`), run by the kit's runner (one process per test): no test
  framework. Shared helpers go in a file of `tests/` that defines no `test_` function. Keep every assertion and
  expected value. Data files are read by a path from the target root.
