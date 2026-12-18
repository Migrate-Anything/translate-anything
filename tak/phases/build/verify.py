"""Mechanical receipts. A unit is done only when `tak verify` says so."""

from __future__ import annotations

import os
import re
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath

from tak.boundary import design, layout, native
from tak.core import checks, lexical, logs, util
from tak.core.util import TakError, read_json, slug
from tak.phases.build.plancheck import (
    _tests_shape,
    crate_name_problems,
    validate_node_plan,
)
from tak.profiles import cards
from tak.run import targetpkgs, trust
from tak.run.build import canon, problem_text, scope_view
from tak.run.ws import Workspace
from tak.source import deps, moduletree
from tak.source.tree import ROOT, ModuleTree
from tak.testing.target import buildplace, buildwait
from tak.testing.target.targetbuild import build
from tak.testing.translated import testcmd, testmap
from tak.testing.translated.testcmd import (
    NO_TEST_CMD,
    filter_arg,
    parse_results,
    test_env,
)
from tak.units import gen
from tak.units import plan as uplan
from tak.units.plan import Unit, _tests_of, build_units, find_unit
from tak.units.plannames import int_id


def _unit(ws: Workspace, tree: ModuleTree, uid: str) -> Unit:
    if (u := find_unit(ws, tree, uid)) is None:
        raise TakError(f"unknown unit '{uid}'")
    return u


def file_problems(ws: Workspace, files: list[str], allow_stubs: bool) -> list[str]:
    prof = ws.profile.target
    probs = []
    for f in files:
        p = ws.target / f
        if not p.exists():
            probs.append(checks.fail(ws, "files", f, f"missing file {f}"))
            continue
        if p.is_dir():                  # an owned data folder (e.g. fuzz seeds): it must hold something
            if not any(x.is_file() for x in p.rglob("*")):
                probs.append(checks.fail(ws, "files", f, f"empty directory {f}"))
            continue
        text = p.read_text(errors="replace")
        if not text.strip():
            probs.append(checks.fail(ws, "files", f, f"empty file {f}"))
            continue
        if not any(f.endswith(e) for e in prof.exts):
            continue
        code = lexical.strip(text, prof)
        if not allow_stubs:
            for m in prof.stub_markers:
                if m in code:
                    checks.fail(ws, "stub", f, f"{f} still contains stub marker '{m}' ({code.count(m)}x)")
        for rx in [] if design.forbidden_ok(ws, f) else prof.forbidden:
            n = len(re.findall(rx, code))
            if n:
                checks.fail(ws, "forbidden", f, f"{f} contains forbidden pattern {rx!r} ({n}x)")
        for rx in [] if design.forbidden_ok(ws, f) else prof.forbidden_raw:
            n = len(re.findall(rx, text))
            if n:
                checks.fail(ws, "forbidden", f, f"{f} contains forbidden pattern {rx!r} ({n}x, comments included)")
    return probs


def with_advice(find, *args, **kw) -> list:
    """What a check function finds, its lint advice too (as named errors): for a reader of what is left to do
    (`unfinished`, the kit's check of a target profile), never for a receipt's errors."""
    with checks.capture() as got:
        probs = find(*args, **kw)
    return [*probs, *(checks.advice(x["check"], x["case"], x["text"].split("] ", 1)[-1]) for x in got)]


def code_advice(ws: Workspace, only: set[str] | None = None) -> dict[str, list[str]]:
    """What tak's rules see in each unit's code right now (a fresh scan, no build: receipts can be stale): stub
    markers, forbidden patterns, a broken std_only, and the protocol problems of its files. Advice for the code-reviewer and REPORT.md; it decides nothing (a unit is done
    when its files build and its declared tests pass)."""
    out = {}
    for u in build_units(ws, moduletree.tree(ws)):
        if only is not None and u.id not in only:
            continue
        probs = with_advice(lambda u=u: file_problems(ws, u.owned_files, allow_stubs=False) + dep_problems(ws, u))
        if probs:
            out[u.id] = probs
    return out


