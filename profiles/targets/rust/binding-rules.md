# Boundary rules: binding

A module whose callers are still in C++ and use its C++ classes or C++ functions (names a linker sees mangled:
`INIReader::Get`) is called through a **facade**: the module's old headers, rewritten with the same classes and
signatures, whose bodies call the Rust crate through a `cxx` bridge. The callers are compiled again, unchanged,
against the facade headers (tak copies them over the old ones) and link the crate's static library. These rules add
to the target rulebook; they replace only its `unsafe` rule, and only inside the layer.

## The crate
- It builds as `rlib` (Rust callers, later) and `staticlib` (the C++ callers now): `crate-type = ["rlib",
  "staticlib"]`.
- `cxx` is a dependency and `cxx-build` a build dependency (allowed besides the dependency rules). `build.rs`
  compiles the bridge and the facade's code into the crate:
  ```rust
  fn main() {
      cxx_build::bridge("src/ffi/mod.rs")
          .file("src/ffi/facade/<name>.cc")      // every facade .cc file
          .include("src/ffi/include")
          .std("c++17")                          // at least the standard the old build compiles the callers with
          .compile("<crate>_facade");
      println!("cargo:rerun-if-changed=src/ffi");
  }
  ```
  rustc puts that native library inside `lib<crate>.a`, so the callers link one file.
- The layer lives in `src/ffi/` of the crate: the bridge (`src/ffi/mod.rs`), the facade headers
  (`src/ffi/include/`), the facade code (`src/ffi/facade/*.cc`). `unsafe` is allowed there and nowhere else; every
  `unsafe` block has a `// SAFETY:` comment. The core stays safe Rust and knows nothing of C++.

## The bridge (`src/ffi/mod.rs`)
- One `#[cxx::bridge(namespace = "<crate>_ffi")]` module. `extern "Rust"`: an opaque type for each C++ class of the
  surface (`type Reader;`, wrapping the core's type) and the functions the facade calls, taking and returning what
  cxx carries (`&str`, `String`, `&[u8]`, `Vec<T>`, numbers, `bool`, `Box<T>`, shared structs).
- A Rust function the old C++ code could fail in returns `Result<T>`: C++ gets a `rust::Error` exception. A panic
  must never cross (cxx aborts the program on one): catch it in Rust and return an error.
- `unsafe extern "C++"` only where Rust must call back into C++ (a callback the caller passed).

## The facade headers (`src/ffi/include/<the old header's path>`)
tak lists the headers to rewrite (the ones that declare a C++ name a caller uses) and copies each over the old one
in every build of the callers. The callers' code does not change, so each facade header must compile for them
exactly as the old one did:
- the same include guard or `#pragma once`, the same `#include`s (callers may rely on `<map>` or `<string>` coming
  with it), the same macros (`API` export macros, constants), the same namespaces;
- the same class names, and every public member function with the same signature: return type, parameter types,
  `const`, `static`, `virtual`, default arguments, `explicit`; the same public typedefs, enums, nested types and
  constants; inline functions and templates the callers instantiate stay as they were when they only use the public
  part;
- the private part is one pointer to the bridge's opaque type, forward-declared in the facade
  (`namespace <crate>_ffi { struct Reader; }` ... `<crate>_ffi::Reader* impl_;`). The facade header never includes
  `rust/cxx.h` or a generated `*.rs.h`: the callers compile it with their own flags and include path;
- special members match the old class: the destructor frees the handle (`rust::Box<...>::from_raw(impl_)`); a copy
  constructor and copy assignment clone through the bridge when the old class could be copied (`= delete` only
  when it could not); move constructor and move assignment take the pointer.

## The facade code (`src/ffi/facade/*.cc`)
- It includes the facade header and the bridge's generated header (`<crate>/src/ffi/mod.rs.h`), and defines every
  member the header declares but does not define: convert the arguments (`std::string` -> `rust::Str`, results
  `rust::String` -> `std::string`, `rust::Vec` -> `std::vector`), call the bridge, give the old result back.
- Errors as the old code gave them: catch `rust::Error` and throw the old exception type, or return the old error
  value; never let a `rust::Error` reach a caller that did not expect one.
- Output (text printed, files written) as the old code did it: the core does it; the facade only forwards.

## Names with C linkage on the same edge
A C function the callers also use (declared `extern "C"`, a C header) crosses as in `profiles/boundaries/c-abi/RULES.md`:
`#[no_mangle] pub unsafe extern "C" fn` in `src/ffi/`, its header kept as it is (no facade).

## When the callers move to Rust
The final wire step drops the layer when nothing outside the migrated code needs it (no kept suite, spec or native
group calls it): the bridge, the facade, the facade's lines of `build.rs` and the `cxx` dependencies go; Rust callers
use the core API directly.

## Not covered (the mixed build tells)
Callers that derive from the module's classes and override their virtual functions, templates the callers
instantiate with their own types when the template uses private state, public data members the callers read or
write directly, operators. When a caller needs one of these, keep the old class shape in the facade as far as the
callers need it and say so in the unit's notes.
