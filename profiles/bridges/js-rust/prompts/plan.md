- Write the Rust types of every value that crosses a module edge in the contracts, once (bridge rules ›
  Generics): which `number`s are integers, which values may be `undefined`/`null`, which unions become enums.
- Say per class whether it becomes a struct, a trait or an enum, and which shared objects really need `Rc`/`Arc`.