def tests_path(ws: Workspace, uid: str) -> Path:
    """The tests an implementer declares for its unit: [{"path", "name"}] (a target test file and a test name as
    the recipe's test reader gives it)."""
    return ws.tak / "implement" / "tests" / f"{slug(uid)}.json"


def declared_tests(ws: Workspace, u: Unit) -> tuple[list[dict], list[str]]:
    """The unit's declared tests (its plan's `tests` and the implementer's file), and the protocol problems of that
    file."""
    p = tests_path(ws, u.id)
    got, probs = [], []
    if p.exists():
        try:
            d = read_json(p)
        except Exception as e:  # noqa: BLE001
            return list(u.tests), [f"{p} does not parse: {e}"]
        probs = _tests_shape({"tests": d}, str(p))
        got = _tests_of({"tests": d})
    seen, out = set(), []
    for t in [*u.tests, *got]:
        if (k := (t["path"], t["name"])) not in seen:
            seen.add(k)
            out.append(t)
    return out, probs


def unit_test_problems(ws: Workspace, u: Unit, outside: dict[str, list[str]] | None = None,
                       found: dict | None = None) -> list[str]:
    """`implement.tests` (outcome): the tests the unit declares run with the recipe's test command (run_one when it
    has one) and pass. A declared test that does not run is no pass. One the results do not hold under its (path,
    name) is looked up by its file in the runner's list (testmap.run_keys) and judged as the runner names it. No test
    command: not run, never a pass, and the warnings book says so (the unit is then done when it builds).
    `outside`: the whole build failed and none of its errors is in the unit's files (unit -> its files that hold
    them; {} when no unit's file is named). A declared test that does not run then is `build.elsewhere`: not judged,
    the unit waits (tak/testing/target/buildwait.py). One that ran is judged as ever.
    `found` (given when the build passed): a declared test that does not run then is `build.elsewhere` too when the
    test command's output, read as the build's is, has errors in other units' files and none in the unit's own or
    its tests'; `found` then holds them (`outside`: unit -> files, `errors`: file -> its first error)."""
    tests, probs = declared_tests(ws, u)
    if probs or not tests:
        return probs
    prof = ws.profile.target
    if not prof.test.strip():
        trust.record(ws, "implement", u.id, [f"{len(tests)} declared tests: {NO_TEST_CMD}"],
                     next="the unit is done when its files build", not_run=True, kind="implement.unit_tests_not_run")
        return []

    def go(fs: list[dict]) -> tuple[str, object, dict]:
        cmd = testcmd.test_command(prof, ws.profile.target_dir, filter_arg(prof, fs))
        with ws.lock("build"):
            r = util.run(cmd, cwd=ws.target, shell=True, env=test_env(prof), timeout=3600)
        return cmd, r, {(t["path"], t["name"]): t for t in parse_results(prof, r.stdout, ws.target, r.stderr)["tests"]}

    cmd, r, got = go([{"path": t["path"], "name": t["name"]} for t in tests])
    # The brief asks for a test's file, but a test reader may name it by its test binary or package, and by its
    # module path: in Rust runs every test an implementer declared by its file ran and passed yet read "did not
    # run", and the implementers blamed the recipe. A test missed that way is looked up in the
    # runner's list of that file (outside the build lock: listed takes it), and run again when the first run's
    # filter could not have caught it.
    keys = testmap.run_keys(ws, [t for t in tests if (t["path"], t["name"]) not in got], unit=u.id)
    again = [k for v in keys.values() if not v["ignored"] for k in v["keys"] if k not in got]
    cmd2, r2, got2 = go([{"path": p, "name": n} for p, n in dict.fromkeys(again)]) if again else (cmd, r, {})
    for t in tests:
        k, case = (t["path"], t["name"]), f"{t['path']}::{t['name']}"
        rk = keys.get(k) or {}
        named = rk.get("keys") or [k]
        res = [got.get(x) or got2.get(x) for x in named]
        said = f" (the runner names it {', '.join(f'`{p}${n}`' for p, n in named)})" if named != [k] else ""
        if None in res:
            c, o = (cmd2, r2) if any(x in again for x in named) else (cmd, r)
            why = ("the runner lists it as ignored" if rk.get("ignored")
                   else f"the runner lists no one test named `{t['name']}` in {t['path']}; it sees "
                        f"{rk['seen'][:20]}" if rk.get("seen") and not rk.get("keys")
                   else f"listing the tests of {t['path']} failed: {logs.excerpt(rk['error'], 800)}"
                   if rk.get("error") else "")
            where = outside
            if where is None and found is not None:
                mine, others, texts = buildwait.load_errors(ws, o.stdout, o.stderr,
                                                            [*u.owned_files, *(x["path"] for x in tests)])
                others.pop(u.id, None)
                if others and not mine:
                    where = others
                    found.setdefault("outside", {}).update(others)
                    found.setdefault("errors", {}).update(texts)
            if where is not None:
                probs.append(checks.fail(ws, "build.elsewhere", case, _elsewhere_words(t, said, where)
                                         + logs.excerpt(o.stderr or o.stdout, 300)))
                continue
            probs.append(checks.fail(ws, "implement.tests", case,
                                     f"declared test `{t['name']}` ({t['path']}){said} did not run (it does not "
                                     f"build, or `{c}` did not find it): "
                                     + (f"{why}. " if why else "") + logs.excerpt(o.stderr or o.stdout, 800)))
        elif bad := [x for x in res if x["status"] != "pass"]:
            x = bad[0]
            probs.append(checks.fail(ws, "implement.tests", case,
                                     f"declared test `{t['name']}` ({t['path']}){said} {x['status']}: "
                                     f"{logs.excerpt(str(x.get('output') or x.get('stdout') or ''), 1200)}"))
    return probs


