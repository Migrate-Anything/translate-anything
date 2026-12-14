- Replace every `throw null` stub in your files; keep the contract's public and protected signatures; add private
  or package-private helpers freely.
- `tak build` must report no error in your files (javac). No raw types, no `@SuppressWarnings` to hide one, no
  classes beyond the JDK (std_only) or DEPS.md.
