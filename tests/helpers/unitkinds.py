"""The answers of the table of unit kinds, in a form two tables can be compared by: for a (phase, unit id), which
function writes the brief and which checks the answer, said by what the function is (its name, or for a lambda the
names it uses, each read as the thing it stands for), not by where a table keeps it.

The ids: the samples of every kind (tests/phases/test_brief_kinds.py SAMPLES) and, around every prefix and whole id
the tables match on, the neighbours a wrong rule would take (one letter more, one less, a dot, another case)."""

from __future__ import annotations

import dis
import json
import types

from tak.phases.common.master import Loop

PHASES = ("analyze", "env", "gen", "deps", "plan", "boundary", "decide", "scaffold", "implement", "review",
          "buildfix", "testfix", "intfix", "wirefix", "measure", "tests", "integrate", "resplit", "wire",
          "materials", "deliver")
ODD = ("nophase", "docs", "modules", "")
ROUNDS = ("", "3")
VERB_IDS = (None, "", "source", "target", "consolidate", "list", "suites", "analyze", "x", "testfix", "tests",
            "measure", "buildfix", "intfix", "wirefix", "ROOT", "root")


def ids(constants: list[str], samples: list[str]) -> list[str]:
    out = {"", "x", "ROOT", "Lexer", "master", "int.ROOT", *samples}
    for c in constants:
        out |= {c, c + "x", c + ".x", c[:-1], "x" + c, c.rstrip("."), c.upper(), c + c, c + "1", "." + c}
    return sorted(out)


def _said(v) -> str:
    if isinstance(v, types.ModuleType):
        return v.__name__
    if isinstance(v, Loop):
        return f"Loop:{v.phase}"
    if isinstance(v, (types.FunctionType, type)):
        return f"{v.__module__}.{v.__qualname__}"
    return repr(v)


def said(fn) -> str | None:
    """What a builder or a check is: a named function's name; a lambda's code said by what it loads, in order: a
    global read as the thing it stands for (a module, a function, a loop), an attribute by its name, a constant, a
    default. `loops.loop("testfix")` with the phase bound as a default and the loop itself are said alike."""
    if fn is None:
        return None
    if fn.__name__ != "<lambda>":
        return _said(fn)
    out = []
    for ins in dis.get_instructions(fn):
        if ins.opname == "LOAD_GLOBAL":
            out.append(_said(fn.__globals__[ins.argval]) if ins.argval in fn.__globals__ else ins.argval)
        elif ins.opname in ("LOAD_ATTR", "LOAD_METHOD"):
            out.append("." + ins.argval)
        elif ins.opname == "LOAD_CONST" and ins.argval is not None and not isinstance(ins.argval, types.CodeType):
            out.append(repr(ins.argval))
    text = " ".join(out)
    if fn.__defaults__:                                 # loops.loop(_p), _p="testfix"
        text = text.replace("tak.phases.loops .loop", f"Loop:{fn.__defaults__[0]}")
    return "λ " + text


def packed(answers: dict[tuple[str, str], dict]) -> dict:
    """{phase: {answer as text: "id id ..."}}: a small file for many pairs (no id holds a blank). The answer most
    ids of a phase get is written once, for "*": every id not named."""
    out: dict[str, dict[str, list[str]]] = {}
    for (phase, uid), a in sorted(answers.items()):
        assert " " not in uid
        out.setdefault(phase, {}).setdefault(json.dumps(a, sort_keys=True), []).append(uid or "''")
    packed_ = {}
    for ph, by in out.items():
        most = max(by, key=lambda a: (len(by[a]), a))
        packed_[ph] = {a: ("*" if a == most else " ".join(us)) for a, us in by.items()}
    return packed_


def written(data: dict) -> str:
    """The golden file's text: one line an answer of a phase."""
    lines = []
    for name in sorted(data):
        lines.append(json.dumps(name) + ": {")
        phases = sorted(data[name])
        for ph in phases:
            lines.append(" " + json.dumps(ph) + ": {")
            rows = sorted(data[name][ph].items())
            lines += ["  " + json.dumps(a) + ": " + json.dumps(us) + ("," if i < len(rows) - 1 else "")
                      for i, (a, us) in enumerate(rows)]
            lines.append(" }" + ("," if ph != phases[-1] else ""))
        lines.append("}" + ("," if name != max(data) else ""))
    return "{\n" + "\n".join(lines) + "\n}\n"
