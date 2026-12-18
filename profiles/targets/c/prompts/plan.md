- The target is one C library and its programs: `src/<name>.c` + `<name>.h` per module (public headers under
  `include/<lib>/` when the spec has a public API); a node's `target_module` is a `.c` file and its header.
- Contracts are C headers: every exported function's prototype, structs with their fields, enums with their
  values, macros the callers use; ownership of every pointer said in a comment. Name every item as the plan's `api`
  table says, with the library's prefix.
- ROOT: put the build file (Makefile or CMakeLists.txt: no library but libm in a std_only run), `vcpkg.json` when the
  run chose vcpkg ports (one entry of `"dependencies"` each: the kit's build installs these; a library of the machine
  is a `pkg-config --cflags --libs <module>` of the build file) and `.gitignore` in integration_files.
