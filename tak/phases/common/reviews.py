"""The human reviews the run stops for (the analysis, a re-split, a module's gate, the dependency decisions): which
one is pending, and how a session talks one over. Each review's own words are made by its phase (`review` of
tak/phases/analyze/analysismd.py, tak/phases/analyze/resplit_done.py, tak/phases/deps/depsmd.py, `gate_review` of
tak/phases/modules/step_modules.py); tak/phases/machine.py `review` picks by kind."""

from __future__ import annotations

from tak.run import modulesjson
from tak.run.ws import Workspace
from tak.source import analyze, deps

# How a session talks a review over with the person in it. The sessions of every agent program (Claude Code, Codex)
# run the same reviews, so the words are here, and each skill tells its session to follow what `tak review --text`
# prints. They name no driver: each skill says what going on is for its session. `{ws}` is the run's folder.
HOW = """\
How to review:
- Show the user the lines above as given (the full page is the file named on the first line), then ask the user
  plainly: "Say yes to approve, or tell me what to change." End your turn and wait for the reply.
- The user asks for a change → edit only the files named in `decisions` as asked (the one place you may edit the
  workspace; keep their schema), run `verify` (for deps: with the package you changed), then run
  `tak review --text --ws {ws}` and show the new summary. Ask again. If `verify` fails, say why and fix it with the
  user.
- The user says yes → run `approve`. If it prints `"ok": false`, show the errors and go back to talking. If it lists
  `blockers`, show them: the run will stop on them unless the user changes the decisions. Otherwise go on with the
  run.
- Never approve without the user's yes; never change a decision the user did not ask for."""


def text(r: dict, root) -> str:
    """A review as `tak review --text` prints it: what it is, its summary, the files and commands it names, and how
    to talk it over (HOW). The labels are the review's own field names, which HOW's sentences name."""
    decisions = ", ".join(r["decisions"]) or "none: nothing to edit"
    return (f"{r['why']} ({r['file']})\n\n{r['summary']}\n\ndecisions: {decisions}\nverify: {r['verify']}\n"
            f"approve: {r['approve']}\n\n" + HOW.replace("{ws}", str(root)))


def gated_module(ws: Workspace) -> str | None:
    """A repo split into modules: the first module (in the order) over config module_gate_lines, once it is done and
    until a human approves going on (`tak modules approve`); else None. It is the kit's first time at that size on
    this repo: a human sees what it cost before the other modules are spent. yolo does not skip it."""
    top = ws.top
    cap = int(top.config.get("module_gate_lines") or 0)
    if cap <= 0 or not top.modules_done:
        return None
    md = modulesjson.modules(top)
    loc = {m["id"]: m.get("loc", 0) for m in md.get("modules", [])}
    first = next((m for m in md.get("order", []) if loc.get(m, 0) > cap), None)
    if first and first in top.state["modules_done"] and top.state.get("module_gate_approved") != first:
        return first
    return None


def pending_review(ws: Workspace) -> str | None:
    """The review the run waits for now: analyze | deps | resplit | modules | None."""
    ph = ws.state["phase"]
    if ws.top.state["phase"] == "modules" and not ws.module and gated_module(ws):
        return "modules"
    if ws.config.get("yolo"):
        return None
    if ph == "analyze" and analyze.base.state(ws).get("review_at") and ws.is_done("analyze", analyze.base.UID) \
            and not analyze.base.state(ws).get("approved"):      # set once _analyze got there: drafts, split rounds done
        return "analyze"
    if ph == "resplit" and ws.is_done("resplit", f"resplit.{ws.module}") and not ws.state.get("resplit_approved"):
        return "resplit"
    if ph == "deps" and deps.state(ws).get("review_at") and not deps.state(ws).get("approved") \
            and not deps.lock_path(ws).exists():
        return "deps"
    return None
