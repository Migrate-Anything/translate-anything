- Replace every `__builtin_trap()` stub in your files; keep the header's prototypes; add `static` helpers freely.
- `tak build` must report no error in your files. Free what you allocate on every path; no unbounded string
  functions; no library beyond libc/libm (std_only) or DEPS.md.
