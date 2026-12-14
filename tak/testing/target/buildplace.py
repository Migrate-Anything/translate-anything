"""A failed build whose errors name no file of a unit goes to one agent that owns the whole build.

Each unit must build clean in its own files (`scope_ok`, tak/run/build.py). An error is a unit's when a reader of the
tool's format (cargo's JSON, the target profile's diag_regex) puts it in a file of that unit. Some failures name no such
file: a linker's `undefined reference`, a manifest that does not parse, Go's `import cycle not allowed`, tsc's
`error TS5058`, an error in a file no unit owns, a failure only the text reader's word search finds, or none read at
all. Such a failure is `unplaced` (build.unplaced_of): units whose files are clean still pass (their files are not shown
to cause anything), and the whole-build check that holds it (`int.ROOT` in the implement step) waits instead of spending its tries (`build.unplaced`, dispatch.waiting). A build with an error
in a unit's file is not unplaced: those errors are fixed first, and cargo's summary lines go with them.

Who fixes it: one agent, the build's master (tak/phases/common/master.py: its role, its tools, a process of its own), in the
phase `buildfix`. No unit's files can be named as the cause, so it owns every file of the target, reads the whole
output, fixes, builds as often as it chooses, may start sub agents, and says when it is done. Its check
(`verify_master`) is the build itself: the failure it was sent for is gone. A unit held to its own files cannot fix
a failure whose cause no one can place in them.

When the master fails: the build's master has the tries every unit has; when it is out of them with the failure
still there, the failure stays with the ROOT integrator (`int.ROOT`, the shared wiring: manifests, link settings, build
scripts), with a [warn], and the holding check fails with the error (`build.placed`).

The same code is the same failure. A failure's key is a hash of its error lines
(tak/run/build.py _key), but a build tool that stops at the first failing target and runs targets in parallel
(cargo `--all-targets`, make -j, gradle) prints another subset of the errors each time the same code is built. Each entry keeps the state of the code it was seen on
(`code`: the target's commit plus the bytes of every file not as committed, tak/testing/target/tfiles.py status, so the build
folders are left out, whatever the target's .gitignore says), and a failed build on code an entry was seen on is that entry,
whatever subset of errors it printed. A target that is not a git repo has no state: keys only, as before.

A holding check sends its failures back `max_attempts` times in the run, whatever their words (tak/run/budget.py, thing `build:<phase>:<holder>`). Out of sends, a new failure of that check goes straight
to the ROOT integrator, whose tries count; the check passing clears its sends.

File: <ws.tak>/build/placements.json {"next": <round>, "keys": {key: {round, why, log, errors, at, v, tried, code,
holder?, unit?, by?, state?}}}; `v` grows each time the placement changes, and a holding check's receipt records the
`v` it saw and the code it was built on.

Not covered: the master's sub agents have no record of their own; a master that changes a unit's code leaves that
unit's own checks as they were (the next whole-build check is the test); a failure the master leaves is the ROOT
integrator's, who may not be the one whose files hold the cause.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from tak.core import checks, git
from tak.core.util import now, read_json, write_json
from tak.run import budget, trust
from tak.run.ws import Workspace
from tak.source.tree import ROOT
from tak.testing.target import tfiles
from tak.units.plannames import int_id

PHASE = "buildfix"


def path(ws: Workspace):
    return ws.tak / "build" / "placements.json"


def _load(ws: Workspace) -> dict:
    d = read_json(path(ws), default={}) or {}
    d.setdefault("next", 0)
    d.setdefault("keys", {})
    return d


def entries(ws: Workspace) -> dict:
    return _load(ws)["keys"]


def entry(ws: Workspace, key: str) -> dict | None:
    return entries(ws).get(key)


def thing(phase: str, holder: str) -> str:
    """The holding check's id in the book of sends (tak/run/budget.py)."""
    return f"build:{phase}:{holder}"


def root_unit() -> str:
    return int_id(ROOT)


def _update(ws: Workspace, key: str, fn) -> dict:
    with ws.lock("build_placements"):
        d = _load(ws)
        e = d["keys"][key]
        fn(d, e)
        e["v"] = e.get("v", 0) + 1
        write_json(path(ws), d)
    return e


