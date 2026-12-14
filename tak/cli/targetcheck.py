"""`tak verify target <name>`: the kit's check of a `target.toml`, one set of checks for every target.

A target's `[sample]` holds a small program in its language: files that build, a file with a type error, tests that
pass and fail, a program that reads its case's file, a fake package, a stub marker in code and in a string, the names
the code defines. The recipe this profile drafts carries part of it (tak/run/recipe.py sample_of), and the `recipe`
check runs that draft through the recipe's own check (tak/phases/analyze/recipecheck.py: build, tests, the filter of one
test, the program, the packages). The other checks ask what the recipe's check does not, in a throwaway workspace:
the build's reader blames the file that has the error and not its neighbour, a hanging test fails alone, the filter
joins two tests, the program leaves the target repo as it was, the stub marker is found and builds, the code files,
the parser and the symbols command, the regexes, the bridge example. A new target adds a `[sample]`; no code here
names a language. A run never runs this: the run's recipe is checked on its own machine.

A check whose tool is not on this machine is `skipped` (and says so); it does not fail the target.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

from tak.cli import main
from tak.core import git, logs, util
from tak.core.paths import glob_path
from tak.core.util import TakError, rmtree, rx_error, swapped, write_json
from tak.phases.analyze import examples, recipecheck
from tak.phases.build.verify import file_problems, with_advice
from tak.profiles import folder, pairs
from tak.run import env, recipe, registry
from tak.run import ws as mws
from tak.run.codefiles import production_files
from tak.testing.acceptance import run as arun
from tak.testing.target import symbols, tfiles
from tak.testing.target.targetbuild import build
from tak.testing.translated import testcmd, testmap, tests
from tak.testing.translated.junit import NEST
from tak.testing.translated.testcmd import (
    NO_TEST_CMD,
    filter_arg,
    parse_results,
    test_env,
)


class Skip(Exception):
    """A check that cannot run for this target (it says why); the target is not failed for it."""


# [sample] keys: what the checks read. `files` is the whole good program (code, tests, the program).
KEYS = {"files", "bad", "tests", "stub", "package", "build_dirs", "code", "defs", "example", "program", "hang", "edit"}
OPTIONAL = {"build_dirs", "example", "program", "hang", "edit"}

def _put(ws, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = ws.target / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def _pair_for(target: str, root: Path, prefer: str | None = None) -> tuple[str, str]:
    """(source language, its first extension) to build the check's workspace with: it never reads the source
    side, so any language with a profile will do. `prefer` (the run's own source language) first, then a language with
    a hand-written bridge to this target, then any other language (a pair with no bridge is composed in a run, and
    `tak init` makes its workspace the same way)."""

    def exts_of(lang: str) -> list[str]:
        lf = folder.lang_toml(lang, root)
        return (folder.read_toml(lf).get("source", {}).get("exts") or []) if lf.is_file() else []
    bridged = [b.name[: -len(target) - 1] for b in sorted((root / "bridges").glob(f"*-{target}"))]
    others = sorted(d.name for d in (root / "langs").iterdir() if d.is_dir() and not d.name.startswith("_")
                    and d.name != target) if (root / "langs").is_dir() else []
    for lang in ([prefer] if prefer else []) + bridged + others:
        if exts := exts_of(lang):
            return lang, exts[0]
    raise TakError(f"no source language profile in {root}/langs: the check needs one pair to build a workspace")


@contextmanager
def temporary(tmp: Path):
    """A block that makes workspaces of its own under `tmp` (`_workspace` points TAK_REGISTRY and registry.REGISTRY
    at their registry): after it, the run's registry as it was, and `tmp` removed."""
    saved = (os.environ.get("TAK_REGISTRY"), registry.REGISTRY)
    try:
        yield
    finally:
        if saved[0] is None:
            os.environ.pop("TAK_REGISTRY", None)
        else:
            os.environ["TAK_REGISTRY"] = saved[0]
        registry.REGISTRY = saved[1]
        rmtree(tmp, ignore_errors=True)


def _workspace(target: str, root: Path, tmp: Path, lang: str | None = None, prefer: str | None = None):
    if lang:
        ext = (folder.read_toml(folder.lang_toml(lang, root)).get("source", {}).get("exts") or [".txt"])[0]
    else:
        lang, ext = _pair_for(target, root, prefer)
    src = tmp / "src"
    src.mkdir()
    (src / f"a{ext}").write_text("\n")
    os.environ["TAK_REGISTRY"] = str(tmp / "registry.json")
    registry.REGISTRY = tmp / "registry.json"
    if main(["init", str(src), "--pair", f"{lang}-{target}", "--out", str(tmp / "out")]):
        raise TakError(f"could not make the check's workspace for {lang}-{target}")
    return mws.Workspace(tmp / "out")


def _result(name: str, ok: bool, why: str = "", skipped: bool = False) -> dict:
    return {"name": name, "ok": ok or skipped, "why": why, **({"skipped": True} if skipped else {})}


# ---- checks: each takes (ws, sample) and returns (ok, why) ----------------------------------------------------


def check_example(ws, p) -> tuple[bool, str]:
    """The target's example_* fields build and run a program of the target (bridge examples, tak/phases/analyze/examples.py):
    a program that prints `ok` prints it."""
    t = ws.profile.target
    if not (t.example_run and t.example_file):
        raise Skip("this target declares no example_run")
    ex = p.get("example")
    if not ex:
        raise Skip("this target's [sample] has no `example` program")
    tmp = examples._scratch(ws)
    try:
        out = examples.target_side(ws, {"target": ex}, tmp)
    finally:
        rmtree(tmp, ignore_errors=True)
    if isinstance(out, str):
        raise Skip(out)
    if out["exit"] != 0 or out["stdout"].strip() != "ok":
        return False, (f"example_run on a program that prints ok: exit {out['exit']}, stdout {out['stdout'][-300:]!r}, "
                       f"stderr {out['stderr'][-500:]!r}")
    return True, ""


def check_snippet(ws, p) -> tuple[bool, str]:
    """The target's snippet_run runs the sample program as an acceptance snippet, in the case's folder: the program
    sees the files the case wrote there, writes its own there, and leaves the target repo as it was. A template that
    runs the program in the target (`cd {target} && <program>`) reads and writes the delivered repo instead."""
    if not ws.profile.target.snippet_run:
        raise Skip("this target declares no snippet_run")
    pr = p.get("program") or {}
    if not (isinstance(pr, dict) and pr.get("file") in (p.get("files") or {}) and pr.get("prints")):
        return False, "[sample] program needs `file` (one of `files`: where an acceptance snippet goes) and `prints`"
    _put(ws, p["files"])
    given, writes = pr.get("files") or {}, list(pr.get("writes") or [])
    case = {"id": "sample_cwd", "kind": "snippet", "target_snippet": pr["file"], "files": given,
            "judge": {"expect_files": writes}}
    arun.execute(ws, case, "target", {})          # a first build may write a lock file, as a run's build did before
    for f in (*writes, *given):                   # its round; what a case's program writes is not the build's
        if (ws.target / f).is_file():
            (ws.target / f).unlink()
    tfiles.snapshot(ws, "sample: an acceptance snippet")
    before = tfiles.status(ws)
    out = arun.execute(ws, case, "target", {})
    dirt = git.dirtied(before, tfiles.status(ws))
    git.put_back(ws.target, dirt)
    bad = []
    if out["exit_code"] != 0 or str(out["stdout"]).strip() != str(pr["prints"]).strip():
        bad.append(f"snippet_run on the sample program (it reads {sorted(given)} and prints {pr['prints']!r}): exit "
                   f"{out['exit_code']}, stdout {str(out['stdout'])[-300:]!r}, stderr {str(out['stderr'])[-500:]!r}")
    if miss := [f for f in writes if (out.get("files") or {}).get(f) is None]:
        bad.append(f"the program's {', '.join(miss)} is not in the case's folder: snippet_run must run the program "
                   "there (cwd {tmp}); build in a subshell `( cd {target} && ... )`")
    if dirt:
        bad.append(f"running it changed the target repo ({', '.join(list(dirt)[:8])}): the program ran in the "
                   "target, not in the case's folder")
    return not bad, "; ".join(bad)


def check_regexes(ws, p) -> tuple[bool, str]:
    t = ws.profile.target
    bad = []
    for name in ("diag_regex", *(f"forbidden[{i}]" for i in range(len(t.forbidden)))):
        rx = t.forbidden[int(name[10:-1])] if name.startswith("forbidden[") else getattr(t, name)
        if not rx:
            continue
        if e := rx_error(rx.replace("{name}", "x").replace("{{", "{").replace("}}", "}") if "{name}" in rx else rx):
            bad.append(f"{name} does not compile: {e}")
    return not bad, "; ".join(bad)


def check_diagnostics(ws, p) -> tuple[bool, str]:
    """The check command puts a type error in the file that has it; a clean file next to it is not blamed."""
    _put(ws, p["files"])
    bad = p["bad"]
    good = build(ws)
    if not good["ok"]:
        return False, f"the check command fails on the good program: {good.get('errors_in_scope') or good.get('raw_tail')}"
    with swapped(ws.target / bad["file"], bad["text"]):
        broken = build(ws, files=[bad["file"]])
        if broken["ok"] or broken["scope_ok"] or not broken["errors_in_scope"]:
            return False, (f"a type error in {bad['file']} is not read as an error of that file (ok={broken['ok']}, "
                           f"scope_ok={broken['scope_ok']}, in scope={broken['errors_in_scope'][:2]}, "
                           f"raw={str(broken.get('raw_tail', ''))[:300]!r}): check diagnostics / diag_regex")
        if bad.get("message") and not any(bad["message"] in e for e in broken["errors_in_scope"]):
            return False, f"the errors read do not say {bad['message']!r}: {broken['errors_in_scope'][:3]}"
        other = build(ws, files=[bad["sibling"]])
    if not other["scope_ok"]:
        return False, f"the broken file is blamed on its clean neighbour {bad['sibling']}: {other['errors_in_scope'][:2]}"
    if not build(ws)["ok"]:
        return False, "the check command still fails after the file is put right"
    return True, ""


def _round(ws, n=0):
    """One test round. The runner is not run for a workspace with no translated test, so the sample's test files are
    registered, as a unit's are."""
    reg = ws.tak / "tests" / "registered"
    reg.mkdir(parents=True, exist_ok=True)
    found = sorted(x.relative_to(ws.target).as_posix() for x in ws.target.rglob("*") if x.is_file()
                   and any(glob_path(x.relative_to(ws.target).as_posix(), g) for g in ws.profile.target.test_globs))
    write_json(reg / "sample.json", {"files": found})
    (ws.tak / "tests").mkdir(parents=True, exist_ok=True)
    return tests.run_tests(ws, n)


def check_hang(ws, p) -> tuple[bool, str]:
    """A test that never ends fails alone: the other tests keep the result they had. A test command carries its own
    time limit (20 minutes, 10 minutes), too long to wait for here, so `[sample.hang].timeout` names the text of the
    command or of a file next to target.toml to shorten; it is changed in a private copy of the target's folder."""
    h = p.get("hang")
    if not h:
        raise Skip("this target declares no [sample.hang]")
    t = h["timeout"]
    f = Path(p["_root"]) / "targets" / ws.langs[1] / t.get("file", "target.toml")
    text = f.read_text()
    if t["from"] not in text:
        return False, f"[sample.hang].timeout.from {t['from']!r} is not in {f.name}"
    _put(ws, p["files"])
    _put(ws, h["files"])
    try:
        with swapped(f, text.replace(t["from"], t["to"])):
            d = _round(ws)
    finally:
        for rel in h["files"]:
            (ws.target / rel).unlink(missing_ok=True)
    if d.get("build_error"):
        return False, f"the test round does not run with a hanging test: {str(d['build_error'])[:400]}"
    got = {(x["path"], x["name"]): x["status"] for x in d["tests"]}
    want = {(x["path"], x["name"]): x["status"] for x in p["tests"]}
    want[(h["test"]["path"], h["test"]["name"])] = "fail"
    miss = {k: (v, got.get(k)) for k, v in want.items() if got.get(k) != v}
    if miss:
        return False, (f"with a hanging test the round read {sorted(got.items())[:8]}; expected (status, read) "
                       f"{sorted(miss.items())[:6]}: the hang must fail alone, check the time limit and test_parser")
    return True, ""


PASS, FAIL = "pass", "fail"


def _ok(ok: bool, why: str = "", seen=None) -> dict:
    """`seen`: a failure's whole output, in the shape its round item keeps it."""
    return {"status": PASS if ok else FAIL, "why": why, **({"seen": seen} if seen is not None and not ok else {})}


def _tests(ws, fs: list[dict], d: Path) -> dict:
    """Named tests of the target ({key, path, name} each), run again: the target's `test` command narrowed to them
    by the profile's `test_filter`. Each test gets pass or fail, with why; a test that did not run fails. The whole
    output of what failed goes to .tak/logs/rerun/ (tak/core/logs.py)."""
    prof = ws.profile.target
    if not prof.test.strip():                   # never a pass
        return {f["key"]: _ok(False, NO_TEST_CMD) for f in fs}
    cmd = testcmd.test_command(prof, ws.profile.target_dir, filter_arg(prof, fs))
    with ws.lock("build"):
        r = util.run(cmd, cwd=ws.target, shell=True, env=test_env(prof), timeout=7200)
    (d / "tests.out").write_text(r.stdout[-200000:] + "\n" + r.stderr[-20000:])     # what ran (a test reads it)
    got = {(t["path"], t["name"]): t for t in parse_results(prof, r.stdout, ws.target, r.stderr)["tests"]}
    out = {}
    run_rec = None
    for f in fs:
        t = got.get((f["path"], f["name"]))
        if t is None:
            run_rec = run_rec or logs.save(ws, "rerun", "tests:run", cmd=cmd, exit=r.returncode, stdout=r.stdout,
                                           stderr=r.stderr)
            out[f["key"]] = _ok(False, "the test did not run (it does not build, or the filter did not find it): "
                                       f"{logs.excerpt(r.stderr or r.stdout, 800, run_rec, ws)}")
        else:
            out[f["key"]] = _ok(t["status"] == "pass", "" if t["status"] == "pass" else
                                logs.keep(ws, "rerun", f["key"], str(t.get("stdout", "")), 1200),
                                seen={"detail": t.get("stdout", "")})
    return out


def check_filter_join(ws, p) -> tuple[bool, str]:
    """A fixer's check runs only the tests it names, two at once (the filters joined: the recipe's own check filters
    one test)."""
    if not ws.profile.target.test_filter:
        return True, ""
    _put(ws, p["files"])
    tests = p["tests"]
    one = next((t for t in tests if t["status"] == "pass"), None)
    two = next((t for t in tests if t["status"] == "fail"), None)
    other = [t for t in tests if t is not one and t is not two]
    if not (one and two and other):
        raise TakError("[sample] tests need a passing, a failing and a third test (the one the filter must not run)")
    fs = [{"key": f"test:{t['path']}${t['name']}", "path": t["path"], "name": t["name"]} for t in (one, two)]
    d = Path(tempfile.mkdtemp(dir=ws.root))
    out = _tests(ws, fs, d)
    bad = []
    if out[fs[0]["key"]]["status"] != PASS or out[fs[1]["key"]]["status"] != FAIL:
        bad.append("the fixer's check does not read the pass and the fail it was asked for")
    ran = (d / "tests.out").read_text()
    if any(t["name"].rsplit(NEST, 1)[-1] in ran for t in other):
        bad.append(f"it also ran {[t['name'] for t in other if t['name'].rsplit(NEST, 1)[-1] in ran]}: check test_filter")
    return not bad, "; ".join(bad)


def check_cache(ws, p) -> tuple[bool, str]:
    """A change to the program is seen by the test command a fixer's check runs. A target's test command may keep
    the compiled program between two calls (profiles/targets/java/runner/tak_once.py: each test translator's list
    compiled the whole program again, one at a time behind the build lock); a kept build that missed a change would
    pass a test against the old code. `[sample.edit]` = {file, from, to, test}: a program file whose text `from`
    becomes `to` makes the passing test `test` fail. The test passes, fails once the file is changed, and passes
    again once it is back. A target whose test command keeps no build declares none, and the check is skipped."""
    e = p.get("edit")
    if not e:
        raise Skip("this target declares no [sample.edit] (its test command keeps no build between two calls)")
    one = next((t for t in p["tests"] if t["name"] == e["test"] and t["status"] == "pass"), None)
    if not one:
        return False, f"[sample.edit].test {e['test']!r} is not a passing test of [sample] tests"
    _put(ws, p["files"])
    f = ws.target / e["file"]
    text = f.read_text() if f.is_file() else ""
    if e["from"] not in text:
        return False, f"[sample.edit].from {e['from']!r} is not in {e['file']}"
    fs = [{"key": f"test:{one['path']}${one['name']}", "path": one["path"], "name": one["name"]}]

    def status() -> str:
        return _tests(ws, fs, Path(tempfile.mkdtemp(dir=ws.root)))[fs[0]["key"]]["status"]

    first = status()
    with swapped(f, text.replace(e["from"], e["to"])):
        changed = status()
    back = status()
    if (first, changed, back) == (PASS, FAIL, PASS):
        return True, ""
    return False, (f"{one['name']} read {first}, then {changed} with {e['file']} changed, then {back} with it back: "
                   "the test command must see every change to the program (a build it keeps must be made again)")


def check_beside(ws, p) -> tuple[bool, str]:
    """Lists of the sample's tests asked at once give what a list alone gives. A target whose list command names
    $TAK_SLOT has its lists run side by side in a run, each test translator's beside the others' (tak/testing/
    testmap.py `beside`; the calls ran one at a time behind the build lock before, and the agents waited several
    times what a list takes). Four lists at once, three of them side by side: each the answer of the list alone;
    the same with the sample's build error in the program (a call beside others must not build: tak runs it again
    alone, and the answer is still the one of a list alone); and once the program is right again. What one call
    with a slot may write is measured by the `recipe` check (recipecheck `_list_beside`). A target whose list does
    not name the slot is skipped: its lists run one at a time."""

    tl = ws.profile.target.test_list or {}
    if not testmap.names_slot(tl.get("cmd") or "") or (tl.get("targets") or "").strip():
        raise Skip("this target's list command does not name $TAK_SLOT (its lists run one at a time)")
    _put(ws, p["files"])

    def answer() -> tuple:
        r = testmap.listed(ws, None)
        return (r["ok"], sorted((t["file"], t["name"]) for t in r["tests"]), sorted(r.get("failed_files") or {}))

    def at_once(n: int = 4) -> list[tuple]:
        got, guard = [], threading.Lock()

        def one() -> None:
            try:
                a = answer()
            except Exception as e:  # noqa: BLE001 (a thread's error is the check's answer, not a lost thread)
                a = ("error", str(e))
            with guard:
                got.append(a)

        ts = [threading.Thread(target=one) for _ in range(n)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        return got

    bad = p["bad"]
    f = ws.target / bad["file"]
    text = f.read_text()
    kept = os.environ.get("TAK_LIST_JOBS")
    try:
        os.environ["TAK_LIST_JOBS"] = "1"
        alone = answer()
        if not alone[0] or not alone[1]:
            return False, f"the list of the sample alone gives no test: {alone}"
        os.environ["TAK_LIST_JOBS"] = "3"
        if odd := [g for g in at_once() if g != alone]:
            return False, f"lists at once give {odd[0]}, a list alone {alone}: a call must write only under its slot"
        f.write_text(bad["text"])
        os.environ["TAK_LIST_JOBS"] = "1"
        broken = answer()
        os.environ["TAK_LIST_JOBS"] = "3"
        odd = [g for g in at_once() if g != broken]
        f.write_text(text)
        if odd:
            return False, (f"with the build error of [sample] bad in {bad['file']}, lists at once give {odd[0]}, a "
                           f"list alone {broken}: a call beside others must not build what the others read")
        if odd := [g for g in at_once() if g != alone]:
            return False, f"with the program right again, lists at once give {odd[0]}, a list alone gave {alone}"
    finally:
        f.write_text(text)
        if kept is None:
            os.environ.pop("TAK_LIST_JOBS", None)
        else:
            os.environ["TAK_LIST_JOBS"] = kept
    return True, ""


def check_stub(ws, p) -> tuple[bool, str]:
    """A stub marker in code is found; the same text in a string or a comment is not; the code builds."""
    t = ws.profile.target
    if not t.stub_markers:
        return False, "the target has no stub_markers"
    s = p["stub"]
    bad = []
    for m in t.stub_markers:
        fn, st = s["fn"].replace("{marker}", m), s["string"].replace("{marker}", m)
        _put(ws, {s["fn_file"]: fn, s["string_file"]: st})
        probs = with_advice(file_problems, ws, [s["fn_file"], s["string_file"]], allow_stubs=False)
        if not any(s["fn_file"] in x and "stub marker" in x for x in probs):
            bad.append(f"the marker {m!r} is not found in {s['fn_file']} (a function body)")
        if any(s["string_file"] in x for x in probs):
            bad.append(f"the marker {m!r} is found in a string of {s['string_file']}")
    for f in (s["fn_file"], s["string_file"]):
        (ws.target / f).unlink(missing_ok=True)
    return not bad, "; ".join(bad)


def check_stub_builds(ws, p) -> tuple[bool, str]:
    """The scaffold's stub body compiles where a function body goes (a marker the compiler refuses cannot be written)."""
    t = ws.profile.target
    s = p["stub"]
    _put(ws, p["files"])
    for m in t.stub_markers:
        _put(ws, {s["fn_file"]: s["fn"].replace("{marker}", m)})
        r = build(ws)
        if not r["ok"]:
            return False, f"the stub marker {m!r} does not build in a function body: {(r.get('errors_in_scope') or [r.get('raw_tail')])[:2]}"
    (ws.target / s["fn_file"]).unlink(missing_ok=True)
    return True, ""


def check_code(ws, p) -> tuple[bool, str]:
    """The files read as the target's code are the sample's code: not its tests, not the build output's folders."""
    _put(ws, p["files"])
    _put(ws, {f: "x\n" for f in p.get("build_dirs", [])})
    code = sorted(x.relative_to(ws.target).as_posix() for x in production_files(ws))
    if code != sorted(p["code"]):
        return False, f"the files read as the target's code are {code}, the sample expects {sorted(p['code'])}"
    return True, ""


def check_items(ws, p) -> tuple[bool, str]:
    """The items the code defines: by the parser (the target language's syntax.scm), and by the symbols command
    when the target has one."""
    t = ws.profile.target
    _put(ws, p["files"])
    bad = []
    defs = symbols.Defs(ws)
    for f, names in p["defs"].items():
        rows = defs._syntax(f)
        if rows is None:
            continue                            # no parser here: the symbols command below, if any
        have = {it["name"] for it in rows}
        bad += [f"the parser does not find {n} in {f}" for n in names if n not in have]
    if (t.symbols or {}).get("cmd"):
        tab, why = symbols.table(ws)
        if tab is None:
            bad.append(f"the symbols command does not run: {why}")
        else:
            have = {(i["file"], i["name"]) for i in tab["items"]}
            for f, names in p["defs"].items():
                bad += [f"the symbols command does not list {n} of {f}" for n in names if (f, n) not in have]
    return not bad, "; ".join(bad)


def check_recipe(ws, p) -> tuple[bool, str]:
    """The recipe this profile drafts (its command fields and its [sample]) passes the recipe's own check
    (tak/phases/analyze/recipecheck.py) on the sample: the build, the tests and their reader, the filter of one test, the
    program, the packages. Last of the checks: a recipe that passes is frozen in the workspace, and every command
    after it would be the recipe's."""
    rec = recipe.draft_of("target", ws.profile_hints.target)
    files = (rec.get("sample") or {}).pop("files", None) or {}
    sample = recipe.files_dir(ws, "target", draft=True) / recipecheck.SAMPLE
    for rel, text in files.items():
        (sample / rel).parent.mkdir(parents=True, exist_ok=True)
        (sample / rel).write_text(text)
    write_json(recipe.draft_path(ws, "target"), rec)
    r = recipecheck.verify(ws, "target")
    errs = [e if isinstance(e, str) else e.get("text", str(e)) for e in r.get("errors") or []]
    return bool(r.get("ok")), "; ".join(errs)[:2000]


CHECKS = [("regexes", check_regexes, False), ("diagnostics", check_diagnostics, True), ("hang", check_hang, True),
          ("filter_join", check_filter_join, True), ("cache", check_cache, True), ("beside", check_beside, True),
          ("stub_markers", check_stub, False), ("stub_builds", check_stub_builds, True), ("code", check_code, False),
          ("items", check_items, True), ("example", check_example, True), ("snippet", check_snippet, True),
          ("recipe", check_recipe, True)]


def load_sample(target: str, root: Path) -> tuple[dict, dict]:
    tf = folder.target_toml(target, root)
    if not tf.is_file():
        raise TakError(f"no target '{target}' (looked for {tf})")
    raw = folder.read_toml(tf)
    pairs.target_of(raw, tf)
    sample = raw.get("sample")
    if not sample:
        raise TakError(f"{tf} has no [sample]: a target needs a small program for `tak verify target` and the recipe "
                       "it drafts (see profiles/targets/go/target.toml)")
    if miss := sorted(KEYS - OPTIONAL - set(sample)):
        raise TakError(f"[sample] of {target} lacks: {', '.join(miss)}")
    if raw["target"].get("snippet_run") and not sample.get("program"):
        raise TakError(f"[sample] of {target} lacks: program (a target with snippet_run needs `program` = {{file: one "
                       "of `files`, where an acceptance snippet goes, a program that reads its case's files from its "
                       "current folder, writes `writes` there and prints `prints`}: tak verify target runs it the way "
                       "acceptance does, see profiles/targets/go/target.toml)")
    return raw, sample


def verify_target(target: str, root: Path | None = None, only: list[str] | None = None, ws=None) -> dict:
    """Every check of the target's [sample]. `root`: the folder that holds targets/<name>/ (the run's copy of the
    profiles, or the kit's). `only`: check names to run. `ws`: the run, whose env.work_dir holds the throwaway
    workspace."""
    root = Path(root) if root else folder.profiles_dir()
    run_lang = ws.profile.source.lang if ws is not None else None        # the run's own language builds the sample
    raw, sample = load_sample(target, root)
    tools = raw["target"].get("tools", [])
    missing = env.absent(ws, tools)
    tmp = Path(tempfile.mkdtemp(prefix=f"verify-target-{target}-", dir=examples.scratch(ws)))
    out = []
    with temporary(tmp):
        own = tmp / "profiles"                       # a private copy of this target's folder: a check may edit it
        own.mkdir()
        for d in root.iterdir():
            if d.name != "targets":
                (own / d.name).symlink_to(d.resolve())
        (own / "targets").mkdir()
        for d in (root / "targets").iterdir():
            if d.name == target:
                shutil.copytree(d, own / "targets" / d.name)
            else:
                (own / "targets" / d.name).symlink_to(d.resolve())
        sample = {**sample, "_root": str(own)}      # a copy: the loader's cache keeps the file's own dict
        with folder.use(own):
            ws = _workspace(target, own, tmp, prefer=run_lang)
            for name, fn, needs_tools in CHECKS:
                if only and name not in only:
                    continue
                if needs_tools and missing:
                    out.append(_result(name, True, f"skipped: {', '.join(missing)} not on this machine", skipped=True))
                    continue
                try:
                    ok, why = fn(ws, sample)
                except Skip as e:
                    out.append(_result(name, True, f"skipped: {e}", skipped=True))
                    continue
                except TakError as e:
                    ok, why = False, str(e)
                out.append(_result(name, ok, why))
    return {"ok": all(c["ok"] for c in out), "target": target, "checks": out,
            "errors": [f"{c['name']}: {c['why']}" for c in out if not c["ok"]]}


def verify_pair(pair: str, root: Path | None = None, ws=None) -> dict:
    """`tak verify bridge-examples <pair>`: the examples of one bridge of the kit (or of `root`'s profiles). With no run
    (`ws`), a throwaway workspace of the pair is made; a source that needs its env (`{env}` in probe_run) is then
    skipped, so give `--ws <run>` to use the run's."""
    root = Path(root) if root else folder.profiles_dir()
    lang, _, target = pair.partition("-")
    bridge = root / "bridges" / pair
    if not target or not bridge.is_dir():
        raise TakError(f"no bridge '{pair}' under {root}/bridges")
    if ws is not None:
        return examples.run_bridge(ws, bridge)
    tmp = Path(tempfile.mkdtemp(prefix=f"verify-bridge-{pair}-", dir=examples.scratch()))
    with temporary(tmp), folder.use(root):
        w = _workspace(target, root, tmp, lang)
        return examples.run_bridge(w, bridge)
