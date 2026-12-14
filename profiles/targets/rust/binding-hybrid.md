# Mixed build: binding

Goal: the old build of the whole repo still works, with this module's old C++ code replaced by its Rust crate, and
the callers in C++ compiled unchanged against the crate's facade headers.

1. In the mixed tree (a fresh copy of the source with the earlier modules' patches already applied), delete the
   module's C++ source files (`.cpp`, `.cc`, ...) from the build: remove them from the Makefile / CMakeLists /
   meson.build lists, and delete the files. Keep its headers.
2. Do not edit the headers tak lists as facade headers: before every build of the callers tak copies the crate's
   facade header (`<crate>/src/ffi/include/<path>`) over `<path>`. The other headers stay as they are.
3. Build the module's crate as a static library (`cargo build --release -p <crate>` in the target repo; the artifact
   is `$TAK_TARGET_DIR/release/lib<crate>.a`; `cxx-build` compiles the facade's C++ with `$CXX`, so set it to the
   compiler the old build uses) and link it where the old object files or library were linked: add it to the link
   line of every program and library that used the module, with the C++ standard library and the system libraries a
   Rust staticlib needs (`-lstdc++` when the link driver is `cc`, and `-lpthread -ldl -lm` on Linux).
4. Build the callers with the old flags (the old `-std`, defines and include paths): they must compile against the
   facade headers as they are.
5. A link error naming a member or a function of the module (`undefined reference to 'Reader::Get(...)'`), or a
   compile error that a class has no such member: the patch is right, the crate lacks it. Finish the patch; tak
   sends the error to the unit that owns the export layer.
Keep the patch small: only the build files and the deleted sources change.
