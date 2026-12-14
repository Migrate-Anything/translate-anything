- Typical fixes: a file `src/root.zig` does not import or re-export, a name not `pub` that another file uses, an
  import cycle that makes a type depend on itself, a build.zig that does not name the library module as the tests
  import it.
