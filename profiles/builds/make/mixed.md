Linking a ready-made static library into a make build. The target's build makes `{artifact}` with `{build_cmd}`;
the library needs `{link_flags}` on the link line.

- Take the module's old object files (or its old library) out of every list that links them (`OBJS`, `LIBSRCS`, a
  `$(LIB)` rule), and delete the sources, so nothing compiles them again.
- Add `{artifact}` and `{link_flags}` where the old objects were linked: after the objects on the link line of
  each program and library that used the module (`LDLIBS` or `LIBS` when the link rule uses them; else the rule's
  own command). A static library goes after the objects that need it.
- Make the library with one rule (see above: a stamp file or grouped targets) and make every program and library that
  links it depend on `{artifact}`, so `make -j` builds it first and once.
- A `make clean` that removed the old objects keeps working: do not make it delete the target's build folder
  unless the old one deleted what it built.
