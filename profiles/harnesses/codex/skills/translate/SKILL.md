---
name: translate
description: Run a TranslateAnything migration from this Codex session — start the kit's runner (its agents run as Codex processes), wait for it, and go over its reviews (the source analysis, the dependency decisions) with the user.
---

# translate — start a migration, wait for it, review it with the user

You do NOT do the migration work. The kit's runner (`scripts/translate.sh`) does: it asks the kit's phase machine what
comes next and starts every agent itself, each a `codex exec` process. Your job: start the runner, wait for it, and
when it stops for a review, go over the review with the user.

## The kit
`K` is the kit's folder: run `sh <the folder of this SKILL.md>/kit`, it prints `K`. `tak` is `K/bin/tak`: wherever a
line you read says `tak ...`, run `K/bin/tak ...` (the kit's `bin/` is not on this session's PATH).
Run every command of `K` outside the sandbox (`sandbox_permissions: "require_escalated"`, with `prefix_rule`
`["K/bin/tak"]` or `["K/scripts/translate.sh"]`, so the user approves each once): the run's agents need the network
and write in the run's folder and in the user's caches.

## Arguments
What the user wrote after the skill's name: `<source-repo> --pair <source-lang>-<target> [--out <dir>] [--spec <file>]
[--yolo] [--set key=value ...]`.
- `--pair` is required: when it is missing, ask the user for it. Languages are the folders of `K/profiles/langs/` and
  `K/profiles/targets/`.
- `--out` defaults to `<source-parent>/<source-name>-<target-lang>` (for a target `go`: `-go`). `W` is that folder,
  absolute.
- Nothing given: the run of the current folder. `K/bin/tak status --ws .` prints its `source` and `pair`; `W` is
  that folder.

## Start (or resume)
Run `K/scripts/translate.sh <source> W --pair <pair> --harness codex [--spec <file>] [--yolo] [--set ...]`. It
returns at once: the runner goes on by itself, in a session of its own, and writes `W.log`. The same command resumes
a run. If it says another run holds the lock, the runner is already going: go to **Wait**.

## Wait
Run `K/bin/tak run wait --ws W --minutes 60 --text`. It prints nothing until the runner stops or the hour is up.
While it runs, poll it with an empty `write_stdin` and `yield_time_ms` 300000, never shorter: each poll costs a turn.
Do not read the log, do not stop it. Its first line says where the run is:
- `state: running` → run the wait again.
- `state: ready` → nothing holds the run (a review approved, a runner stopped): **Start** again, then **Wait**.
- `state: review` → see **Review**.
- `state: needs` → acceptance cases need keys, logins or services: print its lines and finish. The user fills
  `W/.tak/secrets.env` or skips them, then calls this skill again. Never read, print or write `secrets.env` yourself.
- `state: done` → print its lines and the headline numbers of `W/REPORT.md` (coverage per round, pass rates,
  difftest matches). With known failures, say plainly "delivered with N known failures" and list them from
  REPORT.md's "Known failures". Finish.
- `state: stop_after` or `state: stopped` → print its lines (why, and what to do) and finish.

## Review
The lines after `state: review` are what `tak review --text --ws W` prints. Do what its "How to review" says, with
the user. Going on with the run is **Start** again (the same command), then **Wait**.

## Rules
- Never edit files under the source repo or `W` yourself, except the decision files of a review; never do a unit's
  work.
- Never run `tak next`, `tak run` or a job yourself: the runner does.
- Never ask the user questions outside a review.
- If your context was compacted or the session restarted, run the wait again: all the run's state is on disk.
- Stop the run only when the user asks: `kill` the pid the start printed. The start command resumes it.
- Keep narration short: one line per wait.
