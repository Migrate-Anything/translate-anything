// The items TypeScript code defines, as the TypeScript compiler's own parser reads them (tak/testing/target/symbols.py, reader
// tak_json): every .ts/.mts/.cts/.tsx file under the folder given (test files and .d.ts too; node_modules, folders
// starting with . and the -skip folders left out), one JSON object on stdout:
//
//   {"files": [files read], "items": [{name, kind, parent, file, line, col, end_line, end_col}]}
//
// A file that does not parse is not in "files" (tak reads the profile's regexes for it). Syntax only: no program, no
// type check, so a type error does not stop it. The compiler is the `tsc` on PATH (its lib/typescript.js), else the
// target's own `typescript` package. Function bodies are not read: a function declared inside one is no item (as
// rustdoc and go/ast give none).
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const require = createRequire(import.meta.url);

function loadTs() {
  const tries = [];
  try {
    const tsc = execFileSync("sh", ["-c", "command -v tsc"], { encoding: "utf8" }).trim();
    if (tsc) tries.push(path.join(path.dirname(fs.realpathSync(tsc)), "..", "lib", "typescript.js"));
  } catch {}
  try {
    tries.push(require.resolve("typescript", { paths: [process.cwd()] }));
  } catch {}
  for (const t of tries) {
    if (fs.existsSync(t)) return require(t);
  }
  process.stderr.write("no TypeScript compiler: no `tsc` on PATH and no `typescript` package\n");
  process.exit(3);
}

const ts = loadTs();
const args = process.argv.slice(2);
const skip = new Set(["node_modules"]);
let root = ".";
for (let i = 0; i < args.length; i++) {
  if (args[i] === "-skip") {
    for (const s of (args[++i] || "").split(",")) if (s) skip.add(s);
  } else root = args[i];
}
const EXTS = [".ts", ".mts", ".cts", ".tsx"];

const out = { files: [], items: [] };

function walk(dir, rel) {
  let ents;
  try {
    ents = fs.readdirSync(dir, { withFileTypes: true });
  } catch {
    return;
  }
  ents.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
  for (const e of ents) {
    const p = path.join(dir, e.name);
    const r = rel ? `${rel}/${e.name}` : e.name;
    if (e.isDirectory()) {
      if (!skip.has(e.name) && !e.name.startsWith(".")) walk(p, r);
    } else if (e.isFile() && EXTS.some((x) => e.name.endsWith(x))) {
      read(p, r);
    }
  }
}

const K = ts.SyntaxKind;

function isFn(init) {
  while (init && (init.kind === K.ParenthesizedExpression || init.kind === K.AsExpression
                  || init.kind === K.SatisfiesExpression || init.kind === K.TypeAssertionExpression)) {
    init = init.expression;
  }
  return init && (init.kind === K.ArrowFunction || init.kind === K.FunctionExpression) ? init : null;
}