def code_state(ws: Workspace) -> str | None:
    """A short hash of the target's code as it is now: its commit, and the path and bytes of every file not as
    committed (build folders left out: tak/testing/target/tfiles.py). None when the target is in no git repo."""

    try:
        top = git.git(ws.target, "rev-parse", "--show-toplevel", check=False)
        head = git.git(ws.target, "rev-parse", "HEAD", check=False) if top else ""
    except Exception:  # noqa: BLE001
        return None
    if not top:
        return None
    h = hashlib.sha256(head.encode())
    own = Path(top).resolve() == tfiles.repo(ws).resolve()      # else the target is a folder of someone's repo
    for p, c in sorted((tfiles.status(ws) if own else git.status(Path(top))).items()):
        h.update(f"\0{c}\0{p}\0".encode("utf-8", "replace"))
        f = Path(top) / p
        if f.is_file():
            try:
                h.update(hashlib.sha256(f.read_bytes()).digest())
            except OSError:
                pass
    return h.hexdigest()[:16]


def same_failure(ws: Workspace, up: dict, code: str | None) -> dict:
    """`up` with the key of the entry last seen on this same code, if there is one: the same code builds to the same
    failure, whatever subset of its errors the tool printed this time."""
    if not code:
        return up
    seen = [(e.get("round", 0), k) for k, e in entries(ws).items() if e.get("code") == code]
    if not seen or (k := max(seen)[1]) == up["key"]:
        return up
    return {**up, "key": k}


def note(ws: Workspace, up: dict, code: str | None = None, holder: str = "") -> dict:
    """Record a build's unplaced failure (its latest log and words, the code it was seen on, the check that holds
    it); the entry."""
    with ws.lock("build_placements"):
        d = _load(ws)
        e = d["keys"].get(up["key"])
        if e is None:
            e = d["keys"][up["key"]] = {"round": d["next"], "why": up["why"], "tried": [], "v": 0, "at": now()}
            d["next"] += 1
        e.update(log=up.get("log"), errors=up.get("errors") or [])
        if code:
            e["code"] = code
        if holder:
            e["holder"] = holder
        if e.get("state") == "fixed":       # back after the unit that had it fixed it: a cause that is not there
            if e.get("unit") and e["unit"] != root_unit():
                e["tried"] = sorted({*e["tried"], e["unit"]})
            for k in ("unit", "by", "state", "answer"):
                e.pop(k, None)
            e["round"], d["next"] = d["next"], d["next"] + 1
            e["v"] = e.get("v", 0) + 1
        write_json(path(ws), d)
    return e


def place(ws: Workspace, key: str, unit: str, by: str, why: str, evidence: list[str] | None = None) -> dict:
    """The failure is `unit`'s now: the build's master (`by` "master"), or the ROOT integrator when the master left
    it or the check is out of sends (`by` "rule")."""
    def fn(_d, e):
        e.update(unit=unit, by=by, answer={"why": why, "evidence": list(evidence or []), "at": now()})
        e.pop("state", None)
    e = _update(ws, key, fn)
    if e.get("holder"):                     # one send of the holding check's failures (none counted when out)
        budget.send(ws, e["holder"], unit, state=e.get("code"))
    if unit != root_unit():                 # fresh tries for this failure: a new fact, not the unit's old work
        ws.reset_tries(PHASE, unit)
        ws.receipt_path(PHASE, unit).unlink(missing_ok=True)
    return e


def mark_fixed(ws: Workspace, key: str) -> None:
    _update(ws, key, lambda _d, e: e.update(state="fixed"))


def mark_tried(ws: Workspace, key: str, unit: str) -> None:
    def fn(d, e):
        e["tried"] = sorted({*e.get("tried", []), unit})
        for k in ("unit", "by", "answer", "state"):
            e.pop(k, None)
        e["round"], d["next"] = d["next"], d["next"] + 1
    _update(ws, key, fn)


def open_for(ws: Workspace, unit: str) -> dict:
    """{key: entry} of the failures placed on `unit` and not fixed yet."""
    return {k: e for k, e in entries(ws).items() if e.get("unit") == unit and e.get("state") != "fixed"}


def holds(ws: Workspace, key: str) -> bool:
    """The failure waits for another agent: the build's master has not been sent yet, or has not finished its fix
    (the ROOT integrator holds a failure itself)."""
    e = entry(ws, key)
    if e is None:
        return False
    u = e.get("unit")
    return u is None or (u != root_unit() and e.get("state") != "fixed")


