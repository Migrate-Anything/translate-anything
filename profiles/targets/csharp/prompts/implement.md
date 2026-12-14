- Replace every `throw new NotImplementedException()` stub in your files; keep the contract's public signatures; add
  private members freely.
- `tak build` must report no error in your files (dotnet build). No `!` to silence a null warning, no `#pragma warning
  disable`, no package beyond the base class library (std_only) or DEPS.md.
