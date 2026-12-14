Linking a ready-made static library into a meson build. The target's build makes `{artifact}` with `{build_cmd}`;
the library needs `{link_flags}` on the link line.

- Take the module's old source files out of the `sources`, `static_library` or `library` lists (and delete them).
- Make the library with one `custom_target` (see above) that lists `{artifact}` in `output:`.
- Give the others a dependency made from it, not a path string:
  `module_dep = declare_dependency(link_with: <custom_target>, link_args: [<the words of {link_flags}>])`; add
  `module_dep` to `dependencies:` of every target that used the old code.
- A `custom_target` output is not a `link_with` library for every meson version: when meson refuses it, link by path
  with `link_args: [<custom_target>.full_path(), ...]` and `link_depends: <custom_target>`.
