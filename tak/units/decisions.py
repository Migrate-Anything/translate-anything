"""Program-wide decisions: what ROOT's plan decides once for the whole program, checked and reviewed.

ROOT writes its own list of decisions in every run of the whole repo. The source language's profile may raise
questions (`[[decisions]]` of profiles/langs/<lang>/lang.toml: the id, the question, what the language itself says,
what to look for; a drafted profile has the COMMON ids): they are hints, and one left unanswered is advice.

Flow:
  plan        ROOT's sidecar lists its decisions: {"id", "answer", "source": ["<file>:<line>"] | "absent": "<what
              was searched>", "spec": ["<spec file>:<line>"] | "spec_silent": "<what was searched>"} (the spec part
              only when the run has a spec). `verify plan` checks each entry reads and each cited line exists. Every
              node with code lists the ids it relies on: "decisions_used". Every brief that writes or fixes code
              shows ROOT's answers word for word (render), not a copy.
  review      once ROOT's plan passes, a decision-reviewer reads each answer next to the lines it cites, the spec
              and the source, and writes ok or conflict (why, evidence lines) to .tak/decisions/draft/review.json;
              `tak verify decide decisions.review` checks it and keeps it in .tak/decisions/review.json. A conflict
              sends ROOT's planner back (phase `decide`, unit ROOT) with the reviewer's words: it changes the answer
              or says why it stands (`kept_because`), once. Nobody reads it again: each finding is a warning line
              with ROOT's answer and words.

Once the review is done the answers stand: the one agent of the fix loop owns every file of the target, and no unit
fixes code after implement, so no unit reports a decision that blocks a fix and no decision sends code back.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from tak.core import checks, evidence
from tak.core.util import now, one_line, read_json, write_json
from tak.run.ws import Workspace
from tak.source.tree import ROOT
from tak.units.plan import load_sidecar

PHASE = "decide"
REVIEW = "decisions.review"
COMMON = ("text", "alloc", "ownership", "errors", "globals", "threads", "absent")
VERDICTS = ("ok", "conflict")


def ddir(ws: Workspace) -> Path:
    return ws.tak / "decisions"


def review_draft(ws: Workspace) -> Path:
    return ddir(ws) / "draft" / "review.json"


def review_path(ws: Workspace) -> Path:
    return ddir(ws) / "review.json"


def history_path(ws: Workspace) -> Path:
    return ddir(ws) / "history.json"


# ---------------------------------------------------------------- the questions and the answers
def questions(ws: Workspace) -> list[dict]:
    return list(ws.profile.decisions or [])


def active(ws: Workspace) -> bool:
    """A run of the whole repo: ROOT writes its program-wide decisions, whatever the profile asks (its questions
    are hints). A module of a split repo has its own ROOT: not covered."""
    return not ws.module


def answers(ws: Workspace) -> list[dict]:
    a = (load_sidecar(ws, ROOT) or {}).get("decisions")
    return [d for d in a if isinstance(d, dict) and d.get("id")] if isinstance(a, list) else []


def by_id(ws: Workspace) -> dict[str, dict]:
    return {d["id"]: d for d in answers(ws)}


def _spec(ws: Workspace) -> Path | None:
    p = ws.profile.spec_path
    return p if p and p.exists() else None


def ref_problem(ws: Workspace, ref, where: tuple[str, ...] = ("source", "spec", "target")) -> str | None:
    """A reference is `<file>:<line>` or `<file>:<first>-<last>`, the file one of `where`, the lines in it
    (tak/core/evidence.py)."""
    return evidence.problem(ws, ref, where)


def _refs(d: dict, key: str) -> list:
    v = d.get(key)
    return v if isinstance(v, list) else [v] if isinstance(v, str) and v else []


def root_problems(ws: Workspace, sc: dict) -> list[str]:
    """ROOT's own list of decisions, as the steps after read it (`decisions.shape`): a list of entries, each a new
    id with an answer, the lines it cites there. The rest is advice: an answer of a few words or with no lines and
    no "absent", a run's spec not looked at (`decisions.form`)."""
    if not active(ws):
        return []
    ds = sc.get("decisions")
    ds = [] if ds is None else ds
    if not isinstance(ds, list):
        return [checks.fail(ws, "decisions.shape", ROOT, '"decisions" is a list of ROOT\'s program-wide decisions: '
                            '[{"id", "answer", "source" | "absent"}, ...]')]
    errs: list[str] = []
    seen: set[str] = set()
    spec = _spec(ws)
    for d in ds:
        if not isinstance(d, dict) or not isinstance(d.get("id"), str) or not d["id"].strip():
            errs.append(checks.fail(ws, "decisions.shape", ROOT, f'decisions: each entry needs an "id": {d!r:.80}'))
            continue
        i = d["id"]
        if i in seen:
            errs.append(checks.fail(ws, "decisions.shape", i, f"decisions[{i}]: answered twice (one entry per id)"))
        seen.add(i)
        if not isinstance(d.get("answer"), str) or not d["answer"].strip():
            errs.append(checks.fail(ws, "decisions.shape", i, f'decisions[{i}]: "answer" says what the whole program '
                                                              "does"))
        elif len(d["answer"].strip()) < 20:
            checks.fail(ws, "decisions.form", i, f'decisions[{i}]: "answer" is a few words; say what the whole '
                                                 "program does (a sentence or more)", unit=ROOT)
        src = _refs(d, "source")
        if not src and not (isinstance(d.get("absent"), str) and d["absent"].strip()):
            checks.fail(ws, "decisions.form", i, f'decisions[{i}]: no "source" lines and no "absent": the reviewer '
                                                 "reads the lines an answer rests on", unit=ROOT)
        errs += [checks.fail(ws, "decisions.shape", i, f"decisions[{i}].source: {e}")
                 for r in src if (e := ref_problem(ws, r, ("source",)))]
        sp = _refs(d, "spec")
        if spec and not sp and not (isinstance(d.get("spec_silent"), str) and d["spec_silent"].strip()):
            checks.fail(ws, "decisions.form", i, f'decisions[{i}]: this run has a spec ({spec}): "spec" lines that '
                                                 'bear on it, or "spec_silent": what you searched it for', unit=ROOT)
        errs += [checks.fail(ws, "decisions.shape", i, f"decisions[{i}].spec: {e}")
                 for r in sp if (e := ref_problem(ws, r, ("spec",)))]
    if (used := sc.get("decisions_used")) is not None and (not isinstance(used, list) or set(used) - seen):
        errs.append(checks.fail(ws, "decisions.shape", ROOT, "decisions_used: list ids of ROOT's own decisions "
                                                             f"({', '.join(sorted(seen))})"))
    return errs


