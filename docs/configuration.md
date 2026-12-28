# Configuration, Harnesses, Models & Telemetry

This guide covers agent harnesses (Claude Code, Codex, and mini-swe-agent), headless execution, model routing, custom gateways, `tak doctor`, and run telemetry.

---

## Harnesses: Claude Code, Codex & mini-swe-agent

TAK refers to the underlying coding-agent CLI as a **harness** (configured via `profiles/harnesses/<name>/harness.toml`, not to be confused with the differential-test harness built during a migration).

| Capability | Claude Code (`claude-code`) | Codex (`codex`) | mini-swe-agent (`mini-swe-agent`) |
|---|---|---|---|
| Interactive session command | `/translate-anything:translate <repo> --pair ...` | `$translate-anything:translate <repo> --pair ...` | No |
| Headless runner command | `scripts/translate.sh <repo> <out> --pair ...` | `scripts/translate.sh <repo> <out> --pair ... --harness codex` | `scripts/translate.sh <repo> <out> --pair ... --harness mini-swe-agent` |
| Agent execution mode (`swarm`) | `workflow` (default, session Workflow tool) or `process` | `process` (each agent is a `codex exec` process) | `process` (each agent is a `mini` process) |
| Interactive reviews in session | Yes | Yes | No (approve by command) |
| Pre-tool guard hook | Yes (plugin hook) | Yes (via harness card) | No |
| Post-dispatch guard restore | Yes | Yes | Yes |
| Per-agent token accounting | Yes | Yes | Yes |
| Cost reporting | List price reported by Claude Code | Via config `prices`, otherwise `"unpriced"` | Via config `prices`, otherwise `"unpriced"` |

### Codex Notes

- Install the Codex plugin from GitHub (`codex plugin marketplace add Migrate-Anything/translate-anything`), not from a local clone directory: Codex copies the entire folder of a local marketplace into `~/.codex/plugins/cache/`, including `.venv` and `.env`.
- Codex reads `.codex-plugin/plugin.json` and uses its own skills in `profiles/harnesses/codex/skills/`.
- `scripts/translate.sh <source> <out> --harness codex` runs each agent with `codex exec` (configured in `profiles/harnesses/codex/harness.toml`, logged in via `codex login`).
- Codex agents run with Codex's sandbox disabled (equivalent to Claude Code bypass mode) so build tools can write caches under the home directory. TAK's guard hook still runs via `-c` and `--dangerously-bypass-hook-trust`.
- When running inside an interactive Codex session, allow TAK commands to run outside Codex's sandbox when prompted; the skill waits on the runner with `tak run wait --ws <out> --minutes 60 --text` and talks over reviews with you directly.
- Codex does not print USD cost. Provide model pricing via `--set 'prices.<model>={"in": ..., "out": ..., "cache_read": ...}'` (USD per million tokens); otherwise `REPORT.md` reports token counts as unpriced.

### mini-swe-agent Notes

[mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) is a small program with one tool, a shell command, that can call any model litellm knows (card: `profiles/harnesses/mini-swe-agent/harness.toml`, tested on 3.1.0).

- Put `mini` alone on `PATH` (for example with `uv tool install mini-swe-agent`), not the `bin` folder of its Python environment; otherwise the agents' `python3` is that environment's.
- The program has no model of its own, so name one for the three tiers. The model's address and key are litellm's environment variables. For an OpenAI-compatible API:
  ```bash
  export OPENAI_BASE_URL=https://... OPENAI_API_KEY=...   # also visible to the commands agents run
  M=openai/<model-name>
  scripts/translate.sh <source> <out> --pair <pair> --harness mini-swe-agent \
    --set "models.tiers={\"strong\": \"$M\", \"mid\": \"$M\", \"cheap\": \"$M\"}" \
    --set "prices.$M={\"in\": ..., \"out\": ..., \"cache_read\": ...}"
  ```
- The card summarizes a conversation at 360,000 tokens. A model with a smaller window needs its own card (`--harness <folder>`).
- There is no pre-tool hook: TAK restores frozen files after an agent changed them instead of blocking the write.

---

## Environment Checks & Auto-Install (`tak doctor`)

`tak doctor` checks three categories (pass `--set ...` to check the exact config your run will use):

