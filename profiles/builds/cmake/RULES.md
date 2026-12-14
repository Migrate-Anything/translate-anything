A file made by an `add_custom_command` belongs to one target: give it one owner (usually an `add_custom_target`
that names it in `DEPENDS`). Any other target that needs the file must wait for the owner with
`add_dependencies(<other> <owner>)`. Naming the file in another target's `DEPENDS` or `SOURCES` alone does not
make it wait: with the Makefiles generator CMake copies the command's rule into the other target's makefile, so
a parallel build (`make -j`, `cmake --build --parallel`) may run the command twice at once, into the same folder.
A build tool that locks its folder only runs twice; one that does not may write broken files, now and then.

Wrong: the target's build command (`{build_cmd}`) may run twice at once.

```cmake
add_custom_command(OUTPUT ${LIB_A} COMMAND {build_cmd} ...)
add_custom_target(lib_target ALL DEPENDS ${LIB_A})
add_custom_command(OUTPUT ${LIB_SO} COMMAND ${CMAKE_C_COMPILER} -shared ... ${LIB_A} DEPENDS ${LIB_A})
add_custom_target(lib_shared ALL DEPENDS ${LIB_SO})
```

Right: the same, plus

```cmake
add_dependencies(lib_shared lib_target)
```

(`${LIB_A}` may stay in `DEPENDS`: the shared library is then linked again when the static one changes.)
`tak verify deliver` reads the generated makefiles of each build and fails a file two unordered targets build.
