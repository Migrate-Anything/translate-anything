Call the target's build tool from one `custom_target` that lists in `output:` every file that one run makes (the
library and the program of one run of the target's build command, say). Meson then runs it once and knows each file; Ninja refuses two
rules that make one file. Every other target that needs one of them takes the `custom_target` object, or one of
its outputs (`ct[0]`), in `depends:`, `link_with:` or its sources: never the file's path as a string, as Ninja then
does not know it must run the command first.

```meson
built = custom_target('x-target',
  output: ['libx.a', 'x'],
  input: target_sources,
  command: [<the words of `{build_cmd}`, its output folder inside meson.current_build_dir()>],
  console: true,
  build_by_default: true)
```

(a wrapper script that runs the command and copies the files to `@OUTDIR@`, as meson wants the outputs in the build
folder). Write what the build makes into the build folder (`meson.current_build_dir()`), never into the sources:
meson builds from a source folder it does not write to. Install with the `install: true` and `install_dir:` (one
entry per output) of the `custom_target`, or `install_data` / `install_symlink`, to the paths the old build used,
from meson's own options (`get_option('libdir')`, `get_option('bindir')`), so `--prefix` and `DESTDIR` still work.
