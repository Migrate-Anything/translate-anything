"""The master of the measure: one agent that builds the tools the new code is measured with.

The measure of a run is what says whether the new code does what the old code does: the differential test (the old
and the new program run on the same inputs), the acceptance cases (what a user does with the program, and the right
result), the source's own tests, translated or run as they are. One unit, `master`, builds all of it. It reads the
old code, decides what this repo is measured with, writes the cases, the drivers and the tests, may start sub agents
of its own, and decides when the measure is good enough. tak decides none of that. What tak keeps is one thing, the
same for every repo: an answer of the measure comes from the old code, recorded by tak's own commands (the hook
denies a file tool on the answer files and on tak's records: tak/core/owned.py).

The master is sent twice, because the measure has two halves that can be built at two times:
- EARLY (dispatch phase `measure`): what the old code alone gives (the source side of the differential test, the
  acceptance cases and their answers, a kept suite's baseline). It works beside the phases that plan and write the
  new code (tak/driver/side.py), and writes nothing in the target: a file there breaks the build of the agents
  writing it.
- LATE (dispatch phase `tests`): what needs the new code (the target side of the differential test, the translated
  tests, a kept suite's target half), and whatever the early send left undone.

The master takes the place of a chain of steps fixed by rules (a lister, the first writing, four lanes with their
own reviewers, judges and one send-back each), started only once the new code was written: the steps that read only
the old code waited for the new code, and many of the chain's dispatches held one agent. A trial on a copy of an old
run (a small Python program rewritten in Rust, one agent per half, the cheap tier) built a measure that ran, faster
than the same steps of the chain, with no answer written by hand and nothing written in the target by the early one.

`parts` is what the measure of this run is made of, each part with the page that says how it is written (the
brief of the unit that wrote it in the chain: `tak brief tests <unit>`), the command that checks or records it, and
whether it is in place (the receipt that command writes). The master's brief lists them (tak/phases/measure/brief_measure.py).

What tak measures itself, once, when the late master hands in (`measured`, the check of the LATE send): the
runner's own list of the translated tests against each unit's map of source cases (tak/testing/translated/testmap.py
`verify_confirm`), what the differential test never reaches (tak/testing/diff/reach.py), and the coverage of the
acceptance cases (tak/testing/acceptance/checks.py). In the chain each was a step of its own with one send-back to
the unit it named. Here the master is still in its session when it runs its check: the first time something is
found the check fails and prints it, the master fixes what it agrees with and writes a line of `left.md` for what
it leaves, and runs the check again. That is the one time: found again, it is advice and one line of the warnings
book at the end of the phase (tak/phases/measure/step_measure.py), and no agent is sent for it. The trial's late agent ran none
of these measures, and its difftest had no program that prints what a library's API gives back.

What the master hands in (its check, `verify`):
- `left.md` in its scratch folder: one line for each part that is not in place, the part's key and why.
- `status.md` in its scratch folder, kept as it works: what the agent sent after it starts from.
  The check copies both to `.tak/measure/<phase>/` (the scratch folder goes when the unit passes, and the late send
  reads what the early one wrote).
- its words (`tak say`), as every unit.

Not covered: the master's sub agents have no record of their own (as a fix loop's master's: tak/phases/common/master.py);
a part tak cannot name before the master wrote something (the groups of acceptance cases come from the features it
writes; a part that is not there is not asked for); a measure that is in place and weak (cases that ask little):
no check here reads what a case asks; an answer or a file of the target written through a shell command is not seen
by the hook, which reads file tools only.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tak.core import checks
from tak.core.util import now, read_json, write_json
from tak.phases.common import master
from tak.run.modulesjson import split_top
from tak.run.ws import Workspace
from tak.source.analyze import keptbook
from tak.testing import acceptance
from tak.testing.diff import reach, sourceside
from tak.testing.target import review
from tak.testing.translated import sourcelist as SL
from tak.testing.translated import testcmd, testmap, tests, testunits

UID = master.UID
KIND = master.KIND
LEFT, STATUS = master.LEFT, master.STATUS
EARLY, LATE = "measure", "tests"
RECORD = "acc.record"       # the part "the acceptance cases' answers are recorded": no unit's, a command's
FOUND = "found.json"        # what tak's own measures found when the late master handed in: {told: [...], at}
FOUND_SHOWN = 30            # findings printed one by one by the check and in a brief


@dataclass(frozen=True)
class Part:
    """One part of the measure."""
    key: str                # the name a line of `left.md` says it by (a unit id of the tests phase, or RECORD)
    what: str               # in a few words
    done: bool              # in place: the receipt of its command is ok
    old: bool               # the old code alone gives it
    page: bool = True       # `tak brief tests <key>` says how it is written
    check: str = ""         # with no page: the command (after `tak`) that makes it


MINE = "acc.mine"           # the part "repos that use the library are found": a command's (acceptance.mining=true)


def _acceptance(ws: Workspace, late: bool) -> list[Part]:
    """The acceptance cases: the features first, then the groups of cases the features name (none before the
    features are written; a library's API modules by groups, and with config `acceptance.mining` the repos that use
    it), the how-to of the needs a person must meet, then the answers. `late`: also the cases made from what the
    code review found (they name functions of the new code)."""
    base, checks_ = acceptance.base, acceptance.checks
    kind = base.detect_kind(ws)
    if kind == "off":
        return []
    out = [Part(base.FEATURES, "the acceptance cases: a program users run or a library they call, and its "
                "user-facing features", ws.is_done(LATE, base.FEATURES), True)]
    if not ws.is_done(LATE, base.FEATURES):
        return out
    units = [base.group_uid(g) for g in base.groups(ws)] if base.has_app(kind) else []
    if base.has_api(kind):
        mined = base.mining_on(ws) and not checks_.skips(ws).get("mining") and not checks_.skips(ws).get("all")
        if kind == "both" or not mined:
            units += list(base.api_units(ws))
        if mined:
            st = read_json(base.mined_dir(ws) / "status.json", default={})
            out.append(Part(MINE, "the repos that use the library, found and mapped to its modules (then run it "
                            "again: it names the next repos to write cases from)", bool(st.get("ok")), True,
                            page=False, check="acceptance mine"))
            units += list(acceptance.mining.repos(ws))
    if late:
        units += list(review.case_findings(ws))
    out += [Part(u, f"the acceptance cases of `{u}`", ws.is_done(LATE, u), True) for u in units]
    cases = base.load_cases(ws)
    if cases and not ws.config.get("yolo") and checks_.unmet(ws):
        out.append(Part(base.NEEDS, "how a person meets each need of the acceptance cases this machine lacks (a "
                        "key, a login, a service)", not checks_.needs_problems(ws), True))
    out.append(Part(RECORD, "the answers of the acceptance cases, recorded on the old program",
                    bool(cases) and not acceptance.run.pending_record(ws), True, page=False,
                    check="acceptance record"))
    return out


def _kept(ws: Workspace, old: bool) -> list[Part]:
    """The source's test suites run as they are against the new code: the source half and its baseline on the old
    code (`old`), or the target half."""
    out = []
    for s in keptbook.suites(ws):
        u, b, t = keptbook.uid_of(s), keptbook.baseline_uid(s), keptbook.target_uid(s)
        if old:
            out.append(Part(u, f"the kept test suite `{s['path']}`: how it is built and run on the old code",
                            ws.is_done(LATE, u), True))
            out.append(Part(b, f"the kept test suite `{s['path']}`: its baseline on the old code",
                            ws.is_done(LATE, b), True, page=False, check=f"kept baseline {keptbook.sid(s)}"))
        elif not keptbook.split_repo(ws):
            out.append(Part(t, f"the kept test suite `{s['path']}`: how it is built and run on the new code",
                            ws.is_done(LATE, t), False))
    return out


LISTING = "source_list"     # the part "the source's runner lists its tests": a command's


def _listing(ws: Workspace) -> list[Part]:
    """Before the list of the tests to translate is written (tak writes it once, when the tests phase starts): what
    each source test file is (it holds tests, it is a helper, it needs no translation), which only an agent can say.
    The list of units follows it. Read from the old code alone; with none, each test file is a unit of its own."""
    if testunits.inventory_path(ws).exists() or not testunits.candidate_files(ws):
        return []
    out = []
    if SL.has_runner(ws):
        out.append(Part(LISTING, "the source's own runner lists its tests (the draft the list below and the "
                        "translations start from)", SL.listed_fresh(ws), True, page=False, check="tests source-list"))
    return [*out, Part(SL.RULE, "what each source test file is: it holds tests, it is a helper of some of them, or "
                       "it needs no translation", ws.is_done(LATE, SL.RULE), True)]


def _translations(ws: Workspace) -> list[Part]:
    """The source's tests that are translated: one part per unit of the inventory, and their build."""
    try:
        units = testunits.inventory(ws)["units"]
    except Exception:  # noqa: BLE001  (no docs or no plan yet: the units cannot be told)
        return []
    out = [Part(u["id"], "the translated tests of " + ", ".join(f"`{f}`" for f in (u.get("source_files") or [])[:3])
                if u.get("source_files") else f"the tests of `{u['id']}`", ws.is_done(LATE, u["id"]), False)
           for u in units]
    if units:
        out.append(Part(testcmd.GATE, "the translated tests build with the new code", ws.is_done(LATE, testcmd.GATE), False,
                        page=False, check="verify tests gate"))
    if read_json(tests.na_path(ws), default={}):
        # a source case a translation leaves out as not applicable to the target leaves the total only with a
        # verdict that agrees (tak/testing/translated/tests.py `verify_na`): the claims are a part, their page says how
        out.append(Part(tests.NA, "the source test cases the translations call not applicable to the target: a "
                        "verdict on each", ws.is_done(LATE, tests.NA), False))
    return out


