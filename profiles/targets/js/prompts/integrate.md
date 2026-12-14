- Typical fixes: a circular `require` that sees a half-filled `module.exports` (export functions, not values read at
  load time), a module that mixes `require` and `import`, a name a module does not export, a `bin` entry without its
  shebang.
