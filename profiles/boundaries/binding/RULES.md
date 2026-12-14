# Boundary rules: binding (the generic half)

A module whose callers are still in C++ and use its C++ classes or C++ functions (names a linker sees mangled:
`INIReader::Get`) is called through a **facade**: the module's old headers, rewritten with the same classes and
signatures, whose bodies call the target's code. The callers are compiled again, unchanged, against the facade
headers (tak copies them over the old ones) and link the target's library. How a target builds the facade and its
bridge is in the target's own out face `binding` (`[[target.out_faces]]` of its target.toml, and the rules file that
names); this file is only what holds for every target.

- Each facade header compiles for the callers exactly as the old one did: the same include guard, `#include`s,
  macros and namespaces; the same class names and every public member with the same signature (`const`, `static`,
  `virtual`, default arguments); the same public typedefs, enums and constants. Its private part is a handle to the
  target's object, and it never includes a header of the target's bridge tool: the callers compile it with their own
  flags and include path.
- Special members match the old class: the destructor frees the handle; copy and move as the old class allowed.
- Errors as the old code gave them: the facade turns the target's error into the old exception type or error value.
- Output (text printed, files written) is the target code's work; the facade only converts and forwards.
- C names on the same edge (declared `extern "C"`) cross as in `profiles/boundaries/c-abi/RULES.md`.
- When nothing outside the migrated code calls the module any more, the final wire step drops the facade and its
  build lines.

Not covered (the mixed build tells): callers that derive from the module's classes and override virtual functions,
templates instantiated with the callers' types that use private state, public data members read directly, operators.
