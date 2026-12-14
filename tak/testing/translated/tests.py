"""A round of the translated tests: the target's test command run on the whole target (`run_tests`), what it read
(ignored tests booked as not passed, `count_ignored`), its failures, and the book of the source cases a translator
left out as not applicable and the test-judge's verdict on each. The units of the tests are
tak/testing/translated/testunits.py; the test command and its reader tak/testing/translated/testcmd.py; JUnit tak/testing/translated/junit.py."""

from __future__ import annotations

import sys
from pathlib import Path

from tak.core import logs
from tak.core.util import TakError, now, read_json, run, write_json
from tak.run import trust
from tak.run.build import file_errors
from tak.run.ws import Workspace
from tak.source import analyze, moduletree
from tak.testing import leftout
from tak.testing.target.targetbuild import build
from tak.testing.translated import junit, testcmd, testunits
from tak.units.route import Router


def dirtied_path(ws: Workspace, r: int) -> Path:
    """What test round r's measures left in the target, by measure (tak check; put back already): {what: [paths]}."""
    return testunits.tests_dir(ws) / f"round_{r}" / "dirtied.json"


def seconds_path(ws: Workspace, r: int) -> Path:
    """How long each of test round r's measures took (tak check): {measure: seconds}. The numbers a later choice
    to run fewer cases in the middle rounds would be measured on."""
    return testunits.tests_dir(ws) / f"round_{r}" / "seconds.json"


def results_path(ws: Workspace, n: int) -> Path:
    return testunits.tests_dir(ws) / f"results_{n}.json"


OUT_KEPT = 3000             # characters of a test's output the results keep (the rest: tak show)


def _near(text: str, stems: list[str], before: int = 12) -> str:
    """The lines of `text` that name one of the files (by stem), each with the lines just before it: where a runner
    prints why a file did not load (Node: the error, then `✖ crash.test.js`)."""
    lines = text.splitlines()
    keep: dict[int, None] = {}
    for i, ln in enumerate(lines):
        if any(s and s in ln for s in stems):
            keep.update(dict.fromkeys(range(max(0, i - before), i + 1)))
    return "\n".join(lines[i] for i in sorted(keep))


def keep_outputs(ws: Workspace, data: dict, kind: str, rnd, unit: str | None = None, limit: int = OUT_KEPT) -> dict:
    """A test's output in the results is its last `limit` characters (a failing test: head and tail, the whole text
    saved for `tak show test:<path>$<name>`, tak/core/logs.py). The parsers return it whole."""
    for t in data.get("tests", []):
        o = t.get("stdout") or ""
        if t.get("status") == "fail":
            t["stdout"] = logs.keep(ws, kind, f"test:{t['path']}${t['name']}", o, limit, round=rnd, unit=unit)
        else:
            t["stdout"] = o[-limit:]
    return data


NA = "na"                       # the test-judge's unit: it rules on every "not applicable" record


def na_path(ws: Workspace) -> Path:
    return testunits.tests_dir(ws) / "not_applicable.json"


def na_verdict(ws: Workspace, name: str, verdict: str, reason: str) -> dict:
    na = read_json(na_path(ws), default={})
    if name not in na:
        raise TakError(f"no 'not applicable' record for {name}")
    if verdict not in ("agree", "disagree") or not reason.strip():
        raise TakError("usage: tak tests verdict <test> agree|disagree --reason TEXT")
    na[name] |= {"verdict": verdict, "judge_reason": reason}
    write_json(na_path(ws), na)
    return {"ok": True, name: verdict}


def verify_na(ws: Workspace) -> dict:
    na = read_json(na_path(ws), default={})
    open_ = [n for n, e in na.items() if e.get("verdict") not in ("agree", "disagree")]
    return ws.write_receipt("tests", NA, not open_, {"errors": [f"no verdict yet: {open_[:20]}"] if open_ else [],
                                                     "agreed": sum(e.get("verdict") == "agree" for e in na.values()),
                                                     "disagreed": sum(e.get("verdict") == "disagree"
                                                                      for e in na.values())})


