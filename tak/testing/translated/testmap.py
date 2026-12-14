"""The test translator's map of the tests it wrote: each source test case -> the target tests that translate it, or
`none` with a reason. tak checks the source side by citation and the target side with the target's runner, not by a
pattern.

A test unit is one source test file.

Now:
- The draft: the cases of the source file (`source_draft`, tak/testing/translated/sourcelist.py): the ones the source's runner
  lists (a case of these left out of the map is an error, tests.map_runner), else the ones the source language's
  parser finds (@test.name), a hint (tak/run/hints.py): the translator maps the file's test cases, the draft's or ones
  it missed; a case of the parser's left out of the map is one line of the warnings book (`tests.map_draft`), not an
  error. A case is cited as `<file>:<line>` and the line must hold its name (tak/core/evidence.py).
- The map (`tak tests map <unit> <file.json>`, kept in .tak/tests/maps/):
    {"cases": [{"source": "tests/t.c:8", "name": "test_x", "target": ["eval::x"]},
               {"source": "tests/t.c:20", "name": "test_y", "none": "na", "why": "..."},
               {"source": "tests/t.c:31", "name": "helper", "none": "not_a_test", "why": "..."}],
     "support": null}
  `target`: the names the runner shows (`tak tests list <unit>`); one source case may become several tests and
  several cases one test. `none`: `na` (the target cannot have what it checks; `dropped`: a name the plan leaves
  out) or `not_a_test` (a match of the draft that is no test case). Every `none` goes to the test-judge.
- The runner: the target profile's `test_list` lists the tests it sees in the unit's files, without running them.
  Every target name of the map must be one of them, and every one of them must be in the map. When the files do not
  build yet (another unit's file in the same crate or package, a library item the gate finds missing), the unit is
  not failed: it waits for the gate, and after the gate one listing of every test checks every unit (`confirm`).
  A runner that lists file by file (TS: the kit's runner/list.mjs, Java: TakTest.java --list) names the files that
  did not load (`failed_files`): a unit with one of them waits the same way, the others are checked.
- A target whose recipe lists no tests (a drafted profile, a recipe written without `list_tests`): each target name
  of the map must be defined in the unit's files (`defined_in`); a test the map does not name is not seen
  (tak/testing/unmeasured.py says so).
- A probe unit (no source file: its cases are a facade's recorded probes) has no map: the runner sees a test in its
  file (`verify_probe`).
"""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

from tak.core import checks, lexical, logs
from tak.core import evidence as ev
from tak.core.util import (
    TakError,
    json_file,
    now,
    read_json,
    run_timed,
    slug,
    write_json,
)
from tak.run import recipe
from tak.run.ws import Workspace
from tak.source import moduletree
from tak.testing.target import symbols
from tak.testing.target.symbols import def_reader, defines
from tak.testing.translated import junit, runnerlist, sourcelist, tests, testunits
from tak.testing.translated.testcmd import test_env
from tak.units.plan import dropped as plan_dropped

NONE_KINDS = ("na", "not_a_test")
WHY_MIN = 10
CONFIRM = "confirm"             # the tests phase's unit that checks every map once the tests build (after the gate)
WAIT = "wait_gate"              # a unit whose files did not build when it was checked: the confirm step checks it
RUNNER = "runner"               # a unit's tests checked against the runner's list
NAMES = "names"                 # a target with no list of its tests: each target name defined in the unit's files
LIST_TIMEOUT = runnerlist.LIST_TIMEOUT


def runner_checked(ws: Workspace) -> bool:
    """The target lists its tests: maps are asked for and checked by its runner."""
    return runnerlist.lists(ws.profile.target.test_list, PARSERS)


def maps_dir(ws: Workspace) -> Path:
    return ws.tak / "tests" / "maps"


def map_path(ws: Workspace, tid: str) -> Path:
    return maps_dir(ws) / f"{slug(tid)}.json"


def load(ws: Workspace, tid: str) -> dict | None:
    p = map_path(ws, tid)
    return read_json(p, default=None)


def _unit(ws: Workspace, tid: str) -> dict:
    testunits.check_unit(ws, tid)
    return next(u for u in testunits.inventory(ws)["units"] if u["id"] == tid)


# ---- the draft: the source's runner, else the parser's test cases (tak/testing/translated/sourcelist.py)

def source_draft(ws: Workspace, unit: dict) -> list[dict]:
    """The draft of the cases of the unit's source files (a hint): [{source, name, by}]."""
    return sourcelist.draft(ws, unit)


# ---- the map an agent submits

