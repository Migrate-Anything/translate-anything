#!/usr/bin/env node
// Link local JavaScript packages into the source environment by their declared names.
// Usage: node link_local_packages.js <copy>
//
// Discover named package.json files outside node_modules, including repos without npm workspaces.
// Link each package at the copy's root. Within local package folders, replace installed copies only
// when missing or when a local package depends on that name; preserve unrelated installed packages.
// Print one line per created or changed link.
"use strict";
const fs = require("fs");
const path = require("path");

const root = path.resolve(process.argv[2] || ".");
const DEP_KEYS = ["dependencies", "devDependencies", "peerDependencies", "optionalDependencies"];

function packages(dir, out) {
  let ents;
  try { ents = fs.readdirSync(dir, { withFileTypes: true }); } catch { return out; }
  for (const e of ents) {
    if (e.name === "node_modules" || e.name === ".git" || !e.isDirectory() || e.isSymbolicLink()) continue;
    packages(path.join(dir, e.name), out);
  }
  const f = path.join(dir, "package.json");
  if (fs.existsSync(f)) {
    try {
      const p = JSON.parse(fs.readFileSync(f, "utf8"));
      if (p && typeof p.name === "string" && p.name) out.push({ dir, name: p.name, pkg: p });
    } catch { /* not JSON: not a package */ }
  }
  return out;
}

const depth = (d) => path.relative(root, d).split(path.sep).filter(Boolean).length;
const pkgs = packages(root, []).sort((a, b) => depth(a.dir) - depth(b.dir) || (a.dir < b.dir ? -1 : 1));
const wanted = new Set();
for (const p of pkgs) for (const k of DEP_KEYS) for (const n of Object.keys(p.pkg[k] || {})) wanted.add(n);
const byName = new Map();
for (const p of pkgs) if (!byName.has(p.name)) byName.set(p.name, p.dir);   // two of one name: the outermost

function link(nm, name, dir) {
  const at = path.join(nm, name);
  let st = null;
  try { st = fs.lstatSync(at); } catch { /* nothing there */ }
  if (st && st.isSymbolicLink() && path.resolve(path.dirname(at), fs.readlinkSync(at)) === dir) return;
  if (st && !st.isSymbolicLink() && !wanted.has(name)) return;     // installed, and no package of the repo asks
  if (path.resolve(at) === dir) return;
  fs.mkdirSync(path.dirname(at), { recursive: true });
  if (st) fs.rmSync(at, { recursive: true, force: true });
  fs.symlinkSync(path.relative(path.dirname(at), dir) || ".", at);
  console.log(`${st ? "replaced" : "linked"} ${path.relative(root, at)} -> ${path.relative(root, dir) || "."}`);
}

for (const [name, dir] of byName) {
  link(path.join(root, "node_modules"), name, dir);
  for (const p of pkgs) {                       // a copy npm installed under one of the repo's own packages
    if (p.dir === root || p.dir === dir) continue;
    const nm = path.join(p.dir, "node_modules");
    if (fs.existsSync(path.join(nm, name))) link(nm, name, dir);
  }
}
