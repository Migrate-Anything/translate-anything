- The target is one C++ library and its programs: `src/<name>.cpp` + `<name>.hpp` per module (public headers
  under `include/<lib>/`), everything in the library's namespace; a node's `target_module` is a `.cpp` file and its
  header.
- Contracts are C++ headers: classes with every member's signature, free functions, enums, constants with their
  values, the exceptions each function throws. Name every item as the plan's `api` table says.
- ROOT: put CMakeLists.txt (no library in a std_only run), `vcpkg.json` when the run chose vcpkg ports (one entry of
  `"dependencies"` each: the kit's build installs these; a library of the machine is a `pkg_check_modules(...)` line
  of CMakeLists.txt) and `.gitignore` in integration_files.
