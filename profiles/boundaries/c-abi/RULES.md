# Boundary rules: c-abi (the generic half)

A module whose callers are still in C (or another language with a C FFI) is called through C symbols. The target
package keeps a safe core and adds a thin export layer, so the old build links the target's static library in place
of the old code. How a target builds and writes that layer is in its own card (its out face `c-abi`,
`[[target.out_faces]]` of its target.toml, and the rules file that names); this file is only what holds for every target.

- Every name in the edge's surface is exported with the same C name and signature. The header the callers include
  stays as it is: the layer must match it exactly (sizes, field order, calling convention, the values of constants
  and enums).
- A failure of the target's own kind (a panic, an exception) must never cross the C boundary: catch it at the edge
  and return the C error value the old code returned.
- Memory the C side frees with the module's own free functions is allocated by the layer with a matching allocator;
  memory the C side frees with `free()` comes from the C library's `malloc`.
- C code reads some structs straight from memory, at byte offsets its header fixed: the target type has the SAME
  type name, field names, order, sizes and alignment. The plan lists these types (from the old build's debug info).
- Settings the C code chose when it was built (`-D` macros the tests vary) can cross as a runtime options struct: for
  example the layer also exports a form of each entry point that takes it.
- A target with no out face `c-abi` has no notes of this card: the boundary-designer finds that target's own way to
  export C names, or runs a program of the target (the process way of its brief); a hint of the kit, not a stop.
