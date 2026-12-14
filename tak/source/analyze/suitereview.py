"""A second look at the test suites the analyst did not keep.

A kept suite (the old repo's own tests, run as they are on the new code) is the strongest measure of a run: the old
code gives its answers. The analyst may give a suite `translate` or `drop` for a wrong reason ("the target cannot be
called from the old language"), and no step after it would see that: the run just has no kept suite. So a
test-judge reads each suite the analyst lowered, once a suite, and says `keepable` (it names the interface the suite
drives the code through: a layer can carry it) or `agree`. The `keepable` ones go back to the analyst once
(tak/phases/common/reopen.py reopen_analysis, kind `suite_review`), who keeps or changes its choice with a reason: the
analyst has the last word. A suite still lowered against the reviewer's word is a named warning
(`analyze.suite_not_kept`), and REPORT's trust section lists every suite not kept, with both words.

A suite is read when it is first lowered: at the analyst's first answer, or later, when the analysis opened again
lowers one more. Each later round
reads only the suites new to the review, with fresh tries; the earlier verdicts are kept.

No language, list or threshold here: every suite of `translate` or `drop` is read, in every pair of languages.

  .tak/analyze/suite_review.json   the test-judge: {"suites": [{"path", "verdict": "keepable" | "agree",
                                   "interface" (keepable: what the suite drives the code through), "reason"}]}
"""

from __future__ import annotations

from pathlib import Path

from tak.core import checks
from tak.core.util import NotJson, TakError, read_json
from tak.run.ws import Workspace
from tak.source.analyze import base

UID = "suites"
LOWERED = ("translate", "drop")
VERDICTS = ("keepable", "agree")
KEY = "suite_review"                     # the analysis state's record of the review: {"paths" (every suite sent),
                                         # "round"? (the ones this round reads, after the first), "rounds"?,
                                         # "answers"? (the verdicts of earlier rounds), "warned"? (paths)}


def answer_path(ws: Workspace) -> Path:
    return base.adir(ws.top) / "suite_review.json"


def lowered(ws: Workspace) -> list[dict]:
    """The suites the analyst did not keep, as tests.json has them now."""
    return [s for s in base.suites(ws.top) if s.get("strategy") in LOWERED and isinstance(s.get("path"), str)]


def record(ws: Workspace) -> dict:
    return base.state(ws).get(KEY) or {}


def to_review(ws: Workspace) -> list[str]:
    """The suites this round of the review reads (fixed when the round is sent), else the ones lowered now."""
    r = record(ws)
    return list(r.get("round", r["paths"])) if "paths" in r else [s["path"] for s in lowered(ws)]


def reviewed(ws: Workspace) -> list[str]:
    """Every suite sent to the review in this run, any round."""
    return list(record(ws).get("paths", []))


def shown_key(ws: Workspace) -> str:
    """The key under which this round's `keepable` verdicts are shown to the analyst (once a round)."""
    n = record(ws).get("rounds", 1)
    return KEY if n <= 1 else f"{KEY}.{n}"


def start(ws: Workspace) -> list[str]:
    """Fix the suites this round reads. The first call fixes the ones lowered then; a suite lowered after that (the
    analysis opened again) starts a new round of its own: the unit is sent again with fresh tries, the verdicts
    already given are kept. -> this round's suites ([] : nothing to review)."""
    st = base.state(ws)
    low = [s["path"] for s in lowered(ws)]
    if KEY not in st:
        st[KEY] = {"paths": low}
        ws.top.save()
    rec = st[KEY]
    if new := [p for p in low if p not in rec["paths"]]:
        try:
            done = _answer_file(ws)
        except TakError:
            done = {}
        rec["answers"] = {**rec.get("answers", {}), **{p: e for p, e in done.items() if p in rec["paths"]}}
        rec.update({"paths": rec["paths"] + new, "round": new, "rounds": rec.get("rounds", 1) + 1})
        answer_path(ws).unlink(missing_ok=True)
        ws.top.receipt_path(base.PHASE, UID).unlink(missing_ok=True)
        ws.top.reset_tries(base.PHASE, UID)
        ws.top.save()
    return to_review(ws)


def read(ws: Workspace) -> dict[str, dict]:
    """Every verdict of the review, path -> entry: earlier rounds', then this round's answer; raises when the next
    step cannot read this round's answer."""
    return {**record(ws).get("answers", {}), **_answer_file(ws)}