def _shape(data) -> list[str]:
    if not isinstance(data, dict) or not isinstance(data.get("cases"), list):
        return ['the map is a JSON object {"cases": [...], "support": null | "<why>"}']
    probs = []
    if data.get("support") is not None and not (isinstance(data["support"], str) and data["support"].strip()):
        probs.append("`support` is null or a reason (a string)")
    for i, c in enumerate(data["cases"]):
        at = f"cases[{i}]"
        if not isinstance(c, dict):
            probs.append(f"{at}: an object {{source, name, target | none + why}}")
            continue
        if not isinstance(c.get("source"), str) or not c["source"].strip():
            probs.append(f"{at}: `source` is the case's <source file>:<line>")
        if not isinstance(c.get("name"), str) or not c["name"].strip():
            probs.append(f"{at}: `name` is the case's name as the source writes it (on that line)")
        tg = c.get("target", [])
        if not isinstance(tg, list) or not all(isinstance(x, str) and x.strip() for x in tg):
            probs.append(f"{at}: `target` is a list of target test names (as `tak tests list` shows them)")
            continue
        none = c.get("none")
        if none is None and not tg:
            probs.append(f"{at}: give `target` (the tests that translate it) or `none` (e.g. {' | '.join(NONE_KINDS)}) "
                         "with `why`")
        if c.get("skip") is not None and (not isinstance(c["skip"], str) or not c["skip"].strip() or not tg
                                          or none is not None):
            probs.append(f"{at}: `skip` says where and why the source skips this case; the case has its `target` "
                         "tests (they skip themselves the target's way) and no `none`")
        if none is not None:
            if not isinstance(none, str) or not none.strip():
                probs.append(f"{at}: `none` says in a word why there is no test ({', '.join(NONE_KINDS)}, or your own)")
            if tg:
                probs.append(f"{at}: a case with target tests has no `none`")
            if c.get("dropped"):
                if none != "na":
                    probs.append(f"{at}: `dropped` goes with none = na")
            elif not (c.get("why") or "").strip():
                probs.append(f"{at}: `why` says why (the test-judge reads it)")
    return probs


def form_advice(ws: Workspace, tid: str, m: dict) -> None:
    """Advice on how a map is written (lint `tests.map_form`): a `none` of a kind the kit has no word for, a reason
    shorter than WHY_MIN. The judge reads them all the same."""
    odd = [f"{c['source']} `{c['name']}`: none = {c['none']!r}" for c in m["cases"]
           if c.get("none") is not None and c["none"] not in NONE_KINDS]
    short = [f"{c['source']} `{c['name']}`" for c in m["cases"] if c.get("none") is not None
             and not c.get("dropped") and len((c.get("why") or "").strip()) < WHY_MIN]
    if odd:
        checks.fail(ws, "tests.map_form", tid, f"`none` of a kind the kit does not know ({', '.join(NONE_KINDS)} "
                    f"are): {'; '.join(odd[:10])}; the test-judge reads it as a test left out", unit=tid)
    if short:
        checks.fail(ws, "tests.map_form", tid, f"a reason under {WHY_MIN} characters: {', '.join(short[:10])}",
                    unit=tid)


# ---- the test-judge's sample of maps (no source runner counts their cases)

def submit(ws: Workspace, tid: str, path: str) -> dict:
    """Keep the map of one test unit (its shape is checked now; what it says, by `tak verify tests <unit>`)."""
    _unit(ws, tid)
    data = json_file(path)
    if probs := _shape(data):
        raise TakError("the map is not written: " + "; ".join(probs[:20]))
    rec = {"unit": tid, "at": now(), "cases": data["cases"], "support": data.get("support")}
    write_json(map_path(ws, tid), rec)
    return {"ok": True, "map": str(map_path(ws, tid)), "cases": len(data["cases"]),
            "next": f"tak verify tests {tid} --ws {ws.root}"}


def _ref_file(ref: str) -> str:
    got = ev.lines_of(ev.unquote(ref))
    return got[0] if got else ""


def _covers(c: dict, d: dict) -> bool:
    """Map case `c` answers draft case `d`: the same file, and the same name or the line in the cited lines."""
    a, b = ev.lines_of(ev.unquote(c["source"])) or ("", 0, 0), ev.lines_of(d["source"])
    if not b or a[0] != b[0]:
        return False
    return c["name"] == d["name"] or a[1] <= b[1] <= a[2]


def source_problems(ws: Workspace, unit: dict, m: dict) -> dict:
    """What the map says wrong about the source: {"refs": [...], "missed": [draft cases it does not answer]}."""
    own = set(unit.get("source_files") or [])
    refs, seen = [], set()
    for c in m["cases"]:
        f = _ref_file(c["source"])
        if f and f not in own:
            refs.append(f"{c['source']}: not this unit's source file ({', '.join(sorted(own))})")
        elif p := ev.cited(ws, c["source"], c["name"], where=("source",), contains=c["name"]):
            refs.append(p)
        key = (f, c["name"], c["source"])
        if key in seen:
            refs.append(f"{c['source']} `{c['name']}` is in the map twice")
        seen.add(key)
    missed = [d for d in source_draft(ws, unit) if not any(_covers(c, d) for c in m["cases"])]
    return {"refs": refs, "missed": missed}


# ---- the runner's list

