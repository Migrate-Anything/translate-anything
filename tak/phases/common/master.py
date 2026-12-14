"""The master of a fix loop: one agent that owns the whole loop.

A fix loop is a measure and one unit, `master`. The measure compares the new code with the old code; while some of
its cases fail, the master makes them pass: it reads the failing cases, fixes what it finds (the new code, and also
the measure's own cases, commands and test files when they are what is wrong), measures again when and as often as it
chooses, may start sub agents of its own, and decides when it is done. tak decides none of that. What tak keeps is one
thing, the same for every repo: the answers of the measure come from the old code (the hook denies a file tool on the
answer files and on tak's records: tak/core/owned.py).

The master takes the place of a state machine of rules (a router agent placed each failing case on a unit, one fixer
per unit had one try per round, a report of a wrong test or of a shared decision opened one more step with one more
agent, and rules counted the rounds and said when to stop). On 7 runs that went to their end almost every dispatch of
that loop held one agent, 4 of 10 fixer tries ended with no fix, and the tests and the fix loop took 44 to 77% of the
run's time. A trial on copies of three old runs gave the same loops to one agent with a brief of 2.9 KB: both runs
on a strong model ended with every case passing (122 of 122, 51 of 51; the rule loop had left 4 of the 51), 18 to
40% cheaper, with no answer written by hand.

What the master hands in (its check, `verify`, reads no more and runs nothing):
- `left.md` in its scratch folder: one line for each case that still fails in the last round it measured, the case's
  key and why. The check copies it to `.tak/fix/<phase>/left.md` (the scratch folder goes when the unit passes); the
  report prints each case with its line (`reasons`). In the test loop, also a line for each finding of the code review
  it leaves (tak/phases/common/brief_master.py `_review_notes`; the review's part of the report reads it: tak/testing/target/review.py).
- its words (`tak say`), as every unit.
The numbers of the report are those of the last round the master measured (tak measures nothing after it).

Not covered: the master's sub agents have no record of their own (no tries, no row of the cost table: their cost is
in the master's where the agent program counts it so, as Claude Code does); code the master changed after its last
measure is newer than the report's numbers; a master that never stops is stopped by the user or by the account's
limit, by no rule; an answer written by hand through a shell command is not seen (the hook reads file tools only).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path

from tak.core import checks, git, owned
from tak.core.util import TakError, file_sha, one_line, read_json, write_json
from tak.driver import dispatch
from tak.run import scratch
from tak.run.ws import Workspace
from tak.testing import rounds
from tak.testing.target.targetbuild import build
from tak.testing.translated import testunits

UID = "master"
KIND = "master"
LEFT = "left.md"
STATUS = "status.md"


@dataclass(frozen=True)
class Loop:
    """One fix loop: its dispatch phase, the command of its measure (after `tak`, for round n; `<n>` in a brief), and how its rounds
    are read from the disk."""
    phase: str
    what: str                                           # the measure in a few words, for a dispatch's `why`
    measure: Callable[[int | str], str]
    numbers: Callable[[Workspace], list[int]]           # the rounds measured to their end
    items: Callable[[Workspace, int], list[dict]]       # a round's failing cases
    waiting: Callable[[Workspace, int], list[str]]      # a round's cases that wait for a judge's score
    state: Callable[[Workspace], dict]                  # the loop's own part of the run's state
    entry: Callable[..., dict]                          # (ws, n, items=None): a round's totals, one history entry
    # a round's failing cases that a measure made after the loop passes, by key (the delivery's own check, for the
    # two loops that run the delivery's contract in their rounds: tak/testing/deliver/rounds.py passed_delivered)
    passed_later: Callable[[Workspace, int], set[str]] = lambda ws, n: set()


def verb_args(ws, id_, extra) -> tuple[str, str]:
    """`tak verify master <phase>` -> (the phase, the master's unit): one word for every master (a fix loop's, the
    build's, the measure's)."""
    if not id_ or extra:
        raise TakError("usage: tak verify master <phase> (the phase your brief says it with)")
    return id_, UID


def home(ws: Workspace, phase: str) -> Path:
    """Where tak keeps what the master of `phase` handed in."""
    return ws.tak / "fix" / phase


def left_path(ws: Workspace, phase: str) -> Path:
    return home(ws, phase) / LEFT


def sent(ws: Workspace, phase: str) -> bool:
    """Was a master ever sent for `phase` (a fix loop whose first round had nothing to fix has none)."""
    return ws.tries(phase, UID) > 0 or ws.receipt(phase, UID) is not None


def scratch_file(ws: Workspace, phase: str, name: str) -> Path:
    return scratch.folder(ws, phase, UID) / name


def base(ws: Workspace, lp: Loop) -> int:
    """The round the loop's master starts from: 0; in the test-fix loop the round after the last one the agent that
    built the measure ran for itself (`first_round` of the loop's state: tak/phases/measure/step_measure.py); or the round measured when
    the loop was opened again (the delivery sent failures of its contract back to it: tak/phases/finish/step_finish.py
    reopen_fix)."""
    st = lp.state(ws)
    return int((st.get("reopen") or {}).get("base", st.get("first_round", 0)))


def last(ws: Workspace, lp: Loop) -> int | None:
    """The newest round of the loop measured to its end."""
    ns = lp.numbers(ws)
    return ns[-1] if ns else None


def failing(ws: Workspace, lp: Loop, n: int) -> dict:
    """`tak check failing <n>`: what the master reads of a round of its loop: the totals of each part (a part that
    ran fewer cases than the round before, or none, shows here and nowhere else), the keys of the failing cases by
    kind (`tak show <key> --round <n>` prints one whole), the cases that wait for a judge, and the parts that could
    not run."""
    ns = lp.numbers(ws)
    if n not in ns:
        raise TakError(f"round {n} was not measured (to its end): run `tak {lp.measure(n)} --ws {ws.root}` first"
                       + (f"; the rounds measured: {ns}" if ns else ""))
    its = lp.items(ws, n)
    e = lp.entry(ws, n, its)
    by: dict[str, list[str]] = {}
    for it in its:
        by.setdefault(str(it.get("kind") or "other"), []).append(it["key"])
    out = {"round": n, "totals": rounds.totals(e), "failing": {k: sorted(v) for k, v in sorted(by.items())},
           "failures": len(its)}
    if nj := lp.waiting(ws, n):
        out["not_judged"] = nj
    if e.get("builds_failed"):
        out["could_not_run"] = e["builds_failed"]
    if e.get("diff_not_run"):
        out["difftest_not_run"] = e["diff_not_run"]
    return out


def build_path(ws: Workspace, phase: str) -> Path:
    return home(ws, phase) / "build.json"


def built(ws: Workspace, phase: str) -> dict:
    """The last build tak ran before it sent a master again ({} when none): {tries, ok, log?, errors}."""
    return read_json(build_path(ws, phase), default={}) or {}


def build_now(ws: Workspace, phase: str) -> dict:
    """`tak fix build <phase>` (a job): the whole target built as the master before left it, for the brief of the
    master sent after it. In a trial, one of three masters cut in the middle left code that did not build, and the
    agent sent next learned it only after it had measured. Nothing is judged: the result is a line of a brief.
    `tries`: the tries and interruptions the unit had when it ran, so `tak next` runs it once per re-send."""
    res = build(ws)
    out = {"tries": ws.tries(phase, UID), "ok": bool(res["ok"]),
           **({"log": res["log"]} if res.get("log") else {}),
           "errors": [str(e)[:300] for e in (res.get("errors_in_scope") or [])[:5]]}
    write_json(build_path(ws, phase), out)
    return out


def reasons(ws: Workspace, phase: str, keys: list[str]) -> dict[str, str]:
    """What the master said of each case still failing: key -> the words of its line of `left.md`."""
    return lines(left_path(ws, phase), keys)


def some(xs: list[str]) -> str:
    """The first ten of a list, for a line that names what is left."""
    return ", ".join(xs[:10]) + (" ..." if len(xs) > 10 else "")


def handin(ws: Workspace, phase: str, left: Path, names: tuple[str, ...], keys: list[str], ids: tuple[str, str],
           none_text, miss_text) -> tuple[list, dict[str, str], Path]:
    """What a master hands in (a fix loop's; the measure's, tak/phases/measure/measure.py): each file of `names` is copied
    from its scratch folder to the folder of `left` (tak's copy of its `left.md`) each time it is there. Then
    `left.md` is read by `keys` (what is still left). Failing (`ids[0]`): keys are left and there is no `left.md`;
    a key with no line of its own is advice (`ids[1]`). `none_text(src)` and `miss_text(miss, src)` are the words of
    the two, `src` the master's own `left.md`. -> (the errors, key -> its line, src)."""
    src = scratch_file(ws, phase, LEFT)
    for name in names:
        if (f := scratch_file(ws, phase, name)).is_file():
            left.parent.mkdir(parents=True, exist_ok=True)
            (left.parent / name).write_text(f.read_text(errors="replace"))
    probs = []
    said = lines(left, keys)
    if keys and not left.exists():
        probs.append(checks.fail(ws, ids[0], LEFT, none_text(src)))
    elif miss := [k for k in keys if k not in said]:
        checks.fail(ws, ids[1], LEFT, miss_text(miss, src))
    return probs, said, src


def lines(p: Path, keys: list[str]) -> dict[str, str]:
    """A `left.md` read by keys: key -> the words of the first line of the file that holds the key (the key and the
    marks around it taken off). A key with no line is not in the answer. One reader for every master that hands in
    such a file (a fix loop's, the measure's: tak/phases/measure/measure.py)."""
    if not p.exists():
        return {}
    lines = [x.strip() for x in p.read_text(errors="replace").splitlines() if x.strip()]
    out = {}
    for k in sorted(keys, key=len, reverse=True):       # the longest first: a key that is the start of another
        for i, line in enumerate(lines):
            if k in line:
                out[k] = line.replace(k, "", 1).strip(" \t-*:`|").strip() or "(no reason given)"
                lines.pop(i)
                break
    return out


def verify(ws: Workspace, lp: Loop, uid: str = UID) -> dict:
    """`tak verify master <phase>`: can the report read what the master hands in. It runs no measure and judges no
    fix. `left.md` is copied from the master's scratch folder each time it is there. Failing: the last round measured
    still has failing cases and no `left.md` says anything of them. A failing case with no line of its own is advice."""
    phase = lp.phase
    n = last(ws, lp)
    keys = [it["key"] for it in lp.items(ws, n)] if n is not None else []
    # only left.md is copied: the next master of this loop reads status.md in the scratch folder itself, which
    # stays; a measure's hand-in (tak/phases/measure/measure.py) copies status.md too, because its scratch folder goes when
    # the unit passes and a later send still reads the notes
    probs, said, _ = handin(
        ws, phase, left_path(ws, phase), (LEFT,), keys, ("master.left", "master.left_keys"),
        lambda src: (f"round {n} (the last one measured) still has {len(keys)} failing cases, and there is no "
                     f"`{src}`: write one line for each case that still fails (its key, then why it still fails), or "
                     "fix them and measure again"),
        lambda miss, src: f"{len(miss)} failing cases of round {n} have no line in `{src}`: " + some(miss))
    return ws.write_receipt(phase, uid, not probs, {"errors": probs, "round": n, "failures": len(keys),
                                                    "explained": len(said)})


# ---------------------------------------------------------------- what the master changed of the measure
MEASURE_DIRS = ("difftest", "acceptance", "kept", "wire")   # under .tak/: the measure's cases, commands, settings
MEASURE_MAX = 2 * 1024 ** 2                             # bytes: a bigger file is no case or setting a person wrote


def before_path(ws: Workspace, phase: str) -> Path:
    return home(ws, phase) / "measure_before.json"


def _measure_files(ws: Workspace) -> dict[str, str]:
    """The measure's own files an agent may write (not tak's records, not the answers: tak/core/owned.py), each with
    a hash: path under .tak/ -> sha256."""

    out = {}
    for d in MEASURE_DIRS:
        top = ws.tak / d
        for dp, dns, fns in os.walk(top) if top.is_dir() else []:
            rel = os.path.relpath(dp, ws.tak).replace(os.sep, "/")
            dns[:] = [x for x in dns if not (owned.protected(f"{rel}/{x}/") or owned.protected(f"{rel}/{x}"))
                      and not os.path.islink(os.path.join(dp, x))]
            for f in fns:
                p, r = Path(dp) / f, f"{rel}/{f}"
                try:
                    if owned.protected(r) or p.is_symlink() or p.stat().st_size > MEASURE_MAX:
                        continue
                    out[r] = file_sha(p)
                except OSError:
                    continue
    return out


def note_measure(ws: Workspace, phase: str) -> None:
    """Before the first master of the loop is sent: the measure's files as they are, and the target's commit, so the
    report can say which of them the master changed (`changed`). Written once per loop."""
    p = before_path(ws, phase)
    if p.exists():
        return
    head = git.git(ws.top.target, "rev-parse", "-q", "--verify", "HEAD", check=False) \
        if (ws.top.target / ".git").exists() else ""
    write_json(p, {"files": _measure_files(ws), "target_head": head})


def changed(ws: Workspace, phase: str) -> dict:
    """What the master changed of the measure itself, for the report: {"measure": [paths under .tak/, with `(new)` or
    `(gone)`], "tests": [test files of the target that differ from the commit the loop started on]}. {} when the
    loop sent no master. The master may change them (a case or a translated test can be what is wrong); a person
    reads here which ones, since no rule judges it."""
    b = read_json(before_path(ws, phase), default=None)
    if not b:
        return {}
    old, new = b.get("files") or {}, _measure_files(ws)
    measure = sorted([f for f in new if f in old and new[f] != old[f]] + [f"{f} (new)" for f in new if f not in old]
                     + [f"{f} (gone)" for f in old if f not in new])
    tests_changed: list[str] = []
    if b.get("target_head"):
        res = git.git(ws.top.target, "diff", "--name-only", b["target_head"], "HEAD", check=False)
        reg = testunits.registered_files(ws)
        globs = list(ws.profile.target.test_globs or [])
        tests_changed = sorted(f for f in res.splitlines() if f in reg or any(fnmatch(f, g) for g in globs))
    return {"measure": measure, "tests": tests_changed}


# ---------------------------------------------------------------- the report
def over(ws: Workspace, lp: Loop) -> bool:
    """The loop is over (its end was booked: tak/phases/common/fixloop.py history)."""
    return bool(lp.state(ws).get("closed"))


def _ended(ws: Workspace, lp: Loop) -> tuple[list[dict], list[dict]]:
    """The cases the loop ended with failing, each with what the master said of it ({key, kind, why}), in two
    lists: the ones that still fail, and the ones a measure made after the loop passes (the loop's `passed_later`).
    Both [] while the loop runs (or never ran)."""
    if not over(ws, lp):
        return [], []
    n = last(ws, lp)
    its = lp.items(ws, n) if n is not None else []
    later = lp.passed_later(ws, n) if its else set()
    said = reasons(ws, lp.phase, [it["key"] for it in its])
    rows = [{"key": it["key"], "kind": it.get("kind", ""), "why": said.get(it["key"], "")} for it in its]
    return [x for x in rows if x["key"] not in later], [x for x in rows if x["key"] in later]


def known(ws: Workspace, lp: Loop) -> list[dict]:
    """The cases the loop ended with still failing, each with what the master said of it: [{key, kind, why}]. [] while
    the loop runs (or never ran). A case of the last round that a measure made after the loop passes is not one of
    them (`passed_later`)."""
    return _ended(ws, lp)[0]


def passed_later(ws: Workspace, lp: Loop) -> list[dict]:
    """The cases the loop ended with failing that a measure made after it passes: the same rows as `known`. They
    failed in the loop's last round and are no failures of what is delivered."""
    return _ended(ws, lp)[1]


TITLES = {"testfix": "The fix loop", "intfix": "The fix loop of the mixed build",       # REPORT.md headings
          "wirefix": "The fix loop of the final check"}


def section(ws: Workspace, lp: Loop) -> list[str]:
    """REPORT.md: how the loop's agent left it. Its own words; each part of the measure in the round it started from
    and in the last round it measured (a part that lost cases, or ran none, is marked: fewer failures is not better
    when fewer cases ran); the cases still failing, each with its reason; the measure's own files it changed."""
    phase = lp.phase
    if not over(ws, lp) or ws.receipt(phase, UID) is None and not ws.tries(phase, UID):
        return []
    hist = lp.state(ws).get("history") or []
    b, n = base(ws, lp), last(ws, lp)
    out = [f"## {TITLES.get(phase, 'The fix loop')}" + (f", module `{ws.module}`" if ws.module else ""), "",
           (f"One agent owned the loop (tak/phases/common/master.py): it chose what to fix, measured when it chose, and said "
            f"when it was done. It started from round {b} and the last round it measured is round {n}; tak measured "
            "nothing after it, so code it changed after that round is newer than these numbers."), ""]
    if (said := dispatch.said(ws, phase, UID)) and said.get("summary"):
        out += ["What it said: " + one_line(str(said["summary"]), 1500), ""]
    first = next((h for h in hist if h["round"] == b), None)
    final = next((h for h in hist if h["round"] == n), None)
    if first and final and b != n:
        t0, t1 = rounds.totals(first), rounds.totals(final)
        out += [f"| part of the measure | round {b}: passed / ran | round {n}: passed / ran | |", "|---|---|---|---|"]
        for name in dict.fromkeys([*t0, *t1]):
            x, y = t0.get(name), t1.get(name)
            mark = ("**ran no case in the last round**" if x and x["total"] and not (y and y["total"]) else
                    "**fewer cases ran**" if x and y and y["total"] < x["total"] and name != "corpus" else "")
            out.append(f"| {name} | " + (f"{x['passed']} / {x['total']}" if x else "—") + " | "
                       + (f"{y['passed']} / {y['total']}" if y else "—") + f" | {mark} |")
        out.append("")
        if m := len(lp.passed_later(ws, n)):
            out += [(f"{m} runs that failed in round {n} pass in the delivered repo's own check; the table counts "
                     "them as the round measured them."), ""]
    fs, ps = _ended(ws, lp)
    if fs:
        out += ["### Known failures", "",
                f"{len(fs)} cases still fail in round {n} (the code delivered). What the agent said of each:", ""]
        out += [f"- `{f['key']}` ({f['kind']}): " + (one_line(f["why"], 600) or "it gave no reason")
                for f in fs] + [""]
    if ps:
        out += ["### Failed in the round, pass in the delivered repo", "",
                (f"{len(ps)} cases failed in round {n} and pass in the delivered repo. A round runs the delivery "
                 "contract on tak's own copy of what the delivery will be, before the deliverer's work on it is "
                 "done; the delivery's check ran the same commands on a clean copy of the delivered repo, and "
                 "there they pass (Delivery, below). They are not failures of the delivery. What the agent said of "
                 f"each in round {n}:"), ""]
        out += [f"- `{f['key']}` ({f['kind']}): " + (one_line(f["why"], 600) or "it gave no reason")
                for f in ps] + [""]
    ch = changed(ws, phase)
    if ch.get("measure") or ch.get("tests"):
        out += ["### Files of the measure the agent changed", "",
                ("It may change them when they are what is wrong (a case, a command, a translated test); the answers "
                 "still come from the old code. No rule judged these changes:"), ""]
        out += [f"- `.tak/{f}`" for f in ch.get("measure", [])[:100]] + [f"- `{f}`" for f in ch.get("tests", [])[:100]]
        out.append("")
    return out
