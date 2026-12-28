# Adding Languages, Targets & Contributing

No code inside `tak/` hardcodes language-specific logic. Every language, target, bridge, boundary, build system, grammar generator, and agent harness is defined declaratively under `profiles/`.

---

## Adding a Source Language

1. **Create the language profile:**
   ```bash
   cp -r profiles/langs/_template profiles/langs/<lang>
   ```
   Fill in `lang.toml` (every field is documented in `tak/profiles/pairs.py`), `syntax.scm`, and an optional `NOTES.md` covering language-specific pitfalls.
   - Code parsing uses `tree-sitter` (`tak/core/syntax.py`) with the grammar named under `[syntax]` and queries in `syntax.scm` using TAK's standard captures: `@import.name`, `@decl.symbol`, `@decl.type`, `@package`, `@test.name`, `@item.fn` (with `@body`), and `@main`.
   - Configure import classification in `lang.toml`: `import_local`, `local_names_from`, `stdlib`/`stdlib_regex`, `package_regex`, `manifest_deps` (and `c_include` for C-like headers).
   - Note that `env_setup`, `probe_run`, and `dependents` use Python `str.format` templates (avoid unescaped braces).
   - List grammar generators in `source.embedded` (backed by cards in `profiles/grammars/`) and native compilation rules in `native_build` for code that stays in the source language.

2. **Fill the `[semantics]` card:**
   - Describe how the language behaves under each bridge heading in `lang.toml`.
   - With `[semantics]` cards on both sides, TAK's `bridge-writer` automatically composes a pair bridge into `.tak/rules/bridges/` (checked by `tak verify bridge`).
   - For high-traffic pairs, you can also add a hand-written bridge under `profiles/bridges/<source>-<target>/` (`RULES.md` + per-phase prompts covering only what the target's `RULEBOOK.md` does not already state). Hand-written bridges always take precedence.

3. **Add tests and verify:**
   - Add a minimal fixture repository in `tests/fixtures/tiny-<lang>/` and register it in `tests/profiles/test_profiles.py`.
   - Ensure CodeWiki supports the language for the documentation phase.
   - Validate by running a real small-repo migration end-to-end.

### Migrating a Language Without a Profile (Auto-Drafting)

Every profile field is a hint, so TAK can migrate languages that have no built-in profile:

- Running `tak init <repo> --source-lang <x> --target <t>` dispatches a `lang-profiler` agent after analysis to draft `.tak/rules/langs/<x>/lang.toml` and a `bridge-writer` to draft `.tak/rules/bridges/<x>-<t>/RULES.md` grounded in the repo's actual code.
- `tak verify profile` and `tak verify bridge` validate the draft against the repository itself; invalid fields are dropped with warnings rather than halting the run.
- Promote a proven draft into the repository for review with `tak rules promote`.
- Use `--set rules.draft=force` to test auto-drafting even when a built-in profile exists.

---

## Adding a Target Language

1. **Create `profiles/targets/<target>/`:**
   - Include `target.toml`, `RULEBOOK.md`, and per-phase `prompts/`. (The language's syntax parser and `[semantics]` card still come from `profiles/langs/<target>/`, so add a `lang.toml` there too.)
   - Configure compiler/test/package readers:
     - **`diagnostics`**: `cmd:<reader>` returning `[{file, line, level, text}]` (e.g., `profiles/targets/rust/runner/cargo.py`), `regex` with `diag_regex` (named groups `file`, `line`, `text`), or `text`.
     - **`test_parser`**: `junit` (JUnit XML) or `cmd:<reader>` printing TAK's common test schema (e.g., `profiles/targets/rust/runner/nextest.py`, `profiles/targets/go/runner/gotest.py`). List built-in readers with `tak parse --list`.
     - **`[target.packages]`**: Manifest/lockfile reader script under `profiles/targets/<target>/packages/` (e.g., `cargo.py`, `gomod.py`, `npm.py`, `jpms.py`, `pip.py`).
   - Configure `out_dir`, `snippet_file`, `snippet_run` (note: run builds in a subshell `( cd {target} && ... )` without changing the snippet working directory), `tools`, `red_flags`, and `red_flag_cmds`.

2. **Add `[sample]` and verify the target profile:**
   - Include a `[sample]` mini-program at the end of `target.toml` (files that build, a deliberate build error, passing/failing tests, a runnable program, a package, and `[sample.edit]` if compile caching is enabled).
   - Validate your target profile independently of any real migration:
     ```bash
     tak verify target <target>
     ```

3. **Fast incremental builds & parallel test listing:**
   - Wrap full-program compilation steps with `profiles/targets/java/runner/tak_once.py` (or a Python runner that caches object files) to skip redundant rebuilds when sources and compiler flags haven't changed (`TAK_FRESH=1` forces clean builds during test rounds and gates).
   - If your test-list command supports parallel slots via `$TAK_SLOT` (e.g., Java, Kotlin, Scala), TAK runs test listing concurrently up to `tests.list_jobs` (`TAK_LIST_JOBS`).

4. **Cross-language boundaries (Faces):**
   - Declare `[[target.out_faces]]` in `target.toml` (how foreign code calls into this target, e.g., Rust `c-abi`, `binding`, `python-module`; Go `c-abi` via cgo) and `[[source.in_faces]]` in `lang.toml`.
   - When a migration keeps callers in the old language, TAK's `boundary-designer` matches compatible faces (or falls back to an IPC/stdin-stdout boundary) and emits the exact `build_cmd`, `artifact`, and `link_flags`.

### Current Target Limitations

- **Go:** Multi-module split repositories (equivalent to Cargo workspaces via `go.work`) are not yet covered.
- **Java:** Multi-module splits and C-to-Java JNI callers are not yet covered. Libraries named in `pom.xml` are fetched with Maven (`mvn` on `PATH`); versions that come from a parent POM or a Gradle catalog are not read. C-to-Java delivery contracts should set `abi = false`.

---

## Running the Test Suite & Plugin Validation

```bash
# Install dev dependencies (or use uv)
uv run --no-project --with pytest --with 'tree-sitter<0.26' --with 'tree-sitter-language-pack<0.9' pytest -q tests

# Lint
ruff check .

# Validate the Claude Code plugin manifest
claude plugin validate .claude-plugin/plugin.json
```

Key end-to-end test suites in `tests/`:
- `tests/driver/test_flow.py` — exercises every phase of the state machine with simulated agents, a fake compiler/test runner, and a real C build of `tests/fixtures/tiny-c` for differential testing.
- `tests/testing/test_acceptance.py` — exercises acceptance features, cases, `NEEDS.md` pause, recording, exact & LLM-judged verification, routing, guard enforcement, and library mining on `tests/fixtures/tiny-py`.
- `tests/source/test_deps.py` — exercises dependency scanning, resolvers, review pause, `--yolo`, fallbacks, version clashes, vendored slices, probe tests, and stub servers.
