# C++ target rulebook

The kit's notes on writing C++ (C++17) code, the same for every source language: a hint for every agent. The bridge
notes (composed in the run from the two languages' cards, or `profiles/bridges/<lang>-cpp/RULES.md`) add how the source
language maps to C++ (C++17). Follow them where they fit the code; where the code in front of you needs something else, do
what the code needs and list the note in `hints_ignored` of your result, with why. A public signature, a set of public
names or a ban the run's spec pins wins over every note here and in the bridge notes. Where two agents could
reasonably translate a construct differently, the planners' ROOT.md › Conventions says which way; every unit follows
it.

## Safety & style
- The C++ standard library; a library only from `.tak/deps/DEPS.md` plus the ROOT sidecar's `extra_packages` (a
  std_only run links libstdc++, libc and libm only). The kit compiles and links with the libraries the build files
  name: the ports of a `vcpkg.json` at the root, a pkg-config module of a `pkg_check_modules(...)` or `pkg-config`
  line. RAII for every resource: no raw `new`/`delete` (containers, `std::unique_ptr`), no C casts on pointers, no
  `reinterpret_cast`, no `goto`, unless the spec asks for it or in the boundary layer's files. Compile clean with
  `-Wall -Wextra`.
- Errors: exceptions of a class per kind a caller catches (derived from `std::exception`) or the plan's status codes;
  never `catch (...)` without rethrowing or a comment that says why the source ignores the failure.

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr bytes, exit codes, error messages, files written,
  numeric results.
- Exact integer types (`std::int32_t`, `std::uint64_t`, `std::size_t`) as the source's; unsigned arithmetic wraps,
  signed overflow is undefined. Streams format with the classic locale; write bytes with `write`, not `<<` of chars.

## Data
- `std::vector`, `std::string` (bytes) / `std::string_view`, `std::map` (sorted), `std::unordered_map` (no order:
  sort before output), `std::optional` for absence, `std::variant` for a kind with data.

## Structure
- Sources under `src/` (`.cpp` + `.hpp`), public headers under `include/<lib>/`, everything in the library's
  namespace. Programs: a `.cpp` with `main` per source program. The build file (CMakeLists.txt) is the delivery's.

## Tests
- Test translation writes `tests/test_<name>.cpp` files of free functions `void test_<source name>()` in the global
  namespace, checking with `assert` (a thrown exception fails the test too), run by the kit's runner (one process per
  test): no GoogleTest or Catch2. Shared helpers go in a file of `tests/` that defines no `test_` function. Keep every
  assertion and expected value.