def _elsewhere_words(t: dict, said: str, outside: dict[str, list[str]]) -> str:
    """What a unit's agent reads when a test it declares could not be built for errors outside its files."""
    where = "; ".join(f"{', '.join(fs)} (unit {uid})" for uid, fs in sorted(outside.items())[:buildwait.FILES_MAX])
    # The words of the check `build.elsewhere`. Without them an agent whose files built clean read "declared test
    # did not run (it does not build ...)" for every test it declared, was failed, and handed in a blocker that
    # said other units did not compile: the check had no way to say so itself. Not measured on agents: the rule
    # changed (the unit waits, no try is counted), and these words say the rule, as the words of `build.unplaced` do.
    return (f"declared test `{t['name']}` ({t['path']}){said} did not run: the build fails in files that are not "
            f"this unit's" + (f": {where}" if where else " (see the build's errors)") + ". Your files build clean, "
            "so this is not judged and your try is not counted: tak checks the unit again, with no agent, once the "
            "build passes. Do not change those files and do not wait for them: hand in. ")


LOAD_TESTS = 5          # tests of other units a unit's check runs to see that they can be built again


def test_load_problems(ws: Workspace, u: Unit, tests: list[dict], units: list[str]) -> list:
    """`build.test_load`: the tests `tests` (other units') are run by the test command, and none of the errors it
    reads, as the build's are read, is in a file of this unit. A test that runs, fails, or does not run for another
    file is nothing here."""
    prof = ws.profile.target
    if not prof.test.strip() or not tests:
        return []
    cmd = testcmd.test_command(prof, ws.profile.target_dir,
                               filter_arg(prof, [{"path": t["path"], "name": t["name"]} for t in tests]))
    with ws.lock("build"):
        r = util.run(cmd, cwd=ws.target, shell=True, env=test_env(prof), timeout=3600)
    mine, _, _ = buildwait.load_errors(ws, r.stdout, r.stderr, u.owned_files)
    who = f" (units {', '.join(units[:buildwait.FILES_MAX])})" if units else ""
    # The words of the check `build.test_load`. Without them the unit that owned such a file was done (its files
    # build, it declares no test that would be linked), the units that waited for it had nobody to wait for, and
    # their tests never ran in this phase. Not measured on agents: the words say a rule that is new (a unit
    # answers for what the test command finds in its files), as the words of `build.elsewhere` do.
    return [checks.fail(ws, "build.test_load", f,
                        f"{f} is this unit's, and the tests of other units{who} cannot be built with it: the "
                        f"build check passes, the test command (`{cmd}`) does not. Its error in your file: "
                        f"{logs.excerpt(text, buildwait.TEXT_MAX)} Fix it in your files (define what is missing "
                        "here, or do not use it): this check runs those tests again.")
            for f, text in sorted(mine.items())]


