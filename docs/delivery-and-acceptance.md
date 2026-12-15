# In-Place Delivery & Acceptance Tests

This guide documents two optional verification and packaging layers in TAK: **drop-in delivery (`--deliver`)** and **end-to-end acceptance testing**.

---

## Drop-in Delivery (`--deliver`)

By default, TAK writes the migrated codebase into a standalone repository at `<out>/target/`. When you need a **drop-in replacement** inside the original repository — removing the old source files while keeping the original build system, public headers/ABIs, and installed artifacts intact — pass a delivery contract at init:

```bash
tak init <source> --pair c-rust --out <out> --deliver contract.toml
# or headless:
scripts/translate.sh <source> <out> --pair c-rust --deliver contract.toml --yolo
```

TAK validates the contract at init and copies it to `.tak/rules/DELIVER.toml` (full schema in `tak/testing/deliver/__init__.py`).

### Example `DELIVER.toml`

```toml
[deliver]
place = "."                          # where target files are placed inside the source repo
delete = ["**/*.c", "**/*.h"]        # forbidden patterns once delivered...
keep = ["include/api.h", "COPYING"]  # ...except these, which must remain byte-for-byte identical
ignore = ["build-*/"]                # build directories: never copied, checked, or exported
env = { CARGO_NET_OFFLINE = "true" }

[[deliver.build]]                    # one entry per build configuration, checked independently
name = "shared"
commands = [
  "cmake -S . -B build-shared -DCMAKE_INSTALL_PREFIX={prefix}",
  "cmake --build build-shared",
  "cmake --install build-shared",
]
checks = ["test -L {prefix}/lib/libapi.so"]  # optional post-install checks
```

### Matching Rules (`delete` vs. `keep`)

- A pattern without `/` matches a file or directory name at any depth (`.gitignore` semantics).
- `keep` overrides `delete`, with one safeguard: a bare filename in `keep` (no `/`) does **not** reach inside a directory that `delete` removes wholesale. For example, with `delete = ["third_party/**"]` and `keep = ["LICENSE"]`, the root `LICENSE` stays while `third_party/json/LICENSE` is deleted. Use an explicit path (`third_party/json/LICENSE`) or `**/LICENSE` to keep files inside deleted subtrees.
- `tak init` prints every file matched by `delete` and rejects any `keep` pattern that matches nothing.

### Verification & Export

1. Before planning, TAK records what the original repository's build installs (installed paths, exported/required symbols of shared libraries, text files).
2. At the end of the migration, a `deliverer` agent updates the repository's build files to compile and install the migrated code.
3. `tak verify deliver` builds a clean copy of the delivered repository and compares the new install tree against the original baseline.
4. Export the final delivered repository to a clean folder:
   ```bash
   tak deliver export <dir> --ws <ws>
   ```

`REPORT.md` includes a **Delivery** section and flags any unowned files in `target/` so you can audit them before shipping.

---

## Acceptance Tests

Alongside translated unit/integration tests and differential tests, TAK generates end-to-end **acceptance cases** ("can a real user still perform task X with option Y?").

- Each case is recorded against the original source program (creating a read-only oracle) and replayed against the migrated target.
- Evaluation uses either exact output comparison or an LLM judge scoring from `0` to `1` (passing at `acceptance.judge_threshold`).

### Configuration

```bash
--set acceptance.kind=app|library|both|off   # override auto-detected repo kind
--set acceptance.mining=true                 # mine downstream dependent repos for library cases (default: false)
--set acceptance.judge_threshold=0.8
```

### Credentials & External Services (`NEEDS.md`)

If any acceptance cases require API keys, logins, or services missing on the machine, the run pauses once and writes `.tak/acceptance/NEEDS.md` explaining what is needed:

- **Provide secrets safely:** Put `KEY=value` entries in `.tak/secrets.env` (never committed, never printed, and blocked from agents by the guard).
- **Or skip unmet cases explicitly:**
  ```bash
  tak acceptance skip <case|feature|module|unmet|all> --reason "..."
  ```
- Under `--yolo`, unmet acceptance cases are automatically skipped.
- Skipped cases are always reported as **"not checked"**, never counted as passed.