def exclusions(ws: Workspace) -> list[dict]:
    """The translated tests left out of this workspace's count, as rows of tak/testing/leftout.py: the tests a map's
    case says the source skips too (`skip`), the source cases the test-judge agreed do not apply (or a plan's
    `dropped` did), and the ones no judge ruled on yet (`not_ruled_on`: listed, not left out of the count)."""
    # not at the top: tak.testing.translated.testmap imports this file
    from tak.testing.translated import testmap
    out = [leftout.row(n, "tests", "skipped_by_source", e["reason"], f"agent:{e['unit']}", evidence=[e["source"]])
           for n, e in testmap.skips(ws).items()]
    for n, e in (read_json(na_path(ws), default={}) or {}).items():
        who = f"agent:{e['unit']}" if e.get("unit") else "agent"
        if e.get("verdict") == "agree":
            out.append(leftout.row(n, "tests", "not_applicable", e.get("reason", ""),
                                   "plan" if e.get("dropped") else "judge", evidence=[e.get("source", "")]))
        elif e.get("verdict") is None:
            out.append(leftout.row(n, "tests", "not_ruled_on", e.get("reason", ""), who,
                                   evidence=[e.get("source", "")]))
    return out


def still_none(ws: Workspace, e: dict) -> bool:
    """A record made from a unit's map (tak/testing/translated/testmap.py): its case still has no target test in that map."""
    # not at the top: tak.testing.translated.testmap imports this file
    from tak.testing.translated import testmap
    m = testmap.load(ws, e["unit"]) or {"cases": []}
    return not any(c.get("target") for c in m["cases"] if c.get("source") == e.get("case"))


def count_ignored(ws: Workspace, data: dict) -> dict:
    """An ignored translated test is a test that did not pass (inih: `test_alloc` marked #[ignore] showed as 93/93),
    unless its unit's map says the source skips it too (a case's `skip`). A source case its translator left out as not
    applicable that the test-judge refused, and that the map still leaves out, counts as not passed too."""
    rows = leftout.rows(ws, owners=[sys.modules[__name__]])     # this workspace's books and, at the top of a split
                                                                 # repo, each module's
    skips = leftout.names(rows, ("skipped_by_source",))
    names = data.get("ignored_names") or []
    data["ignored_unexplained"] = [n for n in names if not leftout.match(skips, n)]
    data["skipped_by_source"] = [n for n in names if leftout.match(skips, n)]
    # refused by the judge and never written (cJSON: 9 NULL-pointer tests): not passed, not out of the total; each
    # record asked in its own workspace (a module's test map)
    data["not_written"] = sorted(n for sp in leftout.spaces(ws)
                                 for n, e in (read_json(na_path(sp), default={}) or {}).items()
                                 if e.get("verdict") == "disagree" and e.get("unit") and still_none(sp, e))
    data.setdefault("read", data["total"])          # what the runner read; the total below adds what the kit books
    data["total"] += len(data["ignored_unexplained"]) + len(data["not_written"])
    data["pass_rate"] = round(data["passed"] / data["total"], 4) if data["total"] else 0.0
    return data


def no_tests_why(ws: Workspace) -> str | None:
    """Why the run has no translated test to run, or None when it has (or may have) some. True only when the repo has
    no source test to translate (the analysis keeps none as `translate`/`both`, the inventory has no unit) and no test
    file is registered anywhere (this workspace, the top one, any module of a split repo). Then the test command is
    not run: most runners fail when they find no test (nextest "no tests to run", pytest exit 5, jest "No tests
    found"), and that failure is not a build error."""
    if any(read_json(p).get("files") for p in ws.top.tak.glob("**/tests/registered/*.json")):
        return None
    inv = testunits.inventory_path(ws)
    if (read_json(inv).get("units") if inv.exists() else analyze.base.tests_to_translate(ws.top)):
        return None
    return "no translated tests: the source has no test to translate (analysis) and no test file is registered"