def done_on_its_files(ws: Workspace, uid: str, why: str) -> dict:
    """A unit that waited for the build to pass in other units' files (its receipt: `build.elsewhere`) and whose
    wait nobody can end any more: it is done as a unit with no test command is, when its files build, and the
    warnings book says its declared tests did not run and `why`."""
    rc = ws.receipt("implement", uid) or {}
    trust.record(ws, "implement", uid,
                 [(f"its declared tests could not be built: the build fails in files that are not this unit's "
                   f"({', '.join(rc.get('waits_files') or []) or 'no file of a unit is named'}), and {why}")],
                 next="the unit is done when its files build", not_run=True, kind="implement.unit_tests_not_run")
    return ws.write_receipt("implement", uid, True, {"errors": [], "build": rc.get("build"),
                                                     "tests_not_run": {"why": why, "waited_for": rc.get("waits_for")}})


def dep_problems(ws: Workspace, u: Unit) -> list[str]:
    """Dependency rules from the frozen lock (off when there is no lock and the run is not std_only): the packages the
    recipe's `packages` command lists (tak/run/targetpkgs.py list_packages) are allowed ones; facade-only packages are
    used only inside their facade. A unit is checked when it owns a file that names packages (`packages.files`):
    the packages named in its files. ROOT's integration unit also has the ones listed with no file, and, in a std_only
    run (no package from outside the workspace at all), the ones in a file no unit holds; a generator's or native
    group's crate is its own unit's (tak/units/gen.py, tak/boundary/native.py). Each unit answers only for what it can
    change, so a breach fails one unit, not every unit after it. std_only is the user's word: it fails the unit like
    deps.lock does in a run that allows packages. No `packages` command: these are not measured (a `not_measured`
    line, tak/testing/unmeasured.py)."""

    lock = deps.load_lock(ws)
    std_only = deps.std_only(ws)
    if not lock and not std_only:
        return []
    prof = ws.profile.target
    if std_only:
        allowed: set[str] = set()
        banned = sorted({c for k in cards.boundary_kinds() for c in cards.load_boundary(k, ws.langs[1]).crates})   # libc: core::ffi does it
    else:
        # the packages the layer needs: the boundary-designer's, and the packages of the way's card (cxx)
        layer = [*design.needs(ws), *(c for b in design.cards(ws) for c in b.crates)]
        allowed = {targetpkgs.norm_name(c) for c in [*lock["target_packages"], *uplan.extra_packages(ws), *layer]}
        banned = []
    is_root = u.id == int_id(ROOT)
    cmd = targetpkgs.package_cmd(ws)
    globs = [g for g in cmd.get("files") or [] if isinstance(g, str) and g]
    mine = {f for f in u.owned_files if (ws.target / f).is_file()
            and any(fnmatch(PurePosixPath(f).name, g) or fnmatch(f, g) for g in globs)}
    probs = []
    if cmd and (mine or is_root):
        listed, _ = targetpkgs.list_packages(ws, ws.target, cmd)
        nobody = _held_by_nobody(ws, [e.get("file") or "" for e in listed or []]) if std_only and is_root else set()
        for e in listed or []:
            f = e.get("file") or ""
            if not e.get("direct", True) or not (f in mine or (is_root and (not f or f in nobody))):
                continue
            if targetpkgs.norm_name(e["name"]) in allowed:
                continue
            where = f or "the target"
            if std_only:            # the user's word (tak init --set std_only=true)
                probs.append(checks.fail(ws, "std_only", where,
                                         f"{where} depends on `{e['name']}`, a package from outside the workspace; "
                                         "this run allows none (std_only): use the standard library, or write the "
                                         "code in the workspace"))
            else:
                probs.append(checks.fail(ws, "deps.lock", where,
                                         f"{where} depends on `{e['name']}`, a package outside deps.lock.json / ROOT "
                                         "extra_packages / the export layer's kind (see .tak/deps/DEPS.md; add "
                                         "helpers to ROOT extra_packages)"))
    if prof.crate_use_regex:
        for f in u.owned_files:
            p = ws.target / f
            if f in mine or not p.is_file() or not any(f.endswith(e) for e in prof.exts):
                continue
            code = lexical.strip(p.read_text(errors="replace"), prof)
            for crate in banned:
                if re.search(prof.crate_use_regex.format(crate=re.escape(prof.fold(crate))), code):
                    probs.append(checks.fail(ws, "std_only", f,
                                             f"{f} uses {prof.pkg_word} '{crate}'; this run allows none (std_only): "
                                             "see the brief for what the export layer uses instead"))
            for crate, nodes in (lock or {}).get("facade_packages", {}).items():
                if u.node in nodes:
                    continue
                lib = lock["target_packages"][crate].get("lib") or prof.fold(crate)
                if re.search(prof.crate_use_regex.format(crate=re.escape(lib)), code):
                    probs.append(checks.fail(ws, "deps.lock", f, f"{f} uses {prof.pkg_word} '{crate}' directly; it "
                                             f"is facade-only: call {', '.join(nodes)} instead"))
    return probs