def _run(ws: Workspace, cmd: str, timeout: int = LIST_TIMEOUT, env: dict | None = None):
    prof = ws.profile.target
    cmd = cmd.replace("{target_dir}", shlex.quote(str(ws.profile.target_dir)))
    return run_timed(cmd, timeout, cwd=ws.target, shell=True, env={**test_env(prof), **(env or {})})


# ---- lists side by side
# The test translators of a run each list their own file (`tak tests list`, `tak verify tests`, `tak lint tests`),
# and a list writes in the target (the runner compiles the test file), so the lists ran one at a time behind the
# build lock: in a ts->scala run a list held the lock 5.5 s and waited 32.6 s for it (medians of 113 lists), and
# the waits of the agents added up to more than the step's own length. A list command that names $TAK_SLOT says
# two calls of it may run at once:
# everything a call writes goes in a folder named with its slot (`--out .tak-test/list.${TAK_SLOT:-0}`), and a call
# given a slot builds nothing the other calls read (profiles/targets/java/runner/tak_once.py exits 75 then). tak
# gives such a call one of `list_jobs` places, its number as TAK_SLOT, and the build lock shared; a call that exits
# non-zero (it would have had to build, it timed out, it broke) is run again alone, TAK_SLOT empty, and only that
# run is reported. A call that ends with exit 0 is taken, also when the runner says a test file did not load: it
# read what a list alone reads (nothing is built while the lock is held shared), and nearly every such answer is
# an agent's test file that does not compile yet; running each again alone would put most lists back in one line.
SLOT = "TAK_SLOT"
_NAMES_SLOT = re.compile(r"\$\{?TAK_SLOT\b")
# One compiler of a JVM language keeps 3 to 4 CPUs busy. Measured on 12 CPUs with a one-off script (since deleted):
# three lists at once took 36% (Scala) and 38% (Kotlin) less time than one at a time and four no less than three,
# while a call's own time doubled. The numbers are those two tools': they are used only for a list command that
# names $TAK_SLOT, which today the three JVM targets do. A lister of another kind that names it should be measured
# first; the run's config (tests.list_jobs) and $TAK_LIST_JOBS set the number without touching these.
LIST_CPUS = 4
LIST_JOBS_MOST = 4


