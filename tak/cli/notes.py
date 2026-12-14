"""What an agent writes into the run's books or reads from them while it works: its last words (say), the logs tak
saved (show), a wrong recipe (recipe), the placing of test files (place). Apart from `agent`, so that these light
calls load few modules: `tak say` ends every agent."""

from __future__ import annotations

import json
import sys

from tak.cli import ws_of
from tak.core import logs
from tak.core.util import TakError, emit
from tak.driver import dispatch
from tak.run import recipewrong
from tak.source import analyze


def cmd_show(a, ws):
    """The whole output of something tak ran (tak/core/logs.py `show`), by failure key or log id, numbered."""
    hits = [e for e in logs.find(ws, a.what, a.round) if not a.unit or e.get("unit") == a.unit]
    if a.list:
        emit([{k: e.get(k) for k in ("id", "key", "kind", "round", "unit", "cmd", "exit", "bytes", "at")}
              for e in hits])
        return
    print(logs.show(a.what, a.round, hits, a.lines, a.grep, a.context, a.head, a.tail), end="")


def cmd_say(a, ws):
    """`tak say <phase> <unit>`: an agent's last step, its words on stdin as JSON (tak/driver/dispatch.py `say`)."""
    text = sys.stdin.read().strip()
    form = ('{"summary": "<one or two sentences on what was done>", "blockers": ["<what stopped you>", ...], '
            '"hints_ignored": [{"hint": "<id>", "part": "<optional>", "why": "<one sentence>"}, ...]}')
    try:
        words = json.loads(text) if text else None
    except ValueError as e:
        raise TakError(f"what you say on stdin is not JSON ({e}): pass {form}") from e
    if not isinstance(words, dict):
        raise TakError(f"what you say on stdin is not a JSON object: pass {form}")
    emit(dispatch.say(ws, a.phase, a.unit, words))


def cmd_recipe(a, ws):
    """`tak recipe wrong <side>`: a unit says a command of the frozen recipe is wrong or missing for its work; the
    recipe-writer opens the recipe again (tak/run/recipewrong.py)."""
    emit(recipewrong.report(ws, a.side, a.key, a.why, a.evidence, a.unit, a.run or ""))


def cmd_place(a):
    """`tak place assign <module|none> ...`: the test-placer places test files of its batch."""
    if not a.module:
        raise TakError("tak place assign <module|none> ...")
    emit(analyze.owners.assign(ws_of(a), a.module, a.files, a.match, a.why, a.name, a.evidence))
