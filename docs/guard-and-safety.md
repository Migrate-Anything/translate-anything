# Guard, Safety & Workspace Isolation

Because TAK runs parallel coding agents in a shared workspace — often in unattended (`--yolo` / bypass-permission) mode — it enforces multi-layer boundaries so agents cannot tamper with the source repository, the test oracle, git history, or TAK's own state.

---

## The Three-Layer Guard

Some files are off-limits to agents: the recorded answers of the original program (the test oracle) and TAK's internal records at all times; the source analysis and the dependency decisions once their phases are over; the target tree during delivery; and the target's git history while agents work. The lead that writes the new code also owns the measure's cases, commands, and test files, so it may correct those; a recorded answer is written only by the TAK command that asks the original program again.

TAK enforces these rules through three complementary layers:

1. **Pre-tool hook (`hooks/guard.py`):**
   - Runs before tool execution (via the plugin hook on Claude Code and the harness card on Codex; mini-swe-agent has no such hook, so there only layers 2 and 3 apply).
   - Blocks disallowed file writes/edits and reads of `.tak/secrets.env`, returning an explicit explanation to the agent.
   - Every denial is logged to `.tak/guard/denied.jsonl`.
   - The hook inspects structured file paths rather than trying to parse arbitrary shell commands.

2. **Target `.git` write-bit lock (`tak/core/git.py`):**
   - While any dispatch is open, TAK removes write permissions on the target repo's `.git` metadata.
   - Git itself refuses history-mutating commands (`commit`, `reset`, `checkout`, `stash`, `tag`, `branch`) from any shell, script, or tool across every harness, while read-only operations (`status`, `diff`, `log`) continue working normally.
   - Separate sample git repositories created by an agent inside scratch folders are untouched.
   - If a process is hard-killed mid-dispatch and you want to manually delete the workspace folder, restore write bits first:
     ```bash
     chmod -R u+w <ws>/target/.git
     ```

3. **Post-dispatch snapshot & restore (`tak/driver/frozen.py`):**
   - Works on every harness (even one without a pre-tool hook) and catches writes performed via shell commands.
   - Before each dispatch, TAK snapshots all frozen files into `.tak/guard/<label>/`. When an agent finishes (process mode) and when the dispatch closes, TAK diffs them.
   - Any modified, deleted, or added frozen file is automatically restored; the stray version is archived under `.scratch/strays/<label>/`, and moved git refs are reset.
   - If the offending unit can be uniquely attributed, it fails and retries within `max_attempts`; otherwise a warning is recorded.
   - Configure behavior via `--set guard_after=restore|warn|off` (default: `restore`).

`tak status`, `REPORT.md` (*"The guard"*), and `.tak/runlog.json` report hook denials and post-dispatch restorations separately.

### Known Boundaries of the Guard

Not covered by the guard:
- Recorded answers and TAK's internal records changed by a shell command: the hook blocks file edits to them, but the post-dispatch check does not restore them.
- Reads of `.tak/secrets.env` on a harness without a pre-tool hook (detected and logged post-hoc rather than blocked).
- Writes outside the workspace via shell commands on a harness without OS sandboxing.
- Uncommitted target working-tree edits lost to `rm` or `git clean` (which do not write inside `.git`), or edits another concurrent agent read before post-dispatch restoration ran.
- Build scripts that intentionally write into the target's `.git` (e.g., installing git hooks during package setup).

---

## Source Repository Lock

`tak init` removes write bits from git-tracked files in the source repository (leaving directories writable so caches like `__pycache__` still function), and `tak next` checks the source repository's `git status` at every step:

- If the only change is new untracked files (for example, output a script wrote next to the code), TAK moves them to `.tak/source_strays/<time>/`, records a note, and continues. Nothing is deleted.
- If a tracked file, the index, or `HEAD` changed, the run stops immediately.

Managing the lock:

- `tak report` restores original file permissions at the end of a run.
- To unlock the source repository manually at any time:
  ```bash
  tak source unlock --ws <ws>
  ```
- Active workspaces are tracked under `~/.tak/workspaces.json` (guarded by `workspaces.json.lock`) so the guard hook blocks file edits into any locked source repository on disk.

---

## Jobs & Long-Running Commands

`tak next` exposes long-running non-agent steps (CodeWiki generation, builds, test rounds, oracle recording) as **jobs**:

- **Interactive sessions:** The driver prints which job is running, launches `tak job run --ws <ws>` in the background, waits for completion, and continues automatically.
- **Headless sessions (`scripts/translate.sh`):** The driver hands the job off to the outer runner script so long builds are never hit by `claude -p` background timeouts.
- Monitor or run jobs manually:
  ```bash
  tak job status --text --ws <ws>   # current job, elapsed time, last log line
  tak job run --ws <ws>             # run the pending job in your own terminal
  ```
- Job logs live under `.tak/logs/jobs/`. Two consecutive failures of the same job stop the migration for inspection.
- If Claude Code reaps idle background jobs under memory pressure, set `CLAUDE_CODE_DISABLE_BG_SHELL_PRESSURE_REAP=1`.

---

## Human Review Checkpoints

Without `--yolo`, a migration pauses at two structured checkpoints (plus an optional third if acceptance cases need external credentials):

1. **After source analysis (`.tak/analyze/ANALYSIS.md`):** Reviews every file's role (`roles.json`) and each test suite's handling strategy (`tests.json`), surfacing low-confidence choices first.
2. **After dependency resolution (`.tak/deps/DEPS.md`):** Reviews third-party package strategies (`direct` / `shared module` / `drop`, stored in `.tak/deps/decisions/*.json`).

In an interactive session, the driver walks through the summary, applies requested edits, validates them, and advances once approved (`tak review --text --ws <ws>`). In headless runs, the runner pauses and prints the exact approve command (`tak analyze approve --ws <ws>` / `tak deps approve --ws <ws>`).
