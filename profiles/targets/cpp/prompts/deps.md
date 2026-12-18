- A target package is a C++ library, named one of two ways. A vcpkg port (`{"name": "zlib", "version": "1.3"}`)
  is an entry of `"dependencies"` in a `vcpkg.json` at the root (`"zlib"`): the kit installs the ports it names
  with vcpkg, built from source the first time, and gives their flags to `c++`; the version is the one vcpkg
  installs (the fetch prints it). A library this machine already has is named by its pkg-config module
  (`pkg-config --modversion <module>` says whether it is there), in the build file (`pkg_check_modules(DEPS REQUIRED
  <module>)` in CMakeLists.txt, `pkg-config --cflags --libs <module>` in a Makefile): the kit asks pkg-config for its
  flags. No build tool runs: the kit compiles and links with `c++` and those flags. The spike is that
  `vcpkg.json` (or build file) and a `src/main.cpp` with `main`. None in a std_only run: the standard library only.
