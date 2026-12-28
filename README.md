<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/logo-dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="assets/brand/logo.png" />
  <img src="assets/brand/logo.png" alt="TranslateAnything Kit (TAK)" width="140" />
</picture>

# TranslateAnything Kit (TAK)

**Any-to-Any Repository Code Translation via Documentation as Intermediate Representation (Doc-IR)**

[![Paper](https://img.shields.io/badge/arXiv-2605.14634-b31b1b.svg)](https://arxiv.org/pdf/2605.14634)
[![Claude Code](https://img.shields.io/badge/Plugin-Claude%20Code-D97757.svg)](https://github.com/Migrate-Anything/translate-anything#quick-start)
[![Codex](https://img.shields.io/badge/Plugin-Codex-10A37F.svg)](https://github.com/Migrate-Anything/translate-anything#quick-start)
[![License](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

[Why TAK](#why-tak) · [Results](#benchmark--case-study) · [How It Works](#how-it-works) · [Quick Start](#quick-start) · [Documentation](#documentation) · [Citation](#citation)

</div>

---

## Why TAK?

Migrating a whole repository to another programming language requires cross-file architectural understanding and idiomatic target design. Even with **auto-compaction**, **parallel subagents**, and **self-review**, asking a standalone coding agent to translate directly from code to code still breaks down at repository scale:

- **Context loss** when compaction drops edge-case invariants and subtle formatting rules.
- **Contract drift** when parallel subagents make conflicting assumptions about shared types and APIs.
- **Silent behavior regressions** where the ported code compiles cleanly yet fails the last 1% of real-world checks.

Just as compilers use an intermediate representation to separate analysis from code generation, **TranslateAnything Kit (TAK)** introduces **Documentation as Intermediate Representation (Doc-IR)** — decoupling repository understanding from coding, locking down shared module contracts before workers run in parallel, and verifying every change against a **read-only test oracle**, without modifying model weights or agent runtimes.

<p align="center">
  <img src="assets/fig1-hero.png" alt="Direct Code-to-Code vs. Documentation-as-IR (Doc-IR) and Headline Results" width="100%" />
</p>

---

## Benchmark & Case Study

### SWE-Refactor-Bench (7 Cross-Language Repository Rewrites)

Evaluated end-to-end across all seven cross-language rewrite tasks in **SWE-Refactor-Bench** (71,362 source LOC and 59,771 hidden Stage-2 checks across 7 distinct language pairs: `C→Rust`, `C→Java`, `Python→Go`, `JS→Rust`, `Go→Zig`, `C++→C#`, `JS→TS`). Every port must pass an idiomaticity gate (Stage 1), 100% of hidden build/API/behavior checks in a network-isolated container (Stage 2), and six 1-hour adversarial bug-hunting probes (Stage 3):

| Model / Harness | Standalone Agent | **TAK** | Zero-Defect (100/100) | Root-Cause Defects | API Cost |
|---|---:|---:|---:|---:|---:|
| **GPT-6.1-Sol** *(Codex, high)* | 12.86 | **64.29** (**5.0×**) | 0/7 → **3/7** | 16 → **8** (−50%) | 1.24× |
| **Claude Sonnet 5.5** *(Claude Code, high)* | 61.43 | **80.00** (**+18.57**) | 0/7 → **3/7** | 10 → **3** (−70%) | 1.26× |
| **DeepSeek V4 Flash** *(Claude Code, max)* | 3,235 failed checks | **2,206** (**−31.8%**) | 6/7 tasks improved | Top-8 on all 6 improved | 1.09× (`$6.65`/task) |

- **Stronger across harnesses:** TAK on GPT-6.1-Sol (`64.29`) outperforms the standalone Claude Sonnet 5.5 baseline (`61.43`) at 56% of its cost, with zero regressions in either frontier cell.
- **Budget parity:** On open-weight DeepSeek V4 Flash (`$6.65/task`), TAK matches or exceeds 4–6× costlier frontier baselines on multiple repositories.
- **Idiomatic architecture:** On `go-yaml` (`Go → Zig`), the standalone baseline dumped `5,360 / 6,409 LOC (84%)` into a single `src/core.zig`; TAK delivered 20 modular files organized under `src/application/`, `src/engine/`, and `tests/`.

<details>
<summary><b>Per-task SWE-Refactor-Bench breakdown (7 repositories, 7 language pairs)</b></summary>

<br/>

| Task | Pair | Source LOC | Hidden Checks | GPT-6.1-Sol Base → **TAK** | Sonnet 5.5 Base → **TAK** |
|---|---|---:|---:|---:|---:|
| `cmark` | C → Rust | 18,503 | 4,184 | 0 → **100** | 0 → **100** |
| `zlib` | C → Java | 17,445 | 4,162 | 0 → **90** | 80 → 80 |
| `sqlparse` | Python → Go | 3,025 | 8,530 | 0 (Stage 1 Fail) → 0 (Stage 1 Pass, 88.2% Stage 2) | 0 (Stage 1 Fail) → 0 (Stage 1 Pass, 99.3% Stage 2) |
| `acorn` | JS → Rust | 6,569 | 16,039 | 0 → **60** | 90 → 90 |
| `go-yaml` | Go → Zig | 8,258 | 10,271 | 90 → **100** | 90 → **100** |
| `jsonnet` | C++ → C# | 11,186 | 2,608 | 0 → 0 (99.96% Stage 2) | 80 → **90** |
| `jsonata` | JS → TS | 6,376 | 13,977 | 0 → **100** | 90 → **100** |
| **Mean** | **7 pairs** | **71,362** | **59,771** | **12.86 → 64.29** | **61.43 → 80.00** |

<sub>Scores report deduplicated 0–100 shippability scores from the <a href="https://arxiv.org/pdf/2605.14634">paper</a>.</sub>

</details>

### Self-Migration Case Study: CodeWiki (35k LOC Python → Rust)

TAK uses [CodeWiki](https://github.com/FSoft-AI4Code/CodeWiki) to extract initial source documentation — and we dogfooded TAK by migrating **CodeWiki itself** (128 Python source files, 35,258 LOC → 127 Rust work units):

<table>
  <tr>
    <td width="50%"><img src="assets/codewiki-results.jpg" alt="CodeWiki Python-to-Rust Verification Results" width="100%" /></td>
    <td width="50%"><img src="assets/codewiki-speed.jpg" alt="CodeWiki Python vs Rust Local Analysis Speed and Memory" width="100%" /></td>
  </tr>
</table>

<sub>On TinyDB local code analysis (launch to first dependency graph, identical 144 nodes / 94 edges): median time dropped from <b>3.46 s → 358 ms (9.7× faster)</b> and peak RSS from <b>151.6 MiB → 52.2 MiB (−66%)</b>. These timings measure local analysis only (mostly startup savings) and do not predict end-to-end LLM wiki generation speed.</sub>

---

## How It Works

<p align="center">
  <img src="assets/fig2-pipeline.png" alt="TAK 4-phase architecture: Repo Understanding, Hierarchical Planning (Doc-IR), Target Implementation, and Verification & Delivery" width="100%" />
</p>

1. **Repo Understanding & Reference Oracle** — Classifies every file's role (`migrate`, `test`, `boundary`, `materials`, `vendored`, etc.), extracts hierarchical module documentation (*D*) via [CodeWiki](https://github.com/FSoft-AI4Code/CodeWiki), resolves every third-party dependency (`target lib mapping` or build-verified `custom wrapper`), and records repeatable ground-truth I/O from the original program (dropping flaky runs) into a locked **Read-only Test Oracle** (*O*).
2. **Hierarchical Planning (Doc-IR: *D → C*)** — Compiles the module docs top-down with bounded planners into a structured target architecture plan (*C*), locking shared type/API contracts, dependency mappings, and exclusive file ownership for each work unit.
3. **Target Implementation** — Builds a compilable typed scaffold first, then hands the code to one **lead agent** that owns it end to end. The lead writes what holds the parts together and gives the rest to a team of agents working in parallel, each in **bounded context** (its piece of work, the unit plans it covers, and the repositories). TAK starts, logs, and prices every team member and counts the stub bodies still left.
4. **Verification & Delivery** — Generates multi-layer checks (translated/kept source test suites, differential tests against *O*, and end-to-end acceptance tests) and runs a guarded **Verify & Repair Loop** in which the same lead measures, fixes, and measures again. The recorded answers in *O* come only from the original program, and the source repo and `.git` history stay locked. The lead decides when to stop; TAK then checks the code itself and reports the run as not finished if the build, a stub, or a failing case says so. Optionally integrates the result directly back into the original repository with `--deliver` and emits `REPORT.md` + `.tak/runlog.json`.

For full design details, ablations, and failure analyses, see the [paper](https://arxiv.org/pdf/2605.14634).

---

## Quick Start

### 1. Prerequisites

| Tool | Purpose | Check |
|---|---|---|
| Python ≥ 3.11 | `tak` orchestrator | `python3 --version` |
| [`tree-sitter`](https://tree-sitter.github.io/) + language pack | AST imports, symbols, tests, and items *(optional; speeds up analysis)* | `python3 -c 'import tree_sitter_language_pack'` |
| [CodeWiki](https://github.com/FSoft-AI4Code/CodeWiki) | Source Doc-IR generation | `codewiki --version` |
| `claude` or `codex` CLI (logged in), or `mini` ([mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent)) | Agent harness runtime | `claude --version` / `codex --version` / `mini --help` |
| Target toolchain (e.g., Rust: `cargo`, `cargo-nextest`) | Build & test the migrated repo | `cargo nextest --version` |
| [`tokei`](https://github.com/XAMPPRocky/tokei) *(optional)* | Source/target LOC counts in `REPORT.md` | `tokei --version` |

Install the Python and Rust prerequisites and configure CodeWiki:

```bash
pip install "git+https://github.com/FSoft-AI4Code/CodeWiki.git"
pip install 'tree-sitter<0.26' 'tree-sitter-language-pack<0.9'

# Point CodeWiki at your Claude Code login, Codex login, or an OpenAI-compatible API
codewiki config set --provider claude-code --main-model claude-sonnet-4-6 --cluster-model claude-sonnet-4-6
# or: codewiki config set --provider codex --main-model <model>
# or: codewiki config set --provider openai-compatible --base-url <url> --api-key <key> --main-model <m> --cluster-model <m>

# Example target tools for Rust targets
cargo install cargo-nextest tokei
```

### 2. Install the Plugin

**Claude Code** (marketplace install, or load a local clone directly):

```bash
claude plugin marketplace add Migrate-Anything/translate-anything
claude plugin install translate-anything@translate-anything

# Or load a clone directly for development:
git clone https://github.com/Migrate-Anything/translate-anything.git
claude --plugin-dir ./translate-anything
```

**Codex** *(install from GitHub rather than a local clone folder so Codex does not cache `.venv`/`.env`)*:

```bash
codex plugin marketplace add Migrate-Anything/translate-anything
codex plugin add translate-anything@translate-anything
```

Verify your environment before starting:

```bash
bin/tak doctor
```

### 3. Run a Migration

**Interactive session** — pauses twice for human review (after source analysis and after dependency planning) and lets you inspect or steer decisions in chat:

```bash
# Inside Claude Code:
/translate-anything:translate /path/to/repo --pair python-rust --out /path/to/repo-rust

# Inside Codex:
$translate-anything:translate /path/to/repo --pair python-rust --out /path/to/repo-rust
```

> Run interactive sessions in a non-prompting permission mode (auto / bypass); TAK's three-layer guard protects the source repo, git history, and test oracle.

**Hands-off / Headless** — runs unattended in the background with `--yolo`, automatically resuming across rate limits, transient API errors, stalls, and restarts:

```bash
# Claude Code headless:
scripts/translate.sh /path/to/repo /path/to/repo-rust --pair python-rust --yolo

# Codex headless:
scripts/translate.sh /path/to/repo /path/to/repo-rust --pair python-rust --harness codex --yolo
```

To run on any model [litellm](https://github.com/BerriAI/litellm) can call, use `--harness mini-swe-agent` ([setup](docs/configuration.md#mini-swe-agent-notes)).

Every run is **resumable**: re-running the same command picks up from the last verified receipt. `--pair` sets the primary source/target pair, while **mixed-language repositories** (e.g., C + assembly, Python + C extensions, JS + TS) are handled automatically. Useful flags:
- `--spec FILE` — attach custom migration rules (e.g., *"export the C ABI of libyaml"*).
- `--deliver contract.toml` — place the migrated code back into the original repository, replacing old sources and verifying the original build & install artifacts ([Delivery Guide](docs/delivery-and-acceptance.md)).
- `--stop-after <phase>` — stop cleanly after a specific phase (e.g., `--stop-after analyze`).
- `--set <key>=<value>` — override models, tiers, gateways, budgets, or swarm settings ([Configuration Guide](docs/configuration.md)).

---

## Supported Languages & Key Capabilities

### Languages (16 Sources → 15 Targets, Mixed-Language Repos & Auto-Drafting)

- **Built-in language profiles (`profiles/langs/` & `profiles/targets/`):** `C`, `C++`, `C#`, `Dart`, `Go`, `Java`, `JavaScript`, `Kotlin`, `PHP`, `Python`, `Ruby`, `Rust`, `Scala`, `TypeScript`, `Zig` (plus `Assembly` as a read-only source profile).
- **Language pairs:** Name the primary pair with `--pair <source>-<target>` (or `--source-lang` / `--target`). Seven common pairs ship with hand-written bridges (`c-java`, `c-rust`, `go-rust`, `js-rust`, `js-ts`, `python-go`, `python-rust`); any other pair automatically composes a bridge from both languages' `[semantics]` cards.
- **Mixed-language repositories:** Although `--pair` specifies the primary source and target languages, TAK handles repositories containing **multiple programming languages** (e.g., C + assembly, Python + C extensions, mixed JS/TS, or native helper modules). During analysis, files in secondary languages are identified by their own language profiles and either migrated, kept native alongside a generated boundary layer, or preserved as-is.
- **Unlisted languages:** Even languages with no built-in profile can be migrated — TAK's `lang-profiler` drafts a profile and bridge grounded in the repository on the fly.

### Key Capabilities

- **Multi-Harness Support:** Works natively with **Claude Code** and **Codex**, runs headless on **mini-swe-agent** with any litellm model, supports custom models behind Anthropic-compatible gateways (`models.map` + `models.compact_window`), and is extensible to any agent CLI via declarative `harness.toml` cards.
- **Three-Layer Guard:** Protects the recorded test oracle, frozen decisions, source repositories, and target `.git` history via `hooks/guard.py`, OS write-bit locking on `.git`, and post-dispatch snapshot restoration.
- **Tiered Model Routing & Telemetry:** Routes high-leverage phases to `strong`, mechanical units to `mid`, automatically escalates retries to `strong`, and writes full token/cost/pass-rate telemetry to `REPORT.md` and `.tak/runlog.json`.
- **Drop-in Delivery & Acceptance Testing:** Verifies both original build/install parity (`--deliver`) and real end-user workflows (exact or LLM-judged acceptance cases, with isolated `.tak/secrets.env` handling).
- **Zero Hardcoded Language Logic:** All language syntax, diagnostics, test parsers, package readers, and cross-language FFI faces live declaratively under `profiles/`.

---

## Documentation

| Guide | What It Covers |
|---|---|
| [Configuration, Harnesses & Models](docs/configuration.md) | Claude Code, Codex, and mini-swe-agent, `tak doctor`, `--yolo` auto-install, headless recovery, tiered models, custom gateways, `runlog.json` |
| [Guard, Safety & Isolation](docs/guard-and-safety.md) | Pre-tool hook, `.git` history lock, post-dispatch restore, source lock, background jobs, human review checkpoints |
| [Delivery & Acceptance Tests](docs/delivery-and-acceptance.md) | In-place `--deliver` contracts (`DELIVER.toml`), build/ABI parity verification, acceptance cases & `secrets.env` |
| [Adding Languages & Contributing](docs/adding-languages.md) | Adding source/target profiles, `syntax.scm`, bridges, FFI faces, `tak verify target`, running `pytest` & plugin validation |

---

## Citation

If you use TranslateAnything Kit in your research or engineering workflows, please cite our paper:

```bibtex
@article{nguyen2026translateanything,
  title   = {TranslateAnything Kit: Any-to-Any Repository Code Translation via Documentation as Intermediate Representation},
  author  = {Anh Nguyen Hoang and Minh Le-Anh and Bach Le and Nghi D. Q. Bui},
  journal = {arXiv preprint arXiv:2605.14634},
  year    = {2026},
  url     = {https://arxiv.org/abs/2605.14634}
}
```

## Acknowledgements

- [CodeWiki](https://github.com/FSoft-AI4Code/CodeWiki) for hierarchical repository documentation powering TAK's Doc-IR.
- [tree-sitter](https://tree-sitter.github.io/) for language-agnostic syntax analysis.
- Core deterministic-orchestration principles inspired by `anthropics/code-migration-kit-with-claude-code`.

## License

Released under the [Apache License 2.0](LICENSE).
