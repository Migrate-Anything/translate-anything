---
name: status
description: Show the progress burndown of a TranslateAnything workspace (phase, receipts per phase, unfinished units, test pass rates, notes).
argument-hint: [workspace-dir]
disable-model-invocation: true
---

Run `tak status --text --advice --ws <dir>` (use `$ARGUMENTS` as the dir if given; otherwise omit `--ws` so tak
searches upward from the current directory). Print the output as-is, then one sentence on what the next
step will be, from `tak next --ws <dir>` (do NOT execute it).
