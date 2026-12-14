Linking a ready-made static library into an autotools build. The target's build makes `{artifact}` with
`{build_cmd}`; the library needs `{link_flags}` on the link line.

- In `Makefile.am`, take the module's old sources out of `*_SOURCES`, and delete them. Change `Makefile.am`
  and `configure.ac`, not `Makefile.in` or `configure` (see above).
- Build the library in `all-local:` with one rule (a stamp file), in the build folder (`$(abs_builddir)`).
- Link it where the old sources were: `<prog>_LDADD` or `<lib>_LIBADD` get `{artifact}` and `{link_flags}`, and the
  target gets the stamp in `<prog>_DEPENDENCIES`, so a parallel `make -j` builds the library first and once. When
  the library's place is only known at configure time, put it in `configure.ac` with `AC_SUBST` and use the variable.
