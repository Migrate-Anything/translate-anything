"""The lead: one agent that owns the writing of the new code, from the skeleton until the measure says it is done.

It is the unit `master` of the phase `testfix`, sent right after the skeleton is written, and everything after it is
its own: the bodies, the build, the parts of the measure that need the new code, the failing cases. With an agent for
each part of the plan, held to its own files, a cause that lies between two parts (a function one calls and the other
never wrote, a stub that runs when the program starts) had no owner. In a repo split in modules each module has a
lead of its own, sent when its skeleton is written. It gives pieces to a team that tak runs (tak/driver/team.py) and
holds the map of who does what (tak/units/workmap.py).

When it stops is its own choice: it is not sent again. Whether the code is done then is said by tak's own numbers
(`verify`): the target builds, no stub body of the scaffold is left, no package outside the run's rules is used, every
part of the measure is in place, the last round measured the code as it is, and no case fails whose cause is the
agent's by the form it hands in (tak/testing/leftform.py). A case, or a part of the measure, that
nothing the agent may change makes pass is left with its reason, and the report prints it.

`score` is the same facts as numbers, the first the heaviest: build errors, stub bodies, parts of the measure not in
place, failing cases. The report of a run that ends unfinished prints them (tak/phases/measure/step_lead.py).

Not covered: a lead that never comes back (the watch stops only an
agent that stands still); a stub written without the scaffold's tag (the measure finds it, when a case reaches it); a
case taken out of the measure by the agent that must pass it (the report lists the files of the measure it changed).
"""
from __future__ import annotations

from tak.boundary import layout
from tak.core import checks, git
from tak.core.util import now, one_line, write_json
from tak.driver import team
from tak.phases.build.plancheck import crate_name_problems
from tak.phases.build.verify import dep_problems, stubs_left
from tak.phases.common import master
from tak.phases.measure import measure
from tak.phases.measure.loops import TESTFIX
from tak.run.build import canon
from tak.run.ws import Workspace
from tak.source import moduletree
from tak.testing import rounds
from tak.testing.target import tfiles
from tak.testing.target.targetbuild import build
from tak.units import workmap
from tak.units.plan import build_units, file_owners

PHASE, U = TESTFIX.phase, master.UID
PART = "part:"              # a part of the measure, as a name of the form: `part:<its key>`
NOT_RUN = PART + "difftest_run"     # the differential test is there and the last round ran none of it


def state(ws: Workspace) -> dict:
    return ws.state["testfix"].setdefault("lead", {})


def code_files(ws: Workspace) -> list[str]:
    """The target's code files; for a module of a split repo, without those of the modules done before it."""
    exts = tuple(ws.profile.target.exts)
    others = {f for w in ws.top.done_spaces() for f in file_owners(w) or {}} if ws.module else set()
    return [f for f in tfiles.listed(ws) if f.endswith(exts) and canon(f) not in others]


def fresh(ws: Workspace) -> bool:
    """The last round measured the target as it is now: nothing changed since the commit the round made."""
    n = master.last(ws, TESTFIX)
    if n is None:
        return False
    repo, tag = tfiles.repo(ws), ws.tag(f"test-round-{n}")
    if not git.git(repo, "rev-parse", "-q", "--verify", f"refs/tags/{tag}", check=False).strip():
        return False
    return not tfiles.status(ws) and not git.git(repo, "diff", "--name-only", tag, "HEAD", check=False).strip()


def parts_left(ws: Workspace) -> list[measure.Part]:
    return measure.todo(ws, measure.LATE)


def left_names(ws: Workspace) -> dict[str, str]:
    """What is not in place of the measure, by the name the form says it with -> in words."""
    out = {PART + p.key: p.what for p in parts_left(ws)}
    n = master.last(ws, TESTFIX)
    if n is not None and (off := rounds.difftest_off(ws, n)):
        out[NOT_RUN] = f"the differential test ran no case in round {n}: {one_line(str(off), 200)}"
    return out


def verify(ws: Workspace) -> dict:
    """`tak verify master testfix` while the lead owns the loop."""
    if Workspace.dry:                    # `tak lint` runs nothing: the form alone is read
        return master.verify(ws, TESTFIX)
    probs, tk = [], f"--ws {ws.root}"
    if names := team.unfinished(ws):
        checks.add(probs, ws, "lead.team", "team", f"{len(names)} agents of your team have not ended "
                   f"({master.some(names)}): wait for them or stop them; they end with your session", unit=U)
    res = build(ws)
    errors = 0 if res["ok"] else max(1, res["errors_total"])
    if errors:
        first = one_line(str((res.get("errors_in_scope") or [res.get("fatal") or res.get("raw_tail") or ""])[0]), 300)
        checks.add(probs, ws, "lead.build", "build", f"the new code does not build ({errors} errors; the first: {first})"
                   + (f"; `tak show {res['log']} {tk}` prints the whole output" if res.get("log") else ""), unit=U)
    stubs = stubs_left(ws, code_files(ws))
    if stubs:
        checks.add(probs, ws, "lead.stubs", "stubs", f"{sum(stubs.values())} stub bodies of the skeleton are left in "
                   f"{len(stubs)} files: " + master.some([f"{f} ({k})" for f, k in stubs.items()]), unit=U)
    for u in build_units(ws, moduletree.tree(ws)):
        probs += dep_problems(ws, u)
    for p in crate_name_problems(ws):
        checks.fail(ws, "scaffold.package_name", "build", p)
    for p in layout.rs_problems(ws):
        checks.fail(ws, "layout.draft", "build", p)
    parts = left_names(ws)
    n = master.last(ws, TESTFIX)
    if n is None:
        checks.add(probs, ws, "lead.round", "round", f"no round of the measure was run: `tak check run 0 {tk}`", unit=U)
    elif not fresh(ws):
        checks.add(probs, ws, "lead.round", "round", f"the code changed since round {n}, the last one measured: measure "
                   f"a new round (`tak check run {n + 1} {tk}`)", unit=U)
    if n is not None and (wait := TESTFIX.waiting(ws, n)):
        checks.add(probs, ws, "lead.judge", "judge", f"{len(wait)} cases of round {n} wait for a judge's score: "
                   + master.some(wait), unit=U)
    failures = len(TESTFIX.items(ws, n)) if n is not None else None
    if not probs and not _own_left(ws, n, parts):
        probs += _told(ws)
    return master.verify(ws, TESTFIX, also=parts, before=probs,
                         more={"score": [errors, sum(stubs.values()), len(parts), failures],
                               **({"build_log": res["log"]} if res.get("log") else {})})


