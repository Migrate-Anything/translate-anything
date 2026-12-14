- Replace every `@panic("")` stub in your files; keep the contract's pub signatures; add private helpers freely.
- `tak build` must report no error in your files. Free what you allocate (`defer`), no `undefined` read, no library
  beyond the standard library (std_only) or DEPS.md.
