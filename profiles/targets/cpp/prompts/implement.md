- Replace every `__builtin_trap()` stub in your files; keep the header's signatures; add private members and
  helpers in an unnamed namespace freely.
- `tak build` must report no error in your files. RAII, no raw `new`/`delete`, no library beyond the standard
  library (std_only) or DEPS.md.
