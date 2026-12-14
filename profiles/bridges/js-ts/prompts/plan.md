- A JS module's types come from how it is used: write them in the contract (interfaces for the object shapes that cross
  modules, unions for values of several shapes, `this:` types for functions called with a set `this`). The old
  hand-written `.d.ts`, when the source has one, is the first measure of the public types.
- Say in ROOT.md which modules are CommonJS with one exported value (`export =`) and which have named exports; every
  importer uses the matching form.
