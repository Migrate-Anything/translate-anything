// Loaded before a test file by list.mjs (`node --import list-hook.mjs <file>`): `node:test` becomes a copy whose
// `test`/`it` keep each test's name and options but get an empty body, whose `describe`/`suite` still run their
// body (it declares the tests inside), and whose hooks (before, after, beforeEach, afterEach) do nothing. Node then
// reports every test it would run, by its real name, and runs none. Both ways a compiled test reaches the module are
// covered: `require("node:test")` (tsc's commonjs) and `import ... from "node:test"` (an ES module).
// Needs module.registerHooks (Node 22.15, 23.5 and later). The kit's tool: never part of a translation.

import { registerHooks } from "node:module";

const real = process.getBuiltinModule("node:test");
const NAMES = Object.keys(real).filter((k) => /^[A-Za-z_$][\w$]*$/.test(k) && k !== "default");
const URL_CJS = "tak-list:node-test.cjs";
const URL_ESM = "tak-list:node-test.mjs";

const BODY = `
const real = process.getBuiltinModule("node:test");
const empty = (f) => {
  const g = function () {};
  Object.defineProperty(g, "name", { value: f.name });
  return g;
};
const wrap = (fn, keepBody) => {
  const w = function (...args) {
    if (!keepBody) {
      const i = args.findLastIndex((x) => typeof x === "function");
      if (i >= 0) args[i] = empty(args[i]);
    }
    return fn.apply(this, args);
  };
  for (const k of ["skip", "todo", "only"]) if (typeof fn[k] === "function") w[k] = wrap(fn[k], keepBody);
  return w;
};
const t = wrap(real.test, false);
const d = wrap(real.describe, true);
const m = Object.assign(t, real, { test: t, it: t, describe: d, suite: d,
  before() {}, after() {}, beforeEach() {}, afterEach() {} });
`;

registerHooks({
  resolve(specifier, context, next) {
    if (specifier !== "node:test") return next(specifier, context);
    const esm = (context.conditions || []).includes("import");
    return { url: esm ? URL_ESM : URL_CJS, format: esm ? "module" : "commonjs", shortCircuit: true };
  },
  load(url, context, next) {
    if (url === URL_CJS) return { format: "commonjs", source: `${BODY}\nmodule.exports = m;\n`, shortCircuit: true };
    if (url === URL_ESM) {
      const named = NAMES.map((n) => `export const ${n} = m.${n};`).join("\n");
      return { format: "module", source: `${BODY}\nexport default m;\n${named}\n`, shortCircuit: true };
    }
    return next(url, context);
  },
});