def list_jobs(ws: Workspace) -> int:
    """Lists that may run side by side: $TAK_LIST_JOBS, else the config's tests.list_jobs, else by the CPUs this
    process may use. 1: never (each list alone behind the build lock, the brake of a machine with no CPU to spare)."""
    if env := os.environ.get("TAK_LIST_JOBS"):
        return max(1, int(env))
    n = int(ws.config.get("tests", {}).get("list_jobs", 0) or 0)
    return n if n > 0 else max(1, min(LIST_JOBS_MOST, len(os.sched_getaffinity(0)) // LIST_CPUS))


def names_slot(cmd: str) -> bool:
    return bool(_NAMES_SLOT.search(cmd or ""))


def beside(ws: Workspace, k: int, call):
    """`call(env)` (a command's result, or None when it ran nothing) as one of at most `k` at once: in a place of
    its own with the build lock shared, then alone when that did not end with exit 0. k < 2, or this thread already
    holds the build lock: alone, as every list ran before."""
    if k < 2 or ws.holding("build"):
        with ws.lock("build"):
            return call({SLOT: ""})
    with ws.place("build", k) as n:
        with ws.lock("build", shared=True):
            got = call({SLOT: str(n)})
        if got is None or got.returncode == 0:
            return got
        with ws.lock("build"):                  # still in its place: at most k calls stand in line to run alone
            return call({SLOT: ""})


# JUnit, file by file: the tests a runner of the kit lists without running them, read by the parser of the test
# rounds (junit.parse_junit), so a listed name is the name a round reports (`describe > test`, `Nested > testX`); a
# skipped or todo test is listed too (ignored). A file that did not load is in `failed_files`, the others count.
def _junit_tests(data: dict, path: str | None = None) -> list[dict]:
    return ([{"name": t["name"], "path": path or t["path"], "file": path or t["path"], "ignored": False}
             for t in data["tests"] if t["path"] or path]
            + [{"name": n, "path": path or "", "file": path or "", "ignored": True}
               for n in data.get("ignored_names") or []])


# TypeScript (node:test): `targets` compiles the tests and prints the files a round runs, `cmd` is runner/list.mjs
# (one JSON line per file: file, exit, junit, stderr)
def _compiled(ws: Workspace, js: str) -> str:
    """The test file the agents edit for a compiled file (the profile's test_path, as for a round's results)."""
    tp = ws.profile.target.test_path or []
    return re.sub(tp[0], tp[1], js) if len(tp) == 2 else js


def _node_targets(ws: Workspace, tl: dict, env: dict | None = None) -> dict[str, str]:
    res = _run(ws, _part(tl, "targets"), 600, env)
    return {_compiled(ws, js): js for js in (x.strip() for x in res.stdout.splitlines())
            if js and (ws.target / js).is_file()}


def _node_scope(ws: Workspace, info: dict, files: list[str] | None) -> str | None:
    js = sorted(info.values()) if files is None else [info[f] for f in sorted(set(files)) if f in info]
    return " ".join(shlex.quote(j) for j in js) or None


def _node_parse(ws: Workspace, info: dict, out: str) -> dict:
    back = {js: f for f, js in info.items()}
    loaded, failed, seen = runnerlist.node_files(out, lambda js: back.get(js, _compiled(ws, js)), str.strip)
    found = [t for f, data in loaded for t in _junit_tests(data, f)]
    return {"tests": found, "failed": [] if seen else ["(no list)"], "failed_files": failed}


# a kit runner's list mode (Java's TakTest.java --list, the runners of other targets): `cmd` builds what it needs
# and prints JUnit XML of the tests it would run; each test's `file` is its path from the target root
def _none_targets(ws: Workspace, tl: dict, env: dict | None = None) -> None:
    return None


def _files_scope(ws: Workspace, info, files: list[str] | None) -> str | None:
    """`--files a,b`: the unit's test files in the target's language (its `exts`)."""
    if files is None:
        return ""
    exts = tuple(ws.profile.target.exts) or ("",)
    own = sorted(f for f in set(files) if f.endswith(exts))
    return f"--files {shlex.quote(','.join(own))}" if own else None


def _junit_list_parse(ws: Workspace, info, out: str) -> dict:
    if "<testsuites" not in out:
        return {"tests": [], "failed": ["(no list)"], "failed_files": {}}
    data = junit.parse_junit(out)
    failed = {b["path"]: f"{b['path']} did not load when its tests were listed:\n{b['detail']}".strip()
              for b in data.get("load_errors") or []}
    return {"tests": [t for t in _junit_tests(data) if t["file"] not in failed], "failed": [],
            "failed_files": failed}


def _by_command(parser: str):
    """A list reader given as a command (cmd:<command>, tak/run/recipe.py): a recipe's, or a script beside the
    profile (profiles/targets/rust/runner/nextest.py). {scope} is the files to list (shell-quoted; empty: every test);
    the reader prints the common form, each test with its `file` (`path`: how a round names it, when not the file),
    and the files that did not load."""
    cmd = parser[len(recipe.CMD):]

    def scope(ws, info, files):
        return " ".join(shlex.quote(f) for f in files) if files else ""

    def parse(ws, info, out):
        got, why = recipe.run_reader(cmd, out, cwd=ws.target, env=test_env(ws.profile.target))
        lc = recipe.list_common(got or {})
        tests = [{"name": t["name"], "path": t["path"], "file": t["file"], "ignored": t["ignored"]}
                 for t in lc["tests"]]
        return {"tests": tests, "failed": got is None or bool(lc["build_error"]), "failed_files": lc["failed_files"],
                **({"why": why or lc["build_error"]} if why or lc["build_error"] else {})}

    return _none_targets, scope, parse


PARSERS = {"node_list_junit": (_node_targets, _node_scope, _node_parse),
           "junit_list": (_none_targets, _files_scope, _junit_list_parse)}

# What a list reader reads besides the output of `list_tests.cmd`: {reader: {key of `list_tests`: what that command
# prints, as the reader reads it}}. tak/testing/readers.py shows it next to the reader's name (the recipe-writer's brief,
# `tak parse --list`) and `tak verify recipe` sends back a recipe that names the reader without the key. A reader added to PARSERS that runs a second command says so here. (A reader given as a
# command runs what it needs itself: nextest.py asks `cargo metadata`, gotest.py `go list`.)
NEEDS = {"node_list_junit": {"targets": "the test files the runner loads (JavaScript; built first when the code is "
                                        "compiled), one path per line, relative to the repo"}}


def _part(tl: dict, key: str) -> str:
    """A command of `list_tests` its reader needs (NEEDS): a recipe frozen without it is named, not a KeyError."""
    if not tl.get(key):
        raise TakError(f"the target recipe's `list_tests` has no `{key}`, which its reader `{tl.get('parser')}` needs "
                       f"({NEEDS.get(tl.get('parser'), {}).get(key, 'a second command')}); `tak verify recipe target` "
                       "sends such a recipe back, so this one was frozen before that check (or out of tries): report "
                       f"it with `tak recipe wrong target --key list_tests` or start the run again")
    return tl[key]


def listed(ws: Workspace, files: list[str] | None, unit: str | None = None) -> dict:
    """The tests the target's runner sees in `files` (None: every test): {"ok", "tests": [{name, path, file,
    ignored}], "failed_files": {file: why}, "error", "log"}. Not ok: the files did not build (or the runner failed):
    no answer on them. A runner that lists file by file names the files that did not load in `failed_files`; the
    other files' tests are known."""
    tl = ws.profile.target.test_list
    targets, scope, parse = PARSERS.get(tl["parser"]) or _by_command(tl["parser"])
    last: dict = {}

    def call(env: dict):
        last["info"] = targets(ws, tl, env)
        last["sc"] = sc = scope(ws, last["info"], files)
        if sc is None:
            return None
        last["cmd"] = tl["cmd"].replace("{scope}", sc)
        return _run(ws, last["cmd"], env=env)

    # a list with a second command (`targets`: it builds, and its exit is not read) stays alone
    k = list_jobs(ws) if names_slot(tl["cmd"]) and not (tl.get("targets") or "").strip() else 1
    res = beside(ws, k, call)
    if res is None:
        return {"ok": True, "tests": [], "scope": None, "failed_files": {}}
    info, sc, cmd = last["info"], last["sc"], last["cmd"]
    got = parse(ws, info, res.stdout)
    ok = res.returncode == 0 and not got["failed"]
    ff = got.get("failed_files") or {}
    rec = logs.save(ws, "tests", "tests:list", cmd=cmd, exit=res.returncode, stdout=res.stdout, stderr=res.stderr,
                    unit=unit) if not ok or ff else {}
    return {"ok": ok, "tests": got["tests"], "scope": sc,
            "failed_files": {f: logs.excerpt(e, 3000, rec, ws) for f, e in ff.items()},
            **({"error": logs.excerpt(res.stderr + res.stdout, 4000, rec, ws), "log": rec.get("id")} if not ok
               else {})}


def short_name(name: str) -> str:
    """A test's own name: the last part of a nested name (`describe > x`, `mod::x`). `::` is how some runners
    write a module path before the name; a runner with another mark gives the test's own name through its reader,
    and then nothing is cut."""
    return name.rsplit(junit.NEST, 1)[-1].rsplit("::", 1)[-1].strip()


def defined_in(ws: Workspace, name: str, files: list[str], defs=None, text_only: bool = False) -> list[str]:
    """The files of `files` (target paths) that define the test `name` (its own name): the target's symbols tool,
    else the parser, when the name is a code name; else (a test named by a string, a target with neither,
    `text_only`) the name outside comments. A name written only in a comment is no test (cJSON's translator did
    that)."""
    short = short_name(name)
    files = [f for f in files if (ws.target / f).is_file()]
    if not short:
        return []
    if not text_only and def_reader(ws) and re.fullmatch(r"[A-Za-z_$][\w$]*", short):
        defs = defs or symbols.Defs(ws)
        return [f for f in files if defines(ws, f, short, defs)]
    rx = re.compile(rf"(?<![\w$]){re.escape(short)}(?![\w$])")
    return [f for f in files if rx.search(lexical.strip((ws.target / f).read_text(errors="replace"),
                                                         ws.profile.target))]


def run_keys(ws: Workspace, tests_: list[dict], unit: str | None = None) -> dict[tuple[str, str], dict]:
    """The other way of `file_of`: each test declared by its file ({path: a target file, name}) as a round names it,
    from the target's runner asked once on those files: {(path, name) declared: {"keys": [(path, name)], "ignored",
    "seen": [the names the runner sees in that file], "error": why the runner gave no answer on it}}. A test reader's
    `path` is not always the file the brief asks for (a test binary, a package), nor its name the short one an
    implementer writes (`round_trip_struct` for `tests::round_trip_struct`): the same name in that file first (every
    one: the same test in two binaries must pass in both), else the one test whose last part is the name. Two such:
    no key, `seen` names both. A declared path that is no file, or a target that lists no tests: left out."""
    if not runner_checked(ws):
        return {}
    files = {(t["path"], t["name"]): f for t in tests_ if (f := testunits.target_rel(ws, t["path"]))}
    if not files:
        return {}
    try:
        got = listed(ws, sorted(set(files.values())), unit=unit)
    except TakError as e:               # a recipe whose list lacks a command its reader needs
        got = {"ok": False, "tests": [], "error": str(e)}
    ff = got.get("failed_files") or {}
    out = {}
    for (path, name), f in files.items():
        mine = [t for t in got.get("tests") or [] if t.get("file") == f]
        hit = [t for t in mine if t["name"] == name] or [
            t for t in mine if t["name"].endswith(("::" + name, junit.NEST + name))]
        if len({t["name"] for t in hit}) > 1:
            hit = []
        err = ff.get(f) or ("" if got.get("ok") else str(got.get("error") or "the runner did not list the tests"))
        out[(path, name)] = {"keys": list(dict.fromkeys((t["path"], t["name"]) for t in hit)),
                             "ignored": bool(hit) and all(t.get("ignored") for t in hit),
                             "seen": sorted({t["name"] for t in mine}), "error": "" if hit else err}
    return out


# ---- the check

def _shared(ws: Workspace, tid: str, files: set[str]) -> set[str]:
    """Target names other units map whose registered files share one with `files` (a helper file two units use)."""
    out: set[str] = set()
    for p in maps_dir(ws).glob("*.json") if maps_dir(ws).exists() else []:
        m = read_json(p)
        if m.get("unit") != tid and files & set(testunits.registered_unit_files(ws, m.get("unit", ""))):
            out |= {n for c in m.get("cases") or [] for n in c.get("target") or []}
    return out


def runner_problems(ws: Workspace, tid: str, unit: dict, m: dict, listing: dict) -> tuple[list, int]:
    """The map against the runner: (errors, how many tests of the map it sees)."""
    files = set(testunits.registered_unit_files(ws, tid))
    seen = {t["name"] for t in listing["tests"] if t["file"] in files}
    mapped = {n for c in m["cases"] for n in c.get("target") or []}
    probs = []
    if "support" in unit:
        if seen and (p := checks.fail(
                ws, "tests.support_has_tests", tid,
                f"a support file (the analysis: {unit['support']}) holds no test of its own, so its translation has "
                f"none, but the runner sees {len(seen)} in your files: {sorted(seen)[:20]}. Remove them (the tests "
                "that use it are other units). If the source file does have test cases of its own, the analysis "
                "was wrong.", unit=tid)):
            probs.append(p)
        return probs, 0
    if unknown := sorted(mapped - seen):
        probs.append(checks.fail(
            ws, "tests.map_unknown_target", tid,
            f"the runner sees no test named {unknown[:20]} in your files ({', '.join(sorted(files))}); it sees "
            f"{sorted(seen)[:40]} (`tak tests list {tid} --ws {ws.root}`). A name in a comment, a string or a helper "
            "is no test: write the test, and give the names as the runner shows them.", unit=tid))
    if extra := sorted(seen - mapped - _shared(ws, tid, files)):
        probs.append(checks.fail(
            ws, "tests.map_extra", tid,
            f"the runner sees tests in your files that the map gives to no source case: {extra[:20]}. Add each to "
            "the target of the source case it translates, or remove a test the source does not have.", unit=tid))
    return [p for p in probs if p], len(seen & mapped)


def name_problems(ws: Workspace, tid: str, unit: dict, m: dict, files: list[str]) -> tuple[list, int]:
    """The map against the unit's files on a target that lists no tests: each target name is in them, outside
    comments. Advice (tests.map_name): a recipe with no list of tests is one whose tools tak does not know, so no tool
    of a profile is run, and a name in the text is no proof of a test. A test the map does not name, and a support
    unit's tests, are not seen."""
    if "support" in unit:
        return [], 0
    mapped = sorted({n for c in m["cases"] for n in c.get("target") or []})
    unknown = [n for n in mapped if not defined_in(ws, n, files, text_only=True)]
    p = checks.fail(
        ws, "tests.map_name", tid,
        f"no test named {unknown[:20]} is in your files ({', '.join(sorted(files))}), comments left out: the target's "
        "recipe lists no tests, so tak looks for each name in the files. A name in a comment is no test: write the "
        "test, and give the names as the test writes them.", unit=tid) if unknown else None
    return ([p] if p else []), len(mapped) - len(unknown)


def _sync_na(ws: Workspace, tid: str, m: dict) -> list[str]:
    """Each `none` of the map is a record the test-judge rules on (tak/testing/translated/tests.py not_applicable.json), keyed
    `<source file>::<name>`; one that needs a name the plan leaves out on purpose (`dropped`, a sidecar's) takes the
    plan's reason and no judge. A record of this unit the map no longer has goes, whatever its verdict (its case has
    tests now, or is answered another way)."""
    na = read_json(tests.na_path(ws), default={})
    want, probs, changed, judge = {}, [], False, False
    for c in m["cases"]:
        if not c.get("none"):
            continue
        src = _ref_file(c["source"])
        key = f"{src}::{c['name']}"
        want[key] = c
        if c.get("dropped"):
            if na.get(key, {}).get("dropped") == c["dropped"]:
                continue
            d = plan_dropped(ws, moduletree.tree(ws))
            if c["dropped"] not in d:
                probs.append(f"{c['source']}: `dropped` {c['dropped']!r}: no plan leaves it out (the sidecars' "
                             f"\"dropped\": {sorted(d)[:20]}); write the test against the source behaviour")
                continue
            why = f"the plan of {d[c['dropped']]['node']} leaves out `{c['dropped']}`: {d[c['dropped']]['reason']}"
            na[key] = {"source": src, "reason": why, "dropped": c["dropped"], "verdict": "agree",
                       "judge_reason": "decided at plan (the sidecar's \"dropped\")", "kind": "na",
                       "case": c["source"], "unit": tid, "at": now()}
            changed = True
            continue
        e = na.get(key)
        if e and e.get("reason") == c["why"] and e.get("kind") == c["none"]:
            continue
        na[key] = {"source": src, "reason": c["why"], "kind": c["none"], "case": c["source"], "unit": tid,
                   "verdict": None, "at": now()}
        changed = judge = True
    for key in [k for k, e in na.items() if e.get("unit") == tid and k not in want]:
        del na[key]
        changed = True
    if changed:
        write_json(tests.na_path(ws), na)
    if judge:
        ws.receipt_path("tests", tests.NA).unlink(missing_ok=True)          # judged again
    return probs


def refused(ws: Workspace, tid: str) -> dict[str, dict]:
    """The `none` cases of this unit's map the test-judge refused (they do apply to the target): key -> record."""
    return {k: e for k, e in read_json(tests.na_path(ws), default={}).items()
            if e.get("unit") == tid and e.get("verdict") == "disagree" and tests.still_none(ws, e)}


def skips(ws: Workspace) -> dict[str, dict]:
    """The target tests a translator's map says the source skips too (a case's `skip`): the runner reports them as
    skipped, and they stay out of the count. name -> {unit, source, reason}."""
    out: dict[str, dict] = {}
    for p in sorted(maps_dir(ws).glob("*.json")) if maps_dir(ws).exists() else []:
        m = read_json(p)
        for c in m.get("cases") or []:
            if isinstance(c, dict) and c.get("skip"):
                for n in c.get("target") or []:
                    out[n] = {"unit": m.get("unit", ""), "source": c.get("source", ""), "reason": c["skip"]}
    return out


def verify(ws: Workspace, tid: str, unit: dict, listing: dict | None = None) -> dict:
    """The check of one test unit (tak verify tests <unit>): its map, by the runner's list, else by name."""
    files = testunits.registered_unit_files(ws, tid)
    rec = read_json(testunits.tests_dir(ws) / "registered" / f"{slug(tid)}.json", default={"files": []})
    probs: list = []
    if not rec["files"]:
        probs.append("no translated test files registered (use `tak tests register`)")
    probs += [f"missing {f}" for f in rec["files"] if testunits.target_rel(ws, f) is None]
    m = load(ws, tid)
    extra: dict = {}
    if m is None:
        probs.append(f"no map of the source cases to your tests: see the cases and the runner's names with `tak tests "
                     f"list {tid} --ws {ws.root}`, then `tak tests map {tid} <map.json> --ws {ws.root}`")
    else:
        said = m.get("support")              # the translator: this file holds no test of its own
        if said and "support" not in unit:
            unit = {**unit, "support": f"the translator: {said}"}
        form_advice(ws, tid, m)
        sp = source_problems(ws, unit, m)
        if sp["refs"]:
            probs.append(checks.fail(ws, "tests.map_source", tid, "the map's source cases do not hold: "
                                     + "; ".join(sp["refs"][:15]), unit=tid))
        runner = [d for d in sp["missed"] if d["by"] == "runner"]
        other = [d for d in sp["missed"] if d["by"] != "runner"]
        if runner:          # the source's runner listed these: a count of the old code's own tests
            probs.append(checks.fail(
                ws, "tests.map_runner", tid,
                f"the source's runner lists {len(runner)} test cases of this file the map does not have: "
                + ", ".join(f"{d['source']} `{d['name']}`" for d in runner[:20])
                + ". Map each: its target tests, or `none` with why (a judge reads it).", unit=tid))
        if other and not said:
            checks.fail(
                ws, "tests.map_draft", tid,
                f"the map does not have {len(other)} source cases the draft finds: "
                + ", ".join(f"{d['source']} `{d['name']}`" for d in other[:20]), unit=tid)
        probs = [p for p in probs if p]
        if files and not probs and not runner_checked(ws):
            got, n = name_problems(ws, tid, unit, m, files)
            probs += got
            extra = {"listed": NAMES, "cases": n}
        elif files and not probs:
            listing = listing or listed(ws, files, unit=tid)
            unloaded = sorted(set(files) & set(listing.get("failed_files") or {}))
            if listing["ok"] and not unloaded:
                got, n = runner_problems(ws, tid, unit, m, listing)
                probs += got
                extra = {"listed": RUNNER, "cases": n}
            else:
                extra = {"listed": WAIT, "cases": 0, "list_error": listing.get("error") if not listing["ok"] else
                         "\n".join(listing["failed_files"][f] for f in unloaded)}
        if not probs:       # a file said to be a helper: each case of the draft is a `not_a_test` the judge reads
            probs += _sync_na(ws, tid, {**m, "cases": m["cases"] + (
                [{"source": d["source"], "name": d["name"], "target": [], "none": "not_a_test",
                  "why": f"the translator says the file holds no test of its own: {said}"} for d in other]
                if said else [])})
        if not probs and (no := refused(ws, tid)) and (p := checks.fail(
                ws, "tests.map_refused", tid,
                f"the test-judge refused {len(no)} of your `none` cases: they do apply to the target: "
                + "; ".join(f"{e['case']} ({e.get('judge_reason', '')})" for e in list(no.values())[:20])
                + ". Write their tests against the source behaviour and give the case its tests as `target` (a test "
                "that fails is the right answer when the target lacks what it checks).", unit=tid)):
            probs.append(p)
        extra |= {"source_cases": len(m["cases"]), "none": sum(1 for c in m["cases"] if c.get("none")),
                  **({"support_said": said} if said else {}),
                  "draft_by": sorted({v["by"] for v in sourcelist.draft_by(ws, unit).values()})}
    return ws.write_receipt("tests", tid, not probs, {
        "errors": probs, "cases": extra.pop("cases", 0), "files": rec["files"], **extra,
        **({"support": True} if "support" in unit else {})})


def verify_probe(ws: Workspace, tid: str, unit: dict, listing: dict | None = None) -> dict:
    """A probe unit's check (a facade's recorded probes: no source file, no map): its files are registered and the
    runner sees a test in them; a target that lists no tests: the files are there."""
    files = testunits.registered_unit_files(ws, tid)
    rec = read_json(testunits.tests_dir(ws) / "registered" / f"{slug(tid)}.json", default={"files": []})
    probs: list = []
    if not rec["files"]:
        probs.append(f"no translated test files registered (`tak tests register {tid} <file> --ws {ws.root}`)")
    probs += [f"missing {f}" for f in rec["files"] if f not in files and not any(Path(r).name == Path(f).name
                                                                               for r in files)]
    extra: dict = {"cases": 0}
    if files and not probs and runner_checked(ws):
        listing = listing or listed(ws, files, unit=tid)
        unloaded = sorted(set(files) & set(listing.get("failed_files") or {}))
        if listing["ok"] and not unloaded:
            n = sum(1 for t in listing["tests"] if t["file"] in set(files))
            extra = {"listed": RUNNER, "cases": n}
            if not n and (p := checks.fail(
                    ws, "tests.probe_tests", tid, f"the runner sees no test in your files ({', '.join(files)}): "
                    f"write one test per recorded probe ({unit.get('est_cases', '?')}).", unit=tid)):
                probs.append(p)
        else:
            extra = {"listed": WAIT, "cases": 0, "list_error": listing.get("error") if not listing["ok"] else
                     "\n".join(listing["failed_files"][f] for f in unloaded)}
    elif files and not probs:
        extra = {"listed": NAMES, "cases": 0}
    return ws.write_receipt("tests", tid, not probs, {"errors": probs, "files": rec["files"], "probe": True,
                                                      **extra})


def check(ws: Workspace, unit: dict, listing: dict | None = None) -> dict:
    """The check of one unit of the inventory: a probe unit's files, else the translator's map."""
    if unit.get("package"):
        return verify_probe(ws, unit["id"], unit, listing)
    return verify(ws, unit["id"], unit, listing)


def confirmable(ws: Workspace) -> list[dict]:
    """The units the confirm step checks again: checked once already (a receipt), with a map (or a probe unit). A unit
    not checked yet waits for its translator's own check."""
    return [u for u in testunits.inventory(ws)["units"] if ws.receipt("tests", u["id"])
            and (u.get("package") or load(ws, u["id"]) is not None)]


def verify_confirm(ws: Workspace) -> dict:
    """After the gate (every test builds): one listing of every test, and each unit checked by it again. A unit
    whose map does not hold now has its receipt failed: `bad` names it, for the agent that builds the measure (said
    once when it hands in, tak/phases/measure/measure.py `measured`). A unit one of whose files did not load when listed (a
    runner that lists file by file) still waits: it is named in `waiting` (the test round reports that file)."""
    listing = listed(ws, None, unit=CONFIRM)
    bad: dict[str, list] = {}
    waiting: dict[str, str] = {}
    checked = 0
    if listing["ok"]:
        for u in confirmable(ws):
            checked += 1
            got = check(ws, u, listing=listing)
            if not got["ok"]:
                bad[u["id"]] = got["errors"]
            elif got.get("listed") == WAIT:
                waiting[u["id"]] = (got.get("list_error") or "")[:600]
    return ws.write_receipt("tests", CONFIRM, listing["ok"] and not bad, {
        "errors": ([f"the runner could not list the tests: {listing.get('error', '')}"] if not listing["ok"] else [])
        + [f"{t}: {'; '.join(map(str, e))[:600]}" for t, e in bad.items()],
        "checked": checked, "bad": bad, "tests": len(listing["tests"]), **({"waiting": waiting} if waiting else {})})


def show(ws: Workspace, tid: str) -> dict:
    """`tak tests list <unit>`: the draft of its source cases, the tests the runner sees in its files, its map."""
    unit = _unit(ws, tid)
    files = testunits.registered_unit_files(ws, tid)
    out = {"unit": tid, "source_files": unit.get("source_files"), "draft": source_draft(ws, unit),
           "draft_by": sourcelist.draft_by(ws, unit),
           "registered": files, "map": str(map_path(ws, tid)) if map_path(ws, tid).exists() else None}
    if not runner_checked(ws):
        out["runner"] = (f"the {ws.profile.target.lang} recipe lists no tests: each target name of your map must be "
                         "defined in your files")
        return out
    if files:
        lst = listed(ws, files, unit=tid)
        mine = [t for t in lst["tests"] if t["file"] in set(files)]
        out["runner"] = {"ok": lst["ok"], "tests": [{"name": t["name"], "file": t["file"],
                                                     **({"ignored": True} if t["ignored"] else {})} for t in mine],
                         **({"error": lst["error"]} if not lst["ok"] else {}),
                         **({"did_not_load": bad} if (bad := {f: e for f, e in lst["failed_files"].items()
                                                               if f in set(files)}) else {})}
    return out
