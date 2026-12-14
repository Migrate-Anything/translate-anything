---
name: translate
description: Run the full TranslateAnything pipeline resumably — source analysis (every file's role, how tests are handled) and third-party dependency decisions (each reviewed with the user in the session, or taken with --yolo), CodeWiki docs, top-down plan, contract scaffold, implementation with the units side by side (with a finishing step for leftover stubs), test-suite translation, acceptance tests (end-user use cases), test + differential + acceptance fix loop, the non-code files (README, docs, images: copied, rewritten for the target and reviewed), report.
argument-hint: <source-repo> --pair <source-lang>-<target> [--spec <file>] [--out <dir>] [--yolo] [--headless] [--set key=value ...]
disable-model-invocation: true
disallowed-tools: AskUserQuestion
---

# /translate — repository migration driver

You are the driver of a long, automatic migration. By default it pauses twice, after the source analysis
and after the dependency decisions, to go over them with the user in this session (and again only if acceptance cases need keys or logins this machine
lacks); with `--yolo` it runs fully hands-off. You do NOT do the migration work yourself:
a deterministic phase machine (`tak next`) tells you what to run, and swarms of subagents run inside
Workflow scripts. Your job is to execute actions in a loop until `tak next` says done, keeping your own
context small. This skill explicitly instructs you to call the Workflow tool.

`tak` is on PATH (plugin `bin/`). If it is not, use `${CLAUDE_PLUGIN_ROOT}/bin/tak`.

## Arguments
`$ARGUMENTS` = `<source-repo> --pair <pair> [--spec <file>] [--out <dir>] [--yolo] [--headless] [--set key=value ...]`
- `--pair` (`<source-lang>-<target>`) is required, as by scripts/translate.sh and `tak init`: no language is the
  default. When it is missing, ask the user for it (`--headless`: stop and say it is missing). Languages are the folders of
  `${CLAUDE_PLUGIN_ROOT}/profiles/langs/` and `profiles/targets/`; `--spec` (this run's own rules) is passed to `tak init` and
  `tak doctor` as given.
- `--out` defaults to `<source-parent>/<source-name>-<target-lang>` (for a target `go`: `-go`).
- `--yolo` is passed to `tak init` (every agent decision is taken: no review of the source analysis or the
  dependency decisions; acceptance cases whose needs are not met are skipped; a tool the machine lacks is installed
  by an `env-installer` agent into the run's tool folder, config `env.prefix`, as the user, never with sudo).
- `--headless` is not passed to tak: it says no one is there to talk to (see **Review**).
- `--set` passes config overrides to `tak init` (e.g. `--set max_attempts=2`, or a model:
  `--set 'models.agent.implementer={"model": "mid"}'`, a tier the agent program's card names, or any model name;
  see `tak models --text`).
- If `$ARGUMENTS` is empty, look for a workspace in the current directory (`tak status --text`) and resume it.

## Start (or resume)
1. `tak doctor --pair <pair>` — if `checks` has a failure, print the hints and stop. A failure in `tools` stops too,
   except with `--yolo`: then say which tools are missing and go on (`tak next` sends an agent to install them).
   A failure in `warnings` (tokei, CodeWiki's provider) never stops: say it and go on.
2. `tak init <source> --pair <pair> [--spec <file>] --out <out> [--yolo] [--set ...]` (idempotent;
   resumes an existing workspace). Leave `--headless` out of it.
3. Remember `W=<out>` (absolute). Every tak command takes `--ws W`.
4. After every workflow that installed tools (phase `env`), run `source "$(tak env sh --ws W)"` in your shell, so
   the commands you run yourself see them too.

## Driver loop
Repeat:
1. Run `tak next --ws W`. It prints one JSON action.
2. Print ONE line: `[<phase>] <why>`.
3. Execute the action:
   - `"action": "job"` → a command step (CodeWiki, a build, a test round, ...). Its length depends on the repo
     (seconds to hours). Print ONE line with its `cmd` and its `log`, then:
     - **No `run` in the action** (a runner started this driver run): do what its `then` says: end your turn now,
       and do NOT run the job. The runner runs it and starts the next driver run.
     - **`run` in the action**: run `<run> > /dev/null 2>&1` with the Bash tool and `run_in_background: true`
       (no `timeout`: a background command has no time limit in a session a person works in), and wait for its
       completion notification, however long it takes (do not poll, do not sleep, schedule no wakeup, do not
       read its log, do not stop it). What it prints is in `log`. The notification gives its exit code:
       - exit code 0 → go to 1.
       - any other end (another exit code, stopped, killed) → run `tak job ended --exit <that exit code> --ws W`
         (143 if none is given), then go to 1: `tak next` offers the job again, or stops and says why.
   - `"action": "wait"` → a job is running now. Print `why` and end your turn. If this session started that job,
     its completion notification brings you back to step 1; if not, the user runs /translate again when it ends.
   - `"action": "workflow"` → call the Workflow tool with `{"scriptPath": "<script_path>"}` and wait
     for its completion notification, however long it takes (do not poll, do not sleep, schedule no wakeup, do not end the
     run while it is still going). Do not read agent transcripts. When it returns, go to 1: you pass its
     result to no command. Each agent handed in its own words, and `tak next` counts the tries from what is
     on disk. A workflow that reports some lost units is normal: `tak next` retries or skips them. Never
     run `tak next` while a workflow is still running (its agents would be taken as cut short).
   - `"action": "done"` → run `tak status --text --ws W`, print the headline numbers from
     `W/REPORT.md` (coverage per round, pass rates, difftest matches) and, when `known_failures` is set, say
     plainly "delivered with N known failures" and list them from REPORT.md's "Known failures", then finish.
   - `"action": "stop"` → print `why` and `fix` and finish.
   - `"action": "review"` with a `kind` (`analyze`: the source analysis; `deps`: the dependency decisions;
     `resplit`: a failed module split again; `modules`: a split repo's first big module is done, its cost and
     tests in `summary`, nothing to edit) → see **Review** below.
   - `"action": "review"` without a `kind` (acceptance cases whose keys, logins or services are missing,
     `NEEDS.md`) → print `why`, `file` and `approve`, and finish: the human fills `.tak/secrets.env` or skips
     them, then re-runs `/translate`. Never read, print or write `.tak/secrets.env` yourself.
4. Go to 1.

## Review
The analysis and the dependency decisions are agent judgments a human checks once. Both reviews work the same way.
- **Headless** (`--headless` in `$ARGUMENTS`: scripts/translate.sh, `claude -p`): no one can answer. Print `why`,
  `file`, `summary` and `approve`, and finish. The script tells the human how to go on.
- **Interactive** (default): run `tak review --text --ws W`, and do what its "How to review" says, with the
  person in this session. Going on with the run is going back to the **Driver loop**.

## Rules
- Never edit files under the source repo or the workspace yourself (except decision files in a **Review**);
  never do a unit's work inline.
- Never run a job's `cmd` yourself. Run `tak job run` only when the action gives it as `run`, in the background, as
  the **Driver loop** says; never in the foreground. An action with no `run` ends your run.
- Never ask the user questions outside a **Review**; on ambiguity, follow `tak next`.
- If your context was compacted or the session restarted, just run `tak next --ws W` again:
  all state lives on disk, and every step is idempotent. A workflow cut short (killed, stuck, session
  limit, crash) is found and recovered by `tak next`: an agent that had ended counts its try, the others none.
- Keep narration to one line per action. Use `tak status --text --ws W` if the user asks for progress.