def used_problems(ws: Workspace, node: str, sc: dict) -> list[str]:
    """A node with code says which of ROOT's decisions it relies on (`decisions_used`): its units read those word for
    word, the others in a line each."""
    if not active(ws):
        return []
    have = set(by_id(ws))
    if not have:
        return []                          # ROOT not answered yet (an old plan, or ROOT itself failing)
    used = sc.get("decisions_used")
    has_code = bool(sc.get("owned_files") or sc.get("units"))
    if used is None:                       # advice: without the list every unit of the node reads them all in full
        if has_code:
            # The advice does not say the node is planned again when a decision changes: a decision changed after the
            # code is written sends nothing back.
            checks.fail(ws, "decisions.used", node, '"decisions_used": list the ids of ROOT\'s program-wide decisions '
                        f'this node\'s code relies on ({", ".join(sorted(have))}; [] when none); without it every '
                        "unit of the node reads all of them in full", unit=node)
        return []
    if not isinstance(used, list) or not all(isinstance(x, str) for x in used):
        return [x for x in [checks.fail(ws, "decisions.shape", node, '"decisions_used" must be a list of decision ids',
                                        unit=node)] if x]
    for x in used:
        if x not in have:
            checks.fail(ws, "decisions.used", node,
                        f'decisions_used: "{x}" is not one of ROOT\'s decisions ({", ".join(sorted(have))})', unit=node)
    return []


# ---------------------------------------------------------------- what the briefs show
SHORT = 100                  # characters of an answer shown for a decision the unit's node does not list


def shown_for(ws: Workspace, node: str) -> set[str] | None:
    """The decisions a unit's brief shows word for word: the ones its node lists in `decisions_used`. None when
    the node has no list (a node planned before the list, wiring only): its brief shows all of them, as a brief
    that knows nothing of the unit does. An id that is no decision any more shows nothing."""
    used = (load_sidecar(ws, node) or {}).get("decisions_used")
    if not isinstance(used, list):
        return None
    return {str(x) for x in used}


def _decided(title: str) -> str:
    """The head of the decisions part of a brief (render)."""
    return (f"\n## {title}\nROOT decided these once for the whole program; every unit follows them (they win over a "
            "contract that says otherwise; a signature the run's spec pins wins over them). "
            # No sentence asks the unit to report a wrong decision: no unit fixes code after implement, and no such
            # report is taken.
            "Where one is wrong for the code in front of you, do not work around it in your files: say where and why "
            "in your result.\n")


def render(ws: Workspace, title: str = "Program-wide decisions (ROOT's plan; every unit follows them)",
           used: Iterable[str] | None = None) -> str:
    """ROOT's answers for every brief that writes or fixes code (one source, no copy). `used` None: all of them, word
    for word (a planner, who chooses what its node relies on). Else the ones in `used` word for word and each
    other one in a line (its id and question), with where all of them are in full: a unit follows them all, and
    reads in full the ones its code relies on (in real runs the whole list was 7 to 10 KB of every such brief)."""
    if not active(ws) or not (ds := answers(ws)):
        return ""
    asks = {q["id"]: q["ask"] for q in questions(ws)}
    if used is not None and (rest := [d for d in ds if d["id"] not in set(used)]):
        full = [d for d in ds if d["id"] in set(used)]
        s = [_decided(title)]
        if full:
            s.append("The ones your node's plan says its code relies on (`decisions_used`), word for word:\n")
            s += [_line(d, asks) for d in full]
        s.append(("The others, in short" if full else "Your node's plan lists none of them as relied on; in short")
                 + f" (each one's full answer and the lines it rests on: key `decisions` of `{ws.plan_json(ROOT)}`; "
                 "read the one your code comes near before you write that code):\n")
        s += [f"- `{d['id']}`: " + (asks[d["id"]] if d["id"] in asks else
                                    _cut(one_line(str(d.get("answer", ""))))) + "\n" for d in rest]
        return "".join(s)
    s = [_decided(title)]
    return "".join(s + [_line(d, asks) for d in ds])