def _not_read(ws: Workspace, n: int, why: str) -> None:
    trust.record(ws, "testfix", f"round_{n}", [why], next="the round's tests are not known: none counts as passed",
                 not_run=True, kind="testfix.round_not_read")


def run_tests(ws: Workspace, n: int, out: Path | None = None) -> dict:
    """Test round n's translated tests (into `out` instead: a run outside the rounds, donecheck.recheck)."""
    prof = ws.profile.target
    own = out is None
    out = out or results_path(ws, n)
    if out.exists():
        return read_json(out)
    if why := no_tests_why(ws):
        data = count_ignored(ws, junit.empty_results())
        data.update({"none": why, "at": now()})
        write_json(out, data)
        return data
    if not prof.test.strip():          # never "every test passed": the round is booked as not run
        data = junit.empty_results(unread=testcmd.NO_TEST_CMD, returncode=None, at=now())
        _not_read(ws, n, testcmd.NO_TEST_CMD)
        write_json(out, data)
        return data
    with ws.lock("build"):
        cmd = testcmd.test_command(prof, ws.profile.target_dir)
        res = run(cmd, cwd=ws.target, shell=True, env={**testcmd.test_env(prof), **testcmd.FRESH}, timeout=7200)
    data = testcmd.parse_results(prof, res.stdout, ws.target, res.stderr)
    broke = testcmd.runner_broke(data, res.returncode)      # asked before the kit's own bookings are added to the total
    nothing_ran = broke and not data["total"]
    if not data.get("unread") and not nothing_ran:  # nothing ran: a refused test is not known to be unwritten
        data = count_ignored(ws, data)
    elif data.get("unread") and res.returncode == 0:   # the runner ran and its output could not be read: no build error
        _not_read(ws, n, data["unread"])
    rec = logs.save(ws, "tests", "tests:run", cmd=cmd, exit=res.returncode, stdout=res.stdout, stderr=res.stderr,
                    round=n, also=["tests:build"] if broke else None)     # the whole round, for `tak show`
    if broke and not data.get("build_error"):
        data["build_error"] = res.stdout + res.stderr
    elif data.get("load_errors") and (why := _near(res.stderr, [Path(b["path"]).name.rsplit(".", 1)[0]
                                                                 for b in data["load_errors"]])):
        data["build_error"] += "\n--- the runner's output about these files ---\n" + why     # Node says why there
    if data.get("build_error"):
        data["build_error"] = logs.excerpt(data["build_error"], 6000, rec, ws)
    keep_outputs(ws, data, "tests", n)
    if broke and own and prof.check.strip():
        # a test runner's build errors are words for a person (no reader of the tool's format reads them): the
        # target's build check says which files fail, as every fixer's own check will
        b = build(ws)
        data["build_check"] = {"ok": b["ok"], "files": file_errors(b), **({"log": b["log"]} if b.get("log") else {}),
                               **({"fatal": b["fatal"]} if b.get("fatal") else {})}
    if rec.get("id"):
        data["log"] = rec["id"]
    data["returncode"] = res.returncode
    data["at"] = now()
    write_json(out, data)
    return data


def failures(ws: Workspace, n: int, router: Router | None = None) -> list[dict]:
    """Round n's failing translated tests as items, each with its draft of where its cause may be (`router`: the
    round's one, tak/testing/rounds.py items; else one of its own)."""
    data = read_json(results_path(ws, n))
    if router is None:
        router = Router(ws, moduletree.tree(ws))
    items = []
    if data.get("build_error"):
        items.append({"key": "tests:build", "kind": "test_build", "detail": data["build_error"],
                      "candidates": router.build(data["build_error"], key="tests:build")})
    for t in data["tests"]:
        if t["status"] != "fail":
            continue
        key = f"test:{t['path']}${t['name']}"
        items.append({"key": key, "kind": "test", "name": t["name"], "path": t["path"],
                      "detail": t["stdout"],
                      "candidates": router.rank(f"{t['path']} {t['name']} {t['stdout'][:2000]}", key=key)})
    return items
