# Mixed build: c-abi, Rust target

Goal: the old build of the whole repo still works, with this module's old C code replaced by its Rust crate.

1. In the mixed tree (a fresh copy of the source with the earlier modules' patches already applied), delete the
   module's C source files from the build (the repo's build system's section below says where the lists are), and
   delete the files, so nothing can still compile them. Keep the headers callers include (`keep_globs`).
2. Build the module's crate as a static library (`cargo build --release -p <crate>` in the target repo; the
   artifact is `$TAK_TARGET_DIR/release/lib<crate>.a`) and link it where the old object files or library were
   linked: add it to the link line of every program and library that used the module, with the system libraries a
   Rust staticlib needs (`-lpthread -ldl -lm` on Linux).
3. The old build command must succeed unchanged otherwise, and its programs and tests must run.
4. Settings chosen when the old code was built (`-D` macros: the plan lists them in the module's api): the Rust
   library is built once, so a flag on a C program's compile line no longer reaches the code. Make the kept header
   forward them (one way, when the layer has an options form): it declares the options struct, fills it from the macros with the old defaults, and maps each
   entry point to its `_with_options` export (`#define lib_parse(f, h) lib_parse_with_options(f, h,
   &(struct lib_options)LIB_OPTIONS_FROM_MACROS)`), so every program compiled with `-DX=...` passes X at run time.
5. A grammar file of the module (a bison `.y`, a re2c `.re` or `.l`; the brief lists them) is gone with its C
   code: also remove its bison or re2c rule from the old build, and the generated `.c` or `.h` it made.
Keep the patch small: only the build files, the kept headers' forwarding and the deleted sources change.