def parts(ws: Workspace, phase: str) -> list[Part]:
    """What the measure of this run is made of, as far as it can be told now. EARLY: the parts the old code alone
    gives. LATE: all of them (a part the early send left is the late one's too)."""
    if split_top(ws):       # the top of a repo split in modules: the whole repo's acceptance cases and kept suites
        return _acceptance(ws, False) + _kept(ws, old=True)        # (each module has its own difftest and tests)
    out = [Part(sourceside.UNIT, "the differential test, its source side: how the old program is built and run, "
                "the programs, the cases, the corpus", ws.is_done(LATE, sourceside.UNIT), True)]
    out += _acceptance(ws, phase == LATE) + _kept(ws, old=True) + _listing(ws)
    if phase != LATE:
        return out
    return [*out, Part(sourceside.TARGET_UNIT, "the differential test, its target side: how the new program is "
                       "built, its programs, the drivers that ask the new code what the old drivers ask the old",
                       ws.is_done(LATE, sourceside.TARGET_UNIT), False),
            *_kept(ws, old=False), *_translations(ws)]


def todo(ws: Workspace, phase: str) -> list[Part]:
    return [p for p in parts(ws, phase) if not p.done]


def home(ws: Workspace, phase: str) -> Path:
    """Where tak keeps what the master of `phase` handed in."""
    return ws.tak / "measure" / phase


