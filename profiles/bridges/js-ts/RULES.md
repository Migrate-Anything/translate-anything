# JavaScript → TypeScript bridge rules

How JS (and the TS a JS repo may already hold) maps to TypeScript. They add to profiles/targets/ts/RULEBOOK.md (do not
repeat its rules).

The source and the target run on the same engine: the same numbers, strings, regexes, `JSON`, `Date` and key order. So
every difference in behaviour is one the translator makes while adding types. The rule of this bridge: **type the
code, do not rewrite it.** Keep each statement's meaning; change a construct only when tsc under `strict` cannot type
it, and then for one that does exactly the same thing.

## Memory & ownership
- Not a question here: the engine owns memory in both. Keep what is shared by reference shared, and what is copied
  copied (`slice()`, spread, `Object.assign`): a copy added "for safety" changes what a caller sees when it mutates.

## Errors
- Keep every `throw` and what it throws: the same class, `message`, `code`, `position` and other fields, set in the
  same order (the order of keys reaches `JSON.stringify` and a test that prints the error).
- An error object built as a plain object (`throw {code: "S0201", ...}`) stays a plain object: give it an interface,
  do not turn it into a class (`instanceof Error`, `stack` and its own keys would change).
- `catch (e)` is `unknown` under strict: narrow it (`e instanceof Error`, a type guard on its fields) before reading
  it; never `catch (e: any)`.

## Numbers & overflow
- `number` stays `number`; `bigint` stays `bigint`. Do not add `Math.trunc`, `| 0`, `Number()` or `parseInt` where the
  source has none: they change NaN, Infinity, -0 and large values.
- `==` and `!=` stay as they are: changing them to `===` changes `null == undefined`, `"1" == 1` and the like. Type
  the operands so tsc accepts it (a union with both), or keep the source's comparison exactly.

## Strings & bytes
- Strings are UTF-16 in both; keep `length`, `charAt`, `charCodeAt`, `codePointAt`, `substring`/`substr`/`slice` as
  written (they differ on negative and swapped arguments).
- Regex literals and `new RegExp(...)` stay as written, with their flags and their `lastIndex` state.

## Collections
- Arrays keep their holes: `new Array(n)`, `arr[i] = x` past the end and `delete arr[i]` make sparse arrays that
  `forEach`/`map` skip; do not replace them with `fill` or `push`.
- Plain objects used as maps keep their key order (integer-like keys first, then insertion order); `Object.keys`,
  `for..in` (which also walks the prototype chain: keep a `hasOwnProperty` check exactly where the source has one)
  and `JSON.stringify` read it. `Object.create(null)` stays (no prototype keys).
- Type a map-like object as `Record<string, T>` or an index signature; `Map` and `Set` stay `Map` and `Set`.

## Generics, templates & macros
- Infer the types from how values are used and tested; write them once in the module that owns them (an interface
  per object shape that crosses a function, a union for a value that is one of several shapes, a discriminated union
  when a field like `type` tells them apart). Generics where the code is generic.
- A value whose shape is only known at run time (parsed JSON, a user's input, a callback's result) is `unknown`,
  narrowed by the checks the code already makes. Add no check the source does not make (it would change behaviour);
  where the source trusts a shape, a narrowing helper with the same trust (a type guard that does no more than the
  source's own test) is fine.
- Functions with properties (a callable that also carries fields: `fn.x = ...`) → a function plus a `namespace` of
  the same name, or an interface with a call signature; keep the properties on the same function object.
- Prototype-based "classes" (`function F() {}; F.prototype.m = ...`) may become `class` only when nothing reads the
  difference: a class's methods are not enumerable, a class cannot be called without `new`, and `this` in a callback
  is not bound. If `for..in`, `Object.keys`, a call without `new` or `F.call(this)` reach them, keep the function and
  type it (an interface for the instance, `this:` parameters).
- `this` in a function that a library calls with a set `this` (an API that does `fn.apply(focus, args)`) is typed
  with a `this:` parameter, never left implicit.
- `arguments` stays when the code counts or forwards the arguments (`arguments.length` tells "not passed" from
  `undefined`); otherwise a rest parameter is the same. Do not add default parameter values the source does not have:
  a default changes what `undefined` and `arguments.length` mean.

## Concurrency
- Promises, `async`/`await` and callbacks stay as they are, with the same order of calls and of awaited steps; do not
  turn a callback API into a Promise one (or back).

## I/O & output format
- Unchanged: `console.log`, `process.stdout.write`, `JSON.stringify` (same replacer and indent) behave the same. Node
  APIs keep the same calls; in a std_only run they are declared by hand (the target rule), with the signatures the code
  uses.

## Globals
- Module-level variables stay module-level, initialised in the same order; a module that reads another's value at
  load time keeps the same import order (a cycle between modules must give the same partly-filled exports).

## Structure
- One JS file → one TS file with the same base name, at the place the plan says (`src/x.js` → `src/x.ts`). A `.ts` file
  the source already has is kept as it is (the analysis gives it role `target`).
- CommonJS (`require`, `module.exports = ...`, `exports.x = ...`) → `import x = require("./x")` and `export =` for a
  module whose export is one value (a function with properties: `export =` of the function merged with a namespace),
  and `export function`/`export const` for named exports; `module.exports = {a, b}` → named exports `a`, `b`. Keep the
  shape a caller sees: `require("./x")` must return the same object (not `{default: ...}`).
- ES modules stay ES modules. Keep `"type"` and the entry points of package.json (`main`, `bin`, `exports`) pointing at
  the emitted files under dist/, with the same names.
- A hand-written `.d.ts` of the source package is replaced by the one tsc emits from the code: the code's exported
  types must say what the old `.d.ts` said (same names, same members), so callers that compiled against it still do.

## Tests
- Tests written with tap, jest, mocha, vitest, ava or `node:test` → `node:test` + `node:assert/strict` (the target
  rule). `t.equal`/`expect(x).toBe(y)` → `assert.equal`; `toEqual`/`t.same`/`t.deepEqual` → `assert.deepEqual`;
  `t.match`, `toMatch` → `assert.match` (a regex) or the same field checks; `t.throws`/`toThrow` → `assert.throws`
  with the same message or class check; `t.plan(n)` → count the asserts and check it at the end. Snapshot tests → the
  snapshot text copied to a fixture and compared.
- Data-driven tests (fixture arrays, a folder of cases) stay data-driven: one `test` per case, every row and expected
  value kept, the fixture files copied into `test/`.
