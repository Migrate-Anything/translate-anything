# Rust target rulebook

The kit's notes on writing Rust code, the same for every source language: a hint for every agent, written by
the kit's authors for the repos they had seen. The bridge notes (`profiles/bridges/<lang>-rust/RULES.md`) add how the
source language maps to Rust. Follow them where they fit the code; where the code in front of you needs something
else, do what the code needs and list the note in `hints_ignored` of your result, with why. A public signature,
a set of public names or a ban the run's spec pins wins over every note here and in the bridge notes
(a rule that would change it, such as how errors are returned, gives way). Where two agents could
reasonably translate a construct differently, the planners' ROOT.md › Conventions (an agreement of this run) says
which way; every unit follows it.

## Safety & style
- 100% safe Rust: no `unsafe` blocks, `unsafe fn`, or `unsafe impl` (`tak verify` points at each as advice and
  REPORT.md lists the ones left), except in the
  paths your brief lists as allowing forbidden patterns (a run setting, e.g. `src/ffi/**` for a C-ABI layer).
  There: keep the layer thin (convert raw pointers to safe types at the edge, then call safe code), give every
  `unsafe` block a `// SAFETY:` comment, and never let a panic cross an `extern "C"` function.
- Edition 2021, `cargo fmt` style, no `#![allow(warnings)]`. Warnings are acceptable, errors are not.
- External crates: only those in `.tak/deps/DEPS.md` (from the dependency phase) plus the ROOT
  sidecar's `extra_packages` (e.g. `thiserror`, `bitflags`); none at all in a std_only run. `tak verify` fails a
  unit that adds another.
- Third-party libraries and packages of the source are reached only through their facade module
  (`deps.<name>`); never use a facade-only crate outside its facade.

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr text, exit codes, error messages, files
  written, numeric results.
- Output formatting must match byte-for-byte (`format!` with explicit widths and precision). A format Rust
  does not have needs a helper: put it in the shared utility module named in ROOT.md.

## Data
- Global mutable state → a context struct passed explicitly; if the public API relies on globals,
  use `std::sync::OnceLock`/`Mutex` in one clearly named module. True constants → `const`/`static`.

## Structure
- One source module → one Rust module (dir with `mod.rs` or a file), located where the plan says.
- Executables and entry points → `[[bin]]` targets with the same name as the source's; argv/stdin/stdout
  handling must match exactly (differential tests compare them).

## Tests
- Test translation keeps test names recognisable (`test_foo` → `fn test_foo()`), one `#[test] fn` per source case,
  keeps every assertion and expected value, and uses `tests/<name>.rs` for tests through the public API and
  `#[cfg(test)] mod tests` for internal ones.
