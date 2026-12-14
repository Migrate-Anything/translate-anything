# JavaScript / TypeScript: what is hard, whatever the target

- Values have no fixed type at run time: a function may take a string or an object, return `undefined` on one
  path and a number on another. TypeScript types help but are erased and can lie (`any`, `as`, `!`).
- `undefined` and `null` are different, and both differ from a missing key; `==` converts types, `||` treats
  `0`, `""` and `NaN` as missing (`??` does not).
- All numbers are 64-bit floats (`BigInt` aside): integer maths is exact only up to 2^53, `/` never truncates,
  bit operators work on 32-bit integers, `Number.toString()` has its own shortest-form rules.
- Strings are UTF-16: `.length`, indexes and `slice` count code units, not bytes or characters.
- Objects are open maps with prototype chains; keys keep insertion order (integer-like keys first).
- Regexes have JS syntax and flags (`g` with `lastIndex` state, `y`, `u`, named groups, lookbehind).
- Async code (`Promise`, `async`/`await`, callbacks, event emitters) runs on one thread; order of output can
  depend on the event loop.
- Modules: CommonJS (`require`, `module.exports`) and ES modules (`import`/`export`) mix; a module runs once and
  its top-level state is shared by every importer.