function nameOf(n) {
  const nm = n.name;
  if (!nm) return "";
  if (nm.kind === K.Identifier || nm.kind === K.PrivateIdentifier) return nm.text.replace(/^#/, "");
  if (nm.kind === K.StringLiteral || nm.kind === K.NumericLiteral) return /^[A-Za-z_$][\w$]*$/.test(nm.text) ? nm.text : "";
  return "";
}

function read(p, rel) {
  let text;
  try {
    text = fs.readFileSync(p, "utf8");
  } catch {
    return;
  }
  const kind = rel.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const sf = ts.createSourceFile(rel, text, ts.ScriptTarget.Latest, true, kind);
  if (sf.parseDiagnostics && sf.parseDiagnostics.length) return;
  out.files.push(rel);
  const add = (name, k, parent, node) => {
    if (!name) return;
    const a = sf.getLineAndCharacterOfPosition(node.getStart(sf));
    const b = sf.getLineAndCharacterOfPosition(node.end);
    out.items.push({ name, kind: k, parent, file: rel, line: a.line + 1, col: a.character + 1,
                     end_line: b.line + 1, end_col: b.character + 1 });
  };
  const members = (owner, list) => {
    for (const m of list || []) {
      switch (m.kind) {
        case K.MethodDeclaration: case K.MethodSignature: case K.GetAccessor: case K.SetAccessor:
          add(nameOf(m), "fn", owner, m); break;
        case K.Constructor: case K.ConstructSignature:
          add("constructor", "fn", owner, m);
          for (const prm of m.parameters || []) {           // `constructor(private x: T)`: a field of the class
            if (prm.modifiers && prm.modifiers.length && prm.name.kind === K.Identifier) add(prm.name.text, "field", owner, prm);
          }
          break;
        case K.PropertyDeclaration: case K.PropertySignature:
          add(nameOf(m), isFn(m.initializer) ? "fn" : "field", owner, m); break;
        case K.PropertyAssignment:
          add(nameOf(m), isFn(m.initializer) ? "fn" : "field", owner, m); break;
        case K.ShorthandPropertyAssignment:
          add(m.name.text, "field", owner, m); break;
        case K.EnumMember:
          add(nameOf(m), "variant", owner, m); break;
      }
    }
  };
  const binding = (b, k, parent, node) => {
    if (b.kind === K.Identifier) return add(b.text, k, parent, node);
    for (const el of b.elements || []) if (el.kind === K.BindingElement) binding(el.name, k, parent, el);
  };
  const stmts = (list, parent) => {
    for (const s of list || []) {
      switch (s.kind) {
        case K.FunctionDeclaration:
          add(nameOf(s), "fn", parent, s); break;
        case K.ClassDeclaration: case K.InterfaceDeclaration: {
          const n = nameOf(s);
          add(n, "type", parent, s);
          members(n, s.members);
          break;
        }
        case K.TypeAliasDeclaration:
          add(nameOf(s), "type", parent, s);
          if (s.type && s.type.kind === K.TypeLiteral) members(nameOf(s), s.type.members);
          break;
        case K.EnumDeclaration:
          add(nameOf(s), "type", parent, s);
          members(nameOf(s), s.members);
          break;
        case K.ModuleDeclaration: {
          // `namespace N { .. }` (N.f: parent N); `declare module "x" { .. }` (a string name: no item, its items
          // have no parent); `namespace A.B { .. }`: the body of the last name
          let m = s, n = s.name.kind === K.Identifier ? s.name.text : "";
          if (n) add(n, "module", parent, s);
          while (m.body && m.body.kind === K.ModuleDeclaration) {
            m = m.body;
            n = m.name.text;
            add(n, "module", parent, m);
          }
          if (m.body && m.body.kind === K.ModuleBlock) stmts(m.body.statements, n || parent);
          break;
        }
        case K.VariableStatement: {
          const flags = s.declarationList.flags;
          const k = flags & ts.NodeFlags.Const ? "const" : "var";
          for (const d of s.declarationList.declarations) {
            if (d.name.kind !== K.Identifier) { binding(d.name, k, parent, d); continue; }
            let init = d.initializer;
            while (init && (init.kind === K.ParenthesizedExpression || init.kind === K.AsExpression
                            || init.kind === K.SatisfiesExpression)) init = init.expression;
            if (isFn(d.initializer)) add(d.name.text, "fn", parent, d);
            else if (init && init.kind === K.ClassExpression) { add(d.name.text, "type", parent, d); members(d.name.text, init.members); }
            else {
              add(d.name.text, k, parent, d);
              // `const api = { parse() {..}, x: 1 }`: its members, by the variable
              if (init && init.kind === K.ObjectLiteralExpression) members(d.name.text, init.properties);
            }
          }
          break;
        }
        case K.ExportAssignment:                          // `export default class {..}` has no name: nothing
          break;
      }
    }
  };
  stmts(sf.statements, "");
}

walk(path.resolve(root), "");
out.files.sort();
process.stdout.write(JSON.stringify(out) + "\n");