def left_path(ws: Workspace, phase: str) -> Path:
    return home(ws, phase) / LEFT


def notes(ws: Workspace, phase: str) -> list[Path]:
    """What the master of `phase` left for the agent after it, where it can be read now: tak's copies (made by its
    check), else its scratch folder's files while that is still there."""
    out = []
    for name in (STATUS, LEFT):
        kept, own = home(ws, phase) / name, master.scratch_file(ws, phase, name)
        if kept.is_file() or own.is_file():
            out.append(kept if kept.is_file() else own)
    return out


def reasons(ws: Workspace, phase: str, keys: list[str]) -> dict[str, str]:
    """What the master said of each part not in place: key -> the words of its line of `left.md`."""
    return master.lines(left_path(ws, phase), keys)


@dataclass(frozen=True)
class Finding:
    """One thing a measure of tak's own found in the measure."""
    id: str                 # the name a line of `left.md` says it by
    text: str
    kind: str               # the kind of its line of the warnings book, when it is left
    unit: str               # the unit that line is on


def measured(ws: Workspace) -> tuple[list[Finding], dict[str, str]]:
    """tak's own measures of the measure as it stands, run now: (what they find, the measures that could not run and
    why). Each runs only on a part that is in place (maps are confirmed once the tests build, reach once the whole
    harness passed), so a part the master left is not found a second time here."""
    out: list[Finding] = []
    off: dict[str, str] = {}

    def run(name, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001  (a measure that breaks must not keep the master from handing in)
            off[name] = f"{type(e).__name__}: {e}"[:600]

    def maps():
        if not (ws.is_done(LATE, testcmd.GATE) and testmap.runner_checked(ws) and testmap.confirmable(ws)):
            return
        r = testmap.verify_confirm(ws)
        for t, errs in (r.get("bad") or {}).items():
            out.append(Finding(f"map {t}", "the target's runner does not confirm the map of source cases of "
                               f"`{t}`: " + "; ".join(map(str, errs))[:600], "tests.map_unconfirmed", t))
        if not r["ok"] and not r.get("bad"):
            out.append(Finding("map list", str((r.get("errors") or ["the runner could not list the tests"])[0])[:600],
                               "tests.runner_cannot_list", testmap.CONFIRM))

    def reached():
        if not (reach.active(ws) and ws.is_done(LATE, sourceside.TARGET_UNIT)):
            return
        reach.measure(ws)
        for key, v in reach.findings(ws).items():
            kind = ("tests.entry_unreached" if key in (reach.REACH, reach.DIRECT) else
                    "tests.files_unread" if key.startswith(reach.FILES) else "tests.error_side_unseen")
            prog = "" if key in (reach.REACH, reach.DIRECT) else key.removeprefix(reach.FILES) + ": "
            out.extend(Finding(prog + what, why, kind, reach.warn_unit(key)) for what, why in v.items())

    def covered():
        if acceptance.base.detect_kind(ws) in ("off", "ask") or not acceptance.base.load_cases(ws):
            return
        r = acceptance.checks.verify_coverage(ws)
        if not r["ok"]:
            out.append(Finding(acceptance.base.COVERAGE, "the acceptance cases are incomplete: "
                               + "; ".join(map(str, r["errors"][:5]))[:900], "tests.acc_coverage_incomplete",
                               acceptance.base.COVERAGE))

    for name, fn in (("the maps of the translated tests", maps), ("what the differential test reaches", reached),
                     ("the coverage of the acceptance cases", covered)):
        run(name, fn)
    return out, off


def last_send(ws: Workspace, phase: str) -> bool:
    """Is `phase` the last send of this workspace's master: the late one; at the top of a repo split in modules the
    early one, the only one it has (the modules have the tests phases)."""
    return phase == LATE or split_top(ws)


def found_path(ws: Workspace, phase: str = LATE) -> Path:
    return home(ws, phase) / FOUND


def told(ws: Workspace, phase: str = LATE) -> list[dict] | None:
    """What the master was told tak found, the one time it is said (None: nothing was said yet)."""
    rec = read_json(found_path(ws, phase), default={})
    return list(rec["told"] or []) if isinstance(rec, dict) and "told" in rec else None


def found(ws: Workspace, phase: str = LATE) -> list[dict]:
    """What tak's measures still found at the master's last check: [{id, text, kind, unit}]."""
    return list((ws.receipt(phase, UID) or {}).get("found") or [])


def verify(ws: Workspace, phase: str, uid: str = UID) -> dict:
    """`tak verify master <phase>` of a measure's master: can the next step read what it hands in. It builds and
    judges no part: each part's own command did, when the master ran it. `left.md` is copied from the master's
    scratch folder each time it is there. Failing: parts are not in place and no `left.md` says anything of them. A
    part with no line of its own is advice. The check of the master's last send (`last_send`) then runs tak's own
    measures of the measure (`measured`): what they find fails it once, with the findings printed; after that they
    are advice."""
    keys = [p.key for p in todo(ws, phase)]
    dst = left_path(ws, phase)
    probs, said, src = master.handin(
        ws, phase, dst, (LEFT, STATUS), keys, ("measure.left", "measure.left_keys"),
        lambda src: (f"{len(keys)} parts of the measure are not in place (" + master.some(keys) + f"), and there is "
                     f"no `{src}`: write one line for each (its name, then why it is not built or does not pass), or "
                     "build them"),
        lambda miss, src: (f"{len(miss)} parts of the measure that are not in place have no line in `{src}`: "
                           + master.some(miss)))
    extra = {}
    if last_send(ws, phase):
        fs, off = measured(ws)
        extra = {"found": [vars(f) for f in fs], **({"not_measured": off} if off else {})}
        shown = "\n".join(f"- `{f.id}`: {f.text}" for f in fs[:FOUND_SHOWN]) \
            + (f"\n(and {len(fs) - FOUND_SHOWN} more: the receipt's `found`)" if len(fs) > FOUND_SHOWN else "")
        if fs and told(ws, phase) is None:
            write_json(found_path(ws, phase), {"at": now(), "told": extra["found"]})
            probs.append(checks.fail(
                ws, "measure.found", "tak's measures",
                # Added for the kit, a design choice: the trial's late agent ran neither the
                # runner's check of the maps nor the reach measure, so tak runs them and says what they find
                # while the agent is still in its session. One try, one small repo.
                f"tak measured the measure you built and found {len(fs)} things:\n{shown}\nThis is the one time "
                "tak says them. Fix what you agree with. For each one you leave, write a line in "
                f"`{src}`: its name as printed here, then why. Then run this check again: what is still found "
                "then is written in the report with your words, and nothing is sent back."))
        elif miss := [f.id for f in fs if f.id not in master.lines(dst, [x.id for x in fs])]:
            checks.fail(ws, "measure.found_left", LEFT, f"{len(miss)} things tak's measures still find have no "
                        f"line in `{src}`: " + master.some(miss))
    return ws.write_receipt(phase, uid, not probs, {"errors": probs, "left": keys, "explained": len(said), **extra})