def _cut(t: str) -> str:
    return t if len(t) <= SHORT else t[:SHORT].rstrip() + " ..."


def _line(d: dict, asks: dict) -> str:
    refs = [*_refs(d, "source"), *_refs(d, "spec")]
    return (f"- **`{d['id']}`**" + (f" ({asks[d['id']]})" if d["id"] in asks else "") + f": {d.get('answer', '')}"
            + (f" [{', '.join(refs[:6])}]" if refs else "")
            + (f" Kept because: {d['kept_because']}" if d.get("kept_because") else "") + "\n")


# ---------------------------------------------------------------- the reviewer's answer
def verify_review(ws: Workspace) -> dict:
    d = review_draft(ws)
    ans, bad = ws.read_answer(PHASE, REVIEW, d)
    if bad:
        return bad
    vs = ans.get("decisions") if isinstance(ans, dict) else None
    if not isinstance(vs, dict):
        return ws.write_receipt(PHASE, REVIEW, False, {"errors": ['the answer is {"decisions": {"<id>": {...}}}']})
    errs = []
    want = list(by_id(ws))
    for i in want:
        v = vs.get(i)
        if not isinstance(v, dict) or v.get("verdict") not in VERDICTS:
            errs.append(f"{i}: give a verdict, one of {', '.join(VERDICTS)}")
            continue
        if v["verdict"] == "conflict":
            if not isinstance(v.get("why"), str) or len(v["why"].strip()) < 20:
                errs.append(f'{i}: a conflict needs "why": what the decision gets wrong, against which lines')
            ev = _refs(v, "evidence")
            if not ev:
                errs.append(f'{i}: a conflict needs "evidence": ["<file>:<line>", ...] of the source or the spec')
            errs += [f"{i}.evidence: {e}" for r in ev if (e := ref_problem(ws, r, ("source", "spec")))]
    if extra := sorted(set(vs) - set(want)):
        errs.append(f"no such decision: {', '.join(extra)} (ROOT answers {', '.join(want)})")
    if errs:
        return ws.write_receipt(PHASE, REVIEW, False, {"errors": errs})
    found = {i: {"why": vs[i]["why"], "evidence": _refs(vs[i], "evidence")}
             for i in want if vs[i]["verdict"] == "conflict"}
    write_json(review_path(ws), {"at": now(), "reviewed": by_id(ws), "decisions": {i: vs[i] for i in want}})
    d.unlink()
    return ws.write_receipt(PHASE, REVIEW, True, {"errors": [], "conflicts": found})


def record_change(ws: Workspace, i: str, old: dict, new: dict, why: list[str]) -> None:
    data = read_json(history_path(ws), default={"changes": []})
    data["changes"].append({"id": i, "at": now(), "old": old.get("answer", ""), "new": new.get("answer", ""),
                            "why": why})
    write_json(history_path(ws), data)


def history(ws: Workspace) -> list[dict]:
    return read_json(history_path(ws), default={"changes": []})["changes"]


# ---------------------------------------------------------------- REPORT.md
def section(ws: Workspace) -> list[str]:
    if not active(ws) or not (ds := answers(ws)):
        return []
    rv = read_json(review_path(ws), default={}).get("decisions") or {}
    hist = history(ws)
    lines = ["## Program-wide decisions", "",
             ("ROOT's plan answers these once for the whole program (the questions come from the source language's "
             "profile); a reviewer read each against the spec and the source."), "",
             "| decision | answer | review | changes |", "|---|---|---|---|"]
    for d in ds:
        v = rv.get(d["id"]) or {}
        n = sum(1 for h in hist if h["id"] == d["id"])
        ans = one_line(str(d.get("answer", "")))
        lines.append(f"| `{d['id']}` | {ans[:160]}{'…' if len(ans) > 160 else ''} | "
                     f"{v.get('verdict', 'not reviewed')} | {n} |")
    lines.append("")
    left = {i: v for i, v in rv.items() if v.get("verdict") == "conflict"}
    if left:
        lines += ["Conflicts the reviewer found (read once: ROOT changed the answer, see Changes, or kept it):", ""] + [
            f"- [warn] `{i}`: {v.get('why', '')} ({', '.join(_refs(v, 'evidence')[:4])})" for i, v in left.items()] + [""]
    if hist:
        lines += ["Changes:", ""] + [f"- `{h['id']}` ({h['at']}): \"{h['old'][:200]}\" → \"{h['new'][:200]}\""
                                     for h in hist] + [""]
    return lines
