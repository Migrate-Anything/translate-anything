# TypeScript target rulebook

The kit's notes on writing TypeScript code, the same for every source language: a hint for every agent, written by
the kit's authors for the repos they had seen. The bridge notes (`profiles/bridges/<lang>-ts/RULES.md`) add how the
source language maps to TypeScript. Follow them where they fit the code; where the code in front of you needs something
else, do what the code needs and list the note in `hints_ignored` of your result, with why. A public signature,
a set of public names or a ban the run's spec pins wins over every note here and in the bridge notes
(a rule that would change it, such as how errors are returned, gives way). Where two agents could
reasonably translate a construct differently, the planners' ROOT.md › Conventions (an agreement of this run) says
which way; every unit follows it.

## Safety & style
- tsconfig.json has `"strict": true` and `"noEmitOnError": true`; never turn a strict check off, in the config or in a
  file. No `@ts-nocheck`, no `@ts-ignore` (`tak verify` points at both as advice, comments included, and REPORT.md lists
  the ones left). A `@ts-expect-error` needs a
  comment that says why, and is a last resort for one line, never a way to silence a file.
- No `any` in the program's types: use the real type, `unknown` and a narrowing check, or a generic. A value that is
  really dynamic (parsed JSON, a user's callback) is `unknown` at the edge and narrowed where it is used. `as` casts
  only where the code has just checked the shape; never `as any`, never `as unknown as T` to get past an error.
- No `eval`, no `new Function` unless the source does the same thing (the run log counts them).
- The emitted JavaScript is tsc's: no bundler, no `allowJs` / `checkJs: false` to carry `.js` files over, no hand-written
  `.js` next to the `.ts`. Declaration files (`.d.ts`) of the package are emitted by tsc from the code (`declaration`);
  a hand-written `.d.ts` only declares what the code uses from outside (Node's API in a std_only run).
- Third-party packages: only those in `.tak/deps/DEPS.md` plus the ROOT sidecar's `extra_packages`; a std_only run has
  none (empty dependencies and devDependencies, no lockfile, no node_modules/, `"types": []`).
- Third-party libraries of the source are reached only through their facade module (`deps/<name>.ts`).

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr text, exit codes, error messages and their fields, files
  written, numeric results, the order of object keys (it reaches `JSON.stringify` and `for..in`).
- Output must match byte-for-byte. `console.log` adds a newline and formats objects its own way; write strings
  (`process.stdout.write`) when the source writes bytes.
- Keep the source's error types and messages (a class with the same `name`, `code` and fields when callers read them).

## Data
- Module-level state stays module-level only when the source has it there; it is created once per process, in the
  same order as the source. Constants → `const`; fixed tables → a `const` filled once, `as const` or `readonly` types.
- Map iteration is insertion order (as JS objects with string keys): keep the source's insertion order where it reaches
  output.

## Structure
- One npm package at the target root: package.json, tsconfig.json (the program: `rootDir`, `outDir: "dist"`,
  `include`), tsconfig.test.json (extends it; adds the tests, emits nothing itself), sources under the folder ROOT.md
  sets (`src/` unless the spec says else). One source module → one `.ts` file (or a folder with `index.ts`) where the
  plan says.
- Module format: the source's (CommonJS `module.exports = fn` → `export = fn` with `import x = require("./x")`;
  ES modules → `export`/`import`), unless the spec asks for another. `module` and `target` in tsconfig.json follow it.
- Names keep the source's (the plan's `api` table, its `target` column); a public type the source documents gets the
  same name. Exported items have a doc comment.
- Executables: the file the source's `bin` / entry point names, emitted at the same place under dist/; argv, stdin and
  stdout handling must match exactly (differential tests compare them).

## Tests
- Test translation uses `node:test` and `node:assert/strict` only, keeps test names recognisable (one `test("<the
  source's name>", ...)` per source case; a source `describe` stays a `describe`), keeps every assertion and expected
  value, and puts tests in `test/<name>.test.ts`. Tests read data files by a path from the target root
  (`process.cwd()`), not `__dirname`: they run compiled, from `.tak-test/`.
