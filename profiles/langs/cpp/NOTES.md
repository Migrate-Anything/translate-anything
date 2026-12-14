# C++: what is hard, whatever the target

- Object lifetimes are implicit: RAII destructors run at scope end, copies and moves are silent (copy
  constructors, `operator=`), and a reference or iterator can outlive what it points to.
- Overloads, default arguments, implicit conversions and templates make the same name mean many functions;
  which one runs is decided at compile time from the argument types.
- Inheritance with virtual methods, multiple inheritance, `protected` access, friends.
- Exceptions can come from any call (including `new` and the standard library); `noexcept` is a promise.
- Undefined behaviour (signed overflow, out-of-bounds, use after free) is often what the tests rely on by
  accident: note it, do not copy it.
- The preprocessor: `#ifdef` platform switches, macros that generate code, headers included many times.
- Output through `printf` or `iostream` (`std::setprecision`, `std::fixed`, locale) must match byte for byte.