def _answer_file(ws: Workspace) -> dict[str, dict]:
    """This round's answer, path -> entry; raises when the next step cannot read it."""
    try:
        d = read_json(answer_path(ws), default=None)
    except NotJson as e:        # a file cut short: "cannot be read" to every reader of this answer, as a wrong shape is
        raise TakError(str(e)) from e
    if not isinstance(d, dict) or not isinstance(d.get("suites"), list):
        raise TakError(f'{answer_path(ws)} needs {{"suites": [{{"path", "verdict", "interface"?, "reason"}}]}}')
    out = {}
    for e in d["suites"]:
        if not isinstance(e, dict) or not isinstance(e.get("path"), str) or e.get("verdict") not in VERDICTS:
            raise TakError(f"a reviewed suite needs a path and a verdict ({' or '.join(VERDICTS)}): {str(e)[:200]}")
        out[e["path"]] = e
    return out


def problems(ws: Workspace) -> list[str]:
    try:
        got = _answer_file(ws)
    except TakError as e:
        return [checks.fail(ws, "analyze.suite_review_shape", "shape", str(e))]
    want = to_review(ws)
    out = []
    if miss := [p for p in want if p not in got]:
        out.append(checks.fail(ws, "analyze.suite_review_shape", "missing",
                               f"give a verdict for every suite listed in the brief; missing: {miss}"))
    if extra := [p for p in got if p not in want]:
        out.append(checks.fail(ws, "analyze.suite_review_shape", "extra",
                               f"these are not suites the brief lists (use its paths as they are): {extra}"))
    for p, e in got.items():
        if not str(e.get("reason", "")).strip():
            out.append(checks.fail(ws, "analyze.suite_review_shape", p, f"`{p}`: give the `reason` of the verdict"))
        if e["verdict"] == "keepable" and not str(e.get("interface", "")).strip():
            out.append(checks.fail(ws, "analyze.suite_review_shape", p,
                                   f"`{p}`: a `keepable` verdict names the `interface` the suite drives the code "
                                   "through (the exported functions, the module it imports, the command line...)"))
    return out


def verify(ws: Workspace) -> dict:
    probs = problems(ws)
    return ws.top.write_receipt(base.PHASE, UID, not probs, {"errors": probs, "suites": len(to_review(ws))})


def keepable(ws: Workspace) -> dict[str, dict]:
    """The suites the reviewer says can be kept ({} when its answer cannot be read)."""
    try:
        return {p: e for p, e in read(ws).items() if e["verdict"] == "keepable"}
    except TakError:
        return {}


def why_lines(ws: Workspace) -> list[str]:
    """What the analyst is shown: one line per suite of this round the reviewer says can be kept."""
    by = {s["path"]: s for s in base.suites(ws.top) if isinstance(s.get("path"), str)}
    now = to_review(ws)
    return [f"`{p}` (your `{by.get(p, {}).get('strategy', '?')}`): it drives the code through "
            f"{str(e.get('interface', '')).strip()}; {str(e.get('reason', '')).strip()}"
            for p, e in keepable(ws).items() if p in now]


def not_kept_against_review(ws: Workspace) -> list[str]:
    """Suites still lowered that the reviewer said can be kept."""
    k = keepable(ws)
    return [s["path"] for s in lowered(ws) if s["path"] in k]


def report_lines(ws: Workspace) -> list[str]:
    """REPORT's trust section: one line per old test suite not kept, the analyst's reason and the reviewer's word."""
    try:
        got = read(ws)
    except TakError:
        got = {}
    out = []
    for s in lowered(ws):
        p = s["path"]
        e = got.get(p)
        rev = (" The suite reviewer agreed." if e and e["verdict"] == "agree"
               else f" The suite reviewer said it can be kept ({str(e.get('interface', '')).strip()}): "
                    f"{str(e.get('reason', '')).strip()[:300]}" if e
               else " No reviewer read it." if p not in reviewed(ws)
               else " The reviewer's answer could not be read.")
        out.append(f"`{p}` ({s.get('lang', '?')}) is `{s['strategy']}`, not run as it is on the new code: "
                   f"{str(s.get('reason', '')).strip()[:300]}.{rev}")
    return out
