- Replace every `throw UnimplementedError()` stub in your files; keep the contract's public signatures; add private
  (`_name`) helpers freely.
- `tak build` must report no error in your files (dart analyze). No `dynamic`, no `!` on a value that may be null, no
  package beyond the SDK (std_only) or DEPS.md.