- **`checks`** (required): Python ≥ 3.11, `git`, model configuration, and the harness CLI on `PATH` when `swarm=process`.
- **`tools`** (phase-specific): Source/target compilers, test runners, build generators, and `codewiki`.
- **`warnings`** (non-blocking): `tokei` (line counts), CodeWiki provider config, harness login status, and whether the harness version is older than the card's `tested` version.

Run `tak doctor --probe` to send one short probe question on the `cheap` tier to verify API connectivity.

### Automatic Tool Installation (`--yolo`)

- Without `--yolo`, a missing build or test tool pauses the run where it is needed.
- With `--yolo`, an `env-installer` agent installs missing tools without `sudo` or system package managers into:
  - `env.prefix` (installed binaries; default `<out>/.tak/env/prefix`)
  - `env.work_dir` (downloads and build scratch; default `<out>/.tak/env/work`)
- Set `--set env.prefix=/abs/path` to share installed toolchains across runs.
- Inspect or activate the run's environment in your own shell:
  ```bash
  tak env show --ws <out>
  source "$(tak env sh --ws <out>)"
  ```
- If `codewiki` lives in a separate virtualenv, point TAK at it with `TAK_CODEWIKI=/venv/bin/codewiki` (or `--set codewiki_bin=...` at init).

---

## Headless Runs, Resuming & Recovery

`scripts/translate.sh <source> <out> [--pair ...] [--yolo]` drives long unattended migrations:

- **Resumable:** Re-run the exact same command (or `/translate-anything:translate` inside `<out>`) after any interruption, context compaction, or machine restart.
- **Workflow vs. Process mode:**
  - On `swarm=workflow` (default on Claude Code), the runner starts `claude -p` driver sessions (`CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0`) and runs long jobs (`CodeWiki`, builds, test rounds) outside the driver between sessions.
  - On `swarm=process` (always used by the other harnesses, such as `--harness codex`), `tak run` drives `tak next` directly and spawns up to `swarm_agents` (default `10`) agent processes concurrently.
- **Rate limits & API errors:** Automatically waits through usage limits (until reset time) and transient 5xx/network errors (exponential backoff: 2, 4, 8… min, up to 30 min per step and 6 hours total). Immediately stops on auth/model errors (`401`/`403`/`404`) or weekly resets exceeding the wait cap; re-running later probes the API and resumes automatically.
- **Stall watchdog (`tak watch`):** Kills and recovers a workflow or agent that makes no progress (no step, receipt, log, or target file change) for `stall_minutes`. Interrupted dispatches are recovered without burning a retry attempt.
- **Scratch isolation:** Temp files use `<out>/.scratch/tmp`; each unit gets its own scratch directory, and stray files outside owned paths are moved to `.scratch/strays/`.

### Partial Runs, Cloning & Cheap Trials

- **Stop after a phase:** `--stop-after <phase>` (e.g., `--stop-after analyze`) halts cleanly after that phase; re-run with `--stop-after ''` (or a later phase) to continue.
- **Clone a workspace:** `tak clone <new-out> --ws <ws> [--phase P]` copies an existing workspace to test changes from a specific phase without modifying the original run.
- **Budget mode:** `scripts/translate.sh ... --cheap` routes agents, driver, and CodeWiki to the `cheap` tier (and caps acceptance library mining at 4 dependents).
- **Ablation (`hints=off`):** `tak init ... --set hints=off` strips hand-written profiles, bridges, rulebooks, and precomputed drafts to measure baseline agent capability without profile hints.

---

## Common Config Overrides (`--set`)

Pass dotted keys via `--set` at init or to `scripts/translate.sh` (see `tak/run/config.py:DEFAULT_CONFIG` for all keys). Re-running `tak init` with the same source, pair, and output directory updates config in place.

```bash
--set max_attempts=3 \
--set max_interrupts=5 \
--set fix_sessions=1 \
--set stall_minutes=30 \
--set max_units_per_workflow=400 \
--set swarm=process \
--set swarm_agents=10 \
--set leaf_token_budget=24000 \
--set acceptance.judge_threshold=0.8
```

`leaf_token_budget` (the largest work unit) and `leaf_min_tokens` (the smallest module of the source docs) default to `auto`, a size picked from the project's lines of code.

