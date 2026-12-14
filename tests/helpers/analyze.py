"""Helpers of test_analyze.py that other test files use too."""

from conftest import configure, hand_in

from helpers import flow
from helpers.actions import units_of
from tak.cli import main
from tak.core.util import write_json
from tak.run import modulesjson
from tak.source import analyze


def nxt(ws, place=True):
    """`tak next` (helpers/flow.py); a test-placer dispatch answered by the rows' facts (place_by_facts), a test-judge
    one by agreeing with the suites."""
    return flow.nxt(ws, place, answers=(place_by_facts, agree_on_suites))


def place_by_facts(ws, a) -> bool:
    """A test-placer dispatch: a fake agent places each row by its facts (the one module of its folder's code, else
    the module whose names it uses most, else the module last in the order; a kept suite's file of none: no module),
    citing line 1 of a file it places and of a code file of the module (a line without the name is advice only),
    checks and returns. False for any other action."""
    if a.get("action") != "workflow":
        return False
    us = units_of(a)
    if not us or any(u.get("agent") != "test-placer" for u in us):
        return False
    md = modulesjson.modules(ws)
    code = {m["id"]: next((f for f in m.get("paths") or [] if (ws.source / f).is_file()
                           and (ws.source / f).read_text(errors="replace").strip()), None)
            for m in md.get("modules", [])}
    for u in us:
        for r in analyze.owners.batch_rows(ws, u["id"]):
            fx = r.get("facts") or {}
            fc, uses = fx.get("folder_code") or {}, fx.get("uses") or {}
            mod = (next(iter(fc)) if len(fc) == 1 else next(iter(uses), None)) or (md.get("order") or [None])[-1]
            if r["kind"] == "keep" and not uses and len(fc) != 1:
                mod = None
            ev = [f"{r['files'][0]}:1"] + ([f"{code[mod]}:1"] if mod and code.get(mod) else [])
            analyze.owners.assign(ws, mod or "none", r["files"], "", "the fake placer reads the row's facts",
                                  "x", ev)
        analyze.owners.verify(ws, u["id"])
    hand_in(ws, a["label"])
    return True


def agree_on_suites(ws, a) -> bool:
    """A test-judge dispatch on the suites the analyst did not keep: a fake judge agrees with
    each, checks and returns. False for any other action (a test of the review answers it itself)."""
    if a.get("action") != "workflow":
        return False
    us = units_of(a)
    if [u["id"] for u in us] != [analyze.suitereview.UID] or us[0].get("agent") != "test-judge":
        return False
    write_json(analyze.suitereview.answer_path(ws), {"suites": [
        {"path": p, "verdict": "agree", "reason": "the fake suite tests internals"}
        for p in analyze.suitereview.to_review(ws)]})
    analyze.suitereview.verify(ws)
    hand_in(ws, a["label"])
    return True


def fresh(w):
    """The fixture workspace as `tak init` left it: the analysis still to do."""
    w.state["analyze"] = {}
    w.state["phase"] = "analyze"
    w.save()
    w._state = None
    return w


ROLES = {"entries": [
    {"path": "src/", "role": "migrate", "reason": "the calculator", "confidence": "high"},
    {"path": "tests/", "role": "test", "reason": "its tests", "confidence": "high"},
    {"path": "Makefile", "role": "build", "reason": "builds it", "confidence": "high"},
]}


SUITES = {"suites": [{"path": "tests/", "lang": "c", "drives": "api", "strategy": "translate",
                      "reason": "unit tests of eval", "confidence": "medium"}]}


def answer(w, roles=ROLES, suites=SUITES, libraries=None):
    write_json(analyze.base.roles_path(w), {"found": [], **roles})
    write_json(analyze.base.tests_path(w), suites)
    write_json(analyze.base.libraries_path(w), {"libraries": libraries or []})
    return main(["verify", "analyze", "--ws", str(w.root)])


def drafts(w, check: str, phase: str = "analyze", uid: str = "analyze") -> str:
    """The advice of the lint check `check` on a unit's last answer (never an error: tak/core/checks.py): their
    texts, joined; "" when none."""
    r = w.top.receipt(phase, uid) or {}
    return "\n".join(d["text"] for d in r.get("lint") or [] if d["check"] == check)


SPLIT = {"groups": [
    {"id": "core", "parts": ["src/core/"], "purpose": "lexer, parser, evaluator", "reason": "the library",
     "confidence": "high"},
    {"id": "cli", "parts": ["src/cli/"], "purpose": "the program", "reason": "only calls the library",
     "confidence": "high"}]}


def split_repo(tmp_path, texts: dict[str, str], roles: dict, suites: dict, pair="fake-rust",
               budget=100):
    """A repo of these files (path -> text), its analysis passed (roles, suites), over the module budget: the split
    rounds come next."""
    import tak.run.ws as mws
    src = tmp_path / "repo"
    for f, text in texts.items():
        (src / f).parent.mkdir(parents=True, exist_ok=True)
        (src / f).write_text(text)
    assert main(["init", str(src), "--pair", pair, "--out", str(tmp_path / "out"), "--set", "max_attempts=2"]) == 0
    w = fresh(mws.Workspace(tmp_path / "out"))
    configure(w, analyze={"module_budget": budget}, acceptance={"kind": "off"})
    main(["analyze", "facts", "--ws", str(w.root)])
    nxt(w)
    assert answer(w, roles, suites) == 0
    return w