def _held_by_nobody(ws: Workspace, files: list[str]) -> set[str]:
    """The files of `files` no unit owns and no generator's or native group's crate holds: ROOT answers for them."""
    held = {f for u in build_units(ws, moduletree.tree(ws)) for f in u.owned_files}
    crates = [os.path.relpath(m.crate_dir(ws, uid), ws.target) + "/" for m in (gen, native) for uid in m.units(ws)]
    return {f for f in files if f and f not in held and not any(f.startswith(c) for c in crates)}


def verify_plan(ws: Workspace, node: str) -> dict:
    tree = moduletree.tree(ws)
    tree.get(node)
    errs = validate_node_plan(ws, tree, node)
    return ws.write_receipt("plan", node, not errs, {"errors": errs})

GATE = "gate"           # the unit of the scaffold phase that builds the whole skeleton (an integrator)


def verify_scaffold(ws: Workspace, uid: str) -> dict:
    tree = moduletree.tree(ws)
    if uid == GATE:                 # the skeleton builds; tak writes nothing in the target
        res = build(ws)
        res.pop("error_index", None)
        for p in crate_name_problems(ws):
            checks.fail(ws, "scaffold.package_name", GATE, p)
        for p in layout.rs_problems(ws):
            checks.fail(ws, "layout.draft", GATE, p)
        return ws.write_receipt("scaffold", GATE, res["ok"], {"build": res, "errors": []})
    u = _unit(ws, tree, uid)
    probs = file_problems(ws, u.owned_files, allow_stubs=True)
    return ws.write_receipt("scaffold", uid, not probs, {"errors": probs})


def verify_implement(ws: Workspace, uid: str) -> dict:
    tree = moduletree.tree(ws)
    u = _unit(ws, tree, uid)
    probs = file_problems(ws, u.owned_files, allow_stubs=False) + dep_problems(ws, u)
    res = build(ws) if uid == int_id(ROOT) else build(ws, files=[canon(f) for f in u.owned_files])
    outside = buildwait.elsewhere(ws, res, u.owned_files)
    res.pop("error_index", None)
    what = "build errors" + (" in owned files" if uid != int_id(ROOT) else "")
    return _implement_receipt(ws, u, uid, "implement", probs, res, res, what, outside)