# ---------------------------------------------------------------- the holding check
def gone(ws: Workspace, key: str | None) -> None:
    """A whole-build check saw the build pass (`key` None) or fail with another failure: each failure placed on a
    unit and not fixed yet that is not in this build is fixed."""
    if not path(ws).exists():
        return
    with ws.lock("build_placements"):
        d = _load(ws)
        hit = False
        for k, e in d["keys"].items():
            if k != key and e.get("unit") and e.get("state") != "fixed":
                e["state"], e["v"], hit = "fixed", e.get("v", 0) + 1, True
        if hit:
            write_json(path(ws), d)


def _words(e: dict) -> str:
    errs = "\n".join(e.get("errors") or [])[:1500]
    return f"\n```\n{errs}\n```" if errs else ""


def holder_problems(ws: Workspace, res: dict, phase: str, holder: str) -> tuple[list, dict]:
    """The errors of a whole-build check (`holder` of `phase`: int.ROOT) on a failed build, and what its
    receipt records ({"placement": {key, v, code}}). A build that is not unplaced: ([], {}), the caller says "build
    errors"."""
    t = thing(phase, holder)
    up = res.get("unplaced")
    if not up:
        if res.get("ok"):
            gone(ws, None)
            budget.clear(ws, t)
        return [], {}
    code = code_state(ws)
    up = same_failure(ws, up, code)
    gone(ws, up["key"])
    e = note(ws, up, code, t)
    key = up["key"]
    if e.get("unit") is None and budget.out(ws, t):     # sent back as often as a run allows: to ROOT
        trust.record(ws, phase, t, [f"{up['why']}: {(e.get('errors') or [''])[0][:300]}", budget.went(ws, t)],
                     next="its build failures go to the ROOT integrator, with no agent for the whole build first",
                     kind="build.sent_back")
        e = place(ws, key, root_unit(), by="rule", why=f"the failures of {holder}'s check were sent back "
                                                       f"{ws.config['max_attempts']} times")
    rec = {"placement": {"key": key, "v": e["v"], **({"code": code} if code else {})}}
    show = f"`tak show {key} --ws {ws.top.root}`"
    u = e.get("unit")
    if holds(ws, key):
        # The words a holding check's agent reads while it waits. Changed with the rule, no error behind it: they
        # named the failure-router, which is gone.
        why = ("one agent that owns the whole build is fixing it now (phase "
               f"{PHASE}); your try is not counted" if u else
               "it goes to one agent that owns the whole build; your try is not counted")
        return [checks.fail(ws, "build.unplaced", key,
                            f"the build fails and no error it reads is in a file of a unit ({up['why']}; {show}): "
                            f"{why}")], rec
    a = e.get("answer") or {}
    said = f" {a['why'][:1].upper()}{a['why'][1:]}: it is the ROOT integrator's (the shared wiring)." \
        if a.get("why") else " It is the ROOT integrator's (the shared wiring)."
    return [checks.fail(ws, "build.placed", key, f"the build fails with an error that names no file of a unit, "
                                                 f"placed on {u} ({show}).{said}{_words(e)}")], rec


def unit_problems(ws: Workspace, uid: str, res: dict) -> list:
    """`buildfix`: the failure the unit was sent for is gone from the build."""
    up = res.get("unplaced")
    got = same_failure(ws, up, code_state(ws))["key"] if up else None
    probs = []
    for key in open_for(ws, uid):
        if key == got:
            probs.append(checks.fail(ws, "build.placed", key,
                                     f"the build still fails with the error you were sent for (`tak show {key} --ws "
                                     f"{ws.top.root}`): {(entry(ws, key) or {}).get('errors', [''])[0][:400]}"))
    return probs


# ---------------------------------------------------------------- briefs
def brief_section(ws: Workspace, uid: str) -> str:
    """The failures left with the ROOT integrator (its own check: int.ROOT): their words, log, reason."""
    es = open_for(ws, uid)
    if not es:
        return ""
    out = ["\n### Build failures placed on you\n",
           # Changed with the rule, no error behind it: the sentence said the failure-router had placed each one,
           # and there is no failure-router any more.
           ("The build fails with errors that name no file of a unit. They are yours now: tak checks your fix by "
            "building again, and the failure must be gone.\n")]
    for k, e in es.items():
        a = e.get("answer") or {}
        out.append(f"- `{k}`: the whole output: `tak show {k} --ws {ws.top.root}`"
                   + (f"; why it is yours: {a['why']}" if a.get("why") else "") + _words(e) + "\n")
    return "".join(out)