def verify_member(ws: Workspace, uid: str) -> dict:
    """`tak verify member <unit>`: the files of the parts the lead named for this piece build and hold no stub body.
    A piece about no part of the map is judged by the lead alone: nothing here can say what it should have made."""
    m = workmap.load(ws) or {"parts": {}}
    ids = [i for i in (team.request_of(ws, uid) or {}).get("parts") or [] if i in m["parts"]]
    files = sorted({f for i in ids for f in m["parts"][i]["files"]})
    probs = []
    if miss := [f for f in files if not (ws.target / f).exists()]:
        checks.add(probs, ws, "member.files", uid, f"files of your parts are not there: {master.some(miss)}", unit=uid)
    if stubs := stubs_left(ws, files):
        checks.add(probs, ws, "member.stubs", uid, "stub bodies are left: "
                   + master.some([f"{f} ({k})" for f, k in stubs.items()]), unit=uid)
    res = build(ws, files) if files else {}
    if files and not res["scope_ok"]:
        errs = res["errors_in_scope"] or [str(res.get("fatal") or "the build did not run")]
        checks.add(probs, ws, "member.build", uid, f"your files do not build ({len(errs)} errors): "
                   + " | ".join(one_line(str(e), 300) for e in errs[:5]), unit=uid)
    return ws.write_receipt(PHASE, uid, not probs, {"errors": probs, "parts": ids,
                                                    **({"build_ok": res["ok"]} if res else {})})


def _own_left(ws: Workspace, n: int, parts: dict[str, str]) -> bool:
    """A case or a part is still the lead's to fix by its form (read as the check reads it)."""
    names = [it["key"] for it in TESTFIX.items(ws, n)] + list(parts)
    src = master.scratch_file(ws, PHASE, master.FORM)
    p = src if src.is_file() else master.form_path(ws, PHASE)
    if not names or not p.is_file():
        return bool(names)
    groups, unread = master.read_form(p)
    by = master.group_of(groups, names)
    return bool(unread) or any(master.own_kind(ws, by.get(k)) for k in names)


def _told(ws: Workspace) -> list:
    """Once, when all else is done: what tak's own measures find in the measure itself (the source cases no
    translated test answers, the entries no input reaches: tak/phases/measure/measure.py `measured`)."""
    if measure.told(ws, PHASE) is not None:
        return []
    fs, _off = measure.measured(ws)
    p = measure.found_path(ws, PHASE)
    write_json(p, {"at": now(), "told": [vars(f) for f in fs]})
    if not fs:
        return []
    shown = "\n".join(f"- `{f.id}`: {f.text}" for f in fs[:measure.FOUND_SHOWN])
    # The words of the measure's own agent for the same findings (tak/phases/measure/measure.py `verify`): a measure
    # that sees little passes code that does little, and nobody else looks at it on this way.
    return [checks.fail(ws, "measure.found", "tak's measures",
                        f"tak measured the measure and found {len(fs)} things it does not see:\n{shown}\n"
                        + (f"(the whole list: `{p}`)\n" if len(fs) > measure.FOUND_SHOWN else "")
                        + "This is the one time tak says them. Fix what you agree with, measure again, and say in "
                          "your result which ones you leave and why. Then run this check again.", unit=U)]


# ---------------------------------------------------------------- the numbers of a return
def key(score: list) -> tuple:
    """A score as it is compared: no round measured is worse than any number of failing cases."""
    return tuple(float("inf") if x is None else x for x in score)


def words(score: list | None) -> str:
    if not score:
        return "nothing measured"
    e, s, p, f = score
    return (f"{e} build errors, {s} stub bodies, {p} parts of the measure not in place, "
            + ("no round measured" if f is None else f"{f} failing cases"))


def unfinished(ws: Workspace) -> str | None:
    """Why the code is delivered unfinished, or None (tak/phases/measure/step_lead.py writes it once)."""
    return (ws.state.get("testfix") or {}).get("lead", {}).get("unfinished")


def report(ws: Workspace) -> list[str]:
    """REPORT.md, its first lines: the run ended before the code was done."""
    if not (why := unfinished(ws)):
        return []
    return ["## Not finished", "", f"**The new code is not done.** {why}", ""]