def _implement_receipt(ws: Workspace, u, uid: str, phase: str, probs: list, res: dict, view: dict,
                       what: str = "build errors", outside: dict[str, list[str]] | None = None,
                       load: dict | None = None) -> dict:
    """A unit's implement receipt, after its build: `res` the build, `view` what the receipt keeps of it (the whole
    build, or the slice of the unit's files); `what` the words of a failed build. ROOT is held to the whole build
    (a failure none of whose errors is a unit's waits for the agent that owns the whole build); a unit to its files.
    `outside`: the units whose files hold the build's errors outside this unit's (buildwait.elsewhere). A unit whose
    files are clean in a build that fails is judged on the tests that ran; the ones that could not be built wait
    (`waits_for` in its receipt: the units named, none when the errors are in no unit's file).
    `load`: other units' tests the test command could not build for errors in this unit's files (`tests`, and the
    `units` that wait); they are booked (buildwait.load_held), and each later check of the unit runs them
    until none of the test command's errors is in its files."""
    root = uid == int_id(ROOT)
    extra = {}
    if not (res["ok"] if root else view["scope_ok"]):
        held, extra = _held(ws, res, phase, uid) if root else ([], {})
        probs += held or [checks.fail(ws, "build", uid, problem_text(res, what))]
    else:
        if root:
            _held(ws, res, phase, uid)          # the whole build passes: what was placed is fixed
        failed_outside = None if root or res["ok"] else {k: v for k, v in (outside or {}).items() if k != uid}
        found = {} if res["ok"] and not root else None      # the build passes: the test command's own errors
        tests = unit_test_problems(ws, u, failed_outside, found)      # once it builds: the tests it declares
        if any(getattr(p, "check", "") == buildwait.CHECK for p in tests):
            named = failed_outside or (found or {}).get("outside") or {}
            extra = {**extra, "waits_for": sorted(named),
                     "waits_files": sorted({f for fs in named.values() for f in fs})[:20]}
            if (found or {}).get("outside"):
                extra = {**extra, "waits_on": "tests", "waits_errors": found["errors"]}
        probs += tests
        if not root and res["ok"]:
            # a unit whose file stopped other units' tests from being built answers for it at its own check
            asked = load or buildwait.load_held(ws, phase, uid)
            if asked:
                held = test_load_problems(ws, u, asked["tests"], asked["units"])
                buildwait.set_load_held(ws, phase, uid, asked if held else None)
                if held:
                    extra = {**extra, "load_tests": asked["tests"]}
                probs += held
    return ws.write_receipt(phase, uid, not probs, {"errors": probs, "build": view, **extra})


def _held(ws: Workspace, res: dict, phase: str, holder: str) -> tuple[list, dict]:
    """A whole-build check on a failed build none of whose errors is in a unit's file: it waits for the agent that
    owns the whole build, or fails with the failure left to it (tak/testing/target/buildplace.py)."""
    if res.get("fatal"):
        return [], {}
    return buildplace.holder_problems(ws, res, phase, holder)


def verify_implement_batch(ws: Workspace, uids: list[str], phase: str = "implement") -> dict[str, dict]:
    """One workspace build, sliced per unit — used by the driver after a workflow."""
    tree = moduletree.tree(ws)
    units = {u.id: u for u in build_units(ws, tree)}
    res = build(ws)
    out = {}
    for uid in uids:
        u = units.get(uid)
        if not u:
            continue
        probs = file_problems(ws, u.owned_files, allow_stubs=False)
        probs += dep_problems(ws, u)
        out[uid] = _implement_receipt(ws, u, uid, phase, probs, res, scope_view(res, u.owned_files),
                                      outside=buildwait.elsewhere(ws, res, u.owned_files))
    # A unit whose file stops the tests of the units that wait from being built, and whose own check passed (it
    # declares no test of its own that the test command would build): it is checked on their tests.
    load: dict[str, dict] = {}
    for uid, rc in out.items():
        if rc.get("waits_on") == "tests" and buildwait.waits(rc):
            for b in rc.get("waits_for") or []:
                if b in out and out[b].get("ok") and b in units:
                    d = load.setdefault(b, {"tests": [], "units": []})
                    d["units"].append(uid)
                    d["tests"] += [t for t in declared_tests(ws, units[uid])[0] if t not in d["tests"]]
    for b, d in load.items():
        d["tests"] = d["tests"][:LOAD_TESTS]
        u = units[b]
        probs = file_problems(ws, u.owned_files, allow_stubs=False) + dep_problems(ws, u)
        out[b] = _implement_receipt(ws, u, b, phase, probs, res, scope_view(res, u.owned_files),
                                    outside=buildwait.elsewhere(ws, res, u.owned_files), load=d)
    return out
