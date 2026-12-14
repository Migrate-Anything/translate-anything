"""A failing case, asked of the old code once more: `tak check again <n>`.

The answer of a test (a kept suite's case, a difftest case, a corpus group, an acceptance case) is a run of the OLD
code, written once, after two equal runs. Two equal runs on one day do not make the answer true on another: an output
with a time, a progress line or a load-dependent line can be the same twice and differ the third time. An agent that
makes the new code give an answer the old code itself no longer gives fixes an error that is not there.

So the agent that owns the fix loop (tak/phases/common/master.py) may ask: `tak check again <n>` runs each failing case of
round n that has a recorded answer on the old code again, compares what it gives with the recorded answer the way
the case's kind compares it, and prints the cases the old code now answers otherwise, each with both outputs. What to
do with such a case is the agent's: make the case steady (a `normalize` rule, another input), or answer it as one
that cannot run, and record its answer again with the tak command that asks the old code (its brief names them).
Nothing is held back, sent anywhere or remembered here: the command says what the old code says now.

Each kind with a recorded answer gives the run, in its own module (its `engine` in tak/testing/kinds.py: it knows how
its answer is stored and run):
  source_recheck(ws, items, seen=None) -> {key: None | NO_ANSWER | {"why": ..., "old": ..., "new": ...}}
        the old code run again on these items' cases; None: it gave the recorded answer again, or tak could not tell
        (no built source copy); NO_ANSWER: the run gave nothing to compare (answers.no_run: it timed out, could not
        start). `seen(key, verdict)` is called as soon as a key's verdict is known.

Not covered: a case that passes on the new code is not asked (its answer may be as unsteady, and nobody looks); the
old code is asked once, so a case that differs one run in ten is mostly called steady.
"""

from __future__ import annotations

from tak.core import logs
from tak.core.util import now
from tak.run.ws import Workspace
from tak.testing import kinds

NO_ANSWER = "no_answer"
SHOWN = 1500            # characters of each output a verdict keeps (the whole one: the logs `tak show` prints)


def _late(ws: Workspace, r: int) -> list[dict]:
    """The cases a kind names that gave no answer in round r (a difftest case flaky in the round): asked too."""
    return [x for m in kinds.engines().values() if hasattr(m, "late_items") for x in m.late_items(ws, r)]


def again(ws: Workspace, r: int, items: list[dict]) -> dict:
    """`tak check again <r>`: round r's failing cases (`items`) with a recorded answer, run on the old code once more.
    {"round", "asked", "same", "answers_otherwise": {key: {why, old, new}}, "no_answer": [keys]}. A kind whose run
    could not start is said (`could_not_ask`) and its cases are in no list."""
    mods = kinds.engines()
    todo: dict[str, list[dict]] = {}
    for it in [*items, *_late(ws, r)]:
        if it.get("kind") in mods:
            todo.setdefault(it["kind"], []).append(it)
    out: dict = {"round": r, "asked": sum(len(v) for v in todo.values()), "same": 0, "answers_otherwise": {},
                 "no_answer": []}
    with ws.lock("recheck"):
        for kind, its in todo.items():
            got: dict[str, object] = {}

            def seen(key: str, f, got=got) -> None:
                if key in got:
                    return
                got[key] = f
                print(f"[{now()}] {key}: " + ("the old code answers otherwise" if f and f != NO_ANSWER else
                                              "no answer to compare" if f == NO_ANSWER else "the same answer"),
                      flush=True)

            try:
                res = mods[kind].source_recheck(ws, its, seen=seen)
            except Exception as e:  # noqa: BLE001  (a run that cannot start is no verdict on any case)
                out.setdefault("could_not_ask", {})[kind] = f"{type(e).__name__}: {str(e)[:300]}"
                continue
            for it in its:              # the keys the engine said nothing of through `seen`
                seen(it["key"], (res or {}).get(it["key"]))
            for key, f in got.items():
                if f == NO_ANSWER:
                    out["no_answer"].append(key)
                elif f:
                    out["answers_otherwise"][key] = {k: logs.excerpt(str(v), SHOWN) for k, v in f.items()
                                                     if k in ("why", "old", "new")} if isinstance(f, dict) \
                        else {"why": str(f)[:SHOWN]}
                else:
                    out["same"] += 1
    return out