Other useful session commands:
- `/translate-anything:status [ws]` — live burndown and run progress
- `/translate-anything:step <ws>` — execute a single step (for supervised runs)
- `tak run wait --ws <out> --minutes 60 --text` — block until state changes (`running`, `review`, `needs`, `done`, `stop_after`, `ready`, `stopped`)

---

## Models per Agent & Custom Gateways

Each agent's model and reasoning effort are configured under `models` (`tak/run/models.py`). Inspect the active routing table with:

```bash
tak models --text
```

### Tiers & Escalation

Built-in defaults assign three abstract tiers — `strong`, `mid`, and `cheap` — resolved to concrete models by `[harness.models]` in the harness card:

- **`strong`**: High-leverage roles where mistakes propagate (deps, planner, harness builder, the lead that owns the new code and its team, measure/fix-loop masters). In the config the lead is the master of the `testfix` loop, and `implementer` is an agent of its team.
- **`mid`**: Mechanical or verification-backed roles (scaffolder, integrator, env installer, recipe writer, materials surveyor/writer).
- **`escalate`**: Any unit that fails an attempt automatically retries on `strong`.

Precedence (most specific wins, field by field): `escalate` → `agent` → `default`.

```bash
--set 'models.default={"model": "mid"}'
--set 'models.agent.implementer={"model": "claude-sonnet-4-6"}'
--set 'models.escalate={"after_attempts": 2, "model": "strong", "effort": "high"}'
--set 'models.tiers={"strong": "<model-id>"}'    # override a tier for this run
--set models.driver.effort=max                   # driver reasoning effort only
```

### CodeWiki Model Override

CodeWiki uses its own saved config (`codewiki config set ...`) unless overridden via `models.external.codewiki`:

```bash
--set 'models.external.codewiki={"main_model": "<model>", "cluster_model": "<model>"}'
```

### Anthropic-Compatible Gateways (`ANTHROPIC_BASE_URL`)

When running third-party or open-weight models behind an Anthropic-compatible gateway on Claude Code, map Claude Code's tiers with `models.map`, supply pricing, and set `models.compact_window` below your gateway's context limit:

```bash
--set 'models.map={"opus":"<provider/model>","sonnet":"<provider/model>","haiku":"<provider/model>"}'
--set 'prices.<provider/model>={"in":0.3,"out":1.2,"cache_read":0.03}'
--set models.compact_window=350000
```

> **Why `models.compact_window` matters:** Claude Code only knows the exact context window of its own models and defaults to a large estimate for unknown models. Setting `models.compact_window` (≥ 100,000, with margin for tokenizer differences) sets `CLAUDE_CODE_AUTO_COMPACT_WINDOW` so long sessions compact cleanly before hitting HTTP 400 context-overflow errors.

---

## Run Log & Telemetry (`REPORT.md` & `runlog.json`)

`tak report` generates both `REPORT.md` and machine-readable `.tak/runlog.json` containing:

- **Code size:** Source and target production LOC via `tokei` (excluding tests; scoped to `migrate`, `boundary`, `interface` roles).
- **Cost & tokens:** Total, per model, per phase, and per `phase × agent × model` with first-try pass rates (including CodeWiki usage from `.tak/runlog/codewiki.jsonl`). Unknown prices are always labeled `"unpriced"` or `"not measured"`, never `$0.00`.
- **Timing & reliability:** Wall time per phase (excluding stopped/paused time), API wait time, interruptions, compactions, tool calls/failures, and API errors by type.
- **Verification metrics:** Unit/integration test pass rates, differential-test oracle matches, acceptance pass rates, target red flags (`red_flags` / `red_flag_cmds`), and leftover stubs.
- **Trajectories:** Compact per-agent JSONL transcripts stored in `.tak/runlog/trajectories/<run>/` for post-run auditing.
- **Prompt cache TTL (Claude Code process mode):** Worker agents default to `CLAUDE_CODE_PROMPT_CACHE_TTL=5m` (1.25× write price), while `unit-master` agents that wait on multi-minute build/test rounds use the 1-hour cache via `[harness.toolset_env.unit-master]`.

Log manual human review time into the run record with:

```bash
tak log human 45 "reviewed DEPS.md, adjusted crate selection" --ws <ws>
```
