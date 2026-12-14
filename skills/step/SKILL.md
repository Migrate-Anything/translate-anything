---
name: step
description: Execute exactly one action of a TranslateAnything workspace's phase machine (for debugging or supervised runs).
argument-hint: <workspace-dir>
disable-model-invocation: true
---

Run `tak next --ws $ARGUMENTS`, print the action JSON, then execute that single action exactly as the
`/translate` driver would in an interactive session (job: print its `cmd` and `log`, run `<run> > /dev/null 2>&1`
with the Bash tool and `run_in_background: true`, wait for its completion notification without polling, and if its
exit code is not 0 run `tak job ended --exit <that exit code> --ws $ARGUMENTS`;
wait: print `why`; workflow: call the Workflow
tool with its `scriptPath` and wait: its result is passed to no command, the next `tak next` counts the tries from what the agents handed in; review: print the file and the approve command, do not approve). Afterwards print `tak status --text --ws $ARGUMENTS` and stop.
This skill explicitly instructs you to call the Workflow tool when the action is a workflow.
