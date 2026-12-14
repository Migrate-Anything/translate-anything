Linking a ready-made static library into a CMake build. The target's build makes `{artifact}` with `{build_cmd}`;
the library needs `{link_flags}` on the link line.

- Take the module's old source files out of the `add_library` / `add_executable` lists (and delete them).
- Make the library with one `add_custom_command(OUTPUT {artifact} COMMAND {build_cmd} ...)` owned by one
  `add_custom_target(... DEPENDS {artifact})`.
- Make it a target the others can link: `add_library(<module> STATIC IMPORTED GLOBAL)`, then
  `set_target_properties(<module> PROPERTIES IMPORTED_LOCATION {artifact})` and
  `add_dependencies(<module> <the custom target>)`.
- Link it where the old library or objects were linked: `target_link_libraries(<user> PRIVATE <module> {link_flags})`
  (or `PUBLIC` when the old library was `PUBLIC`), so the flags come with the library's users too.
- Keep the old target's name, so `install(TARGETS ...)` and `find_package` files still work.
