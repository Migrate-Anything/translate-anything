Change the sources of the build, `configure.ac` and `Makefile.am` (and `*.m4`), not what is made from them
(`configure`, `Makefile.in`, `Makefile`): a later `autoreconf` drops changes made there. If the repo itself keeps
`configure` or `Makefile.in` (look in its file list, not in a built folder), make them again with `autoreconf -fi`
after your change and keep them in the repo too, as the clean copy builds from what the repo holds.

Hook the target's build into automake's own targets rather than replacing them: `all-local:` builds it,
`install-exec-local:` (programs and libraries) and `install-data-local:` (data) copy it into
`$(DESTDIR)$(bindir)`, `$(DESTDIR)$(libdir)`... (with `$(MKDIR_P)` and `$(INSTALL_PROGRAM)` / `$(INSTALL_DATA)`),
`uninstall-local:` and `clean-local:` undo them. A file the old build made with libtool (`lib*.la`, `.so` links) must
still be installed under the same names: the install tree is compared.

configure may run in another folder than the sources (`srcdir` is not `.`): read sources through `$(srcdir)` or
`$(abs_srcdir)`, and write what the build makes into the build folder (`$(abs_builddir)`, e.g. the target build
tool's output folder), never into the sources.

The rules you add are make rules: one command that makes several files runs once (grouped targets `&:`, or a stamp
file; see the make rules), and `SUBDIRS` must not build the target from two folders.
