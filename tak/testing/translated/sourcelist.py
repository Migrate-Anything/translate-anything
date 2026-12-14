"""The draft of a source test file's cases, which the test translator's map answers case by case
(tak/testing/translated/testmap.py), and the list of the source test files the test units follow.

The draft has two sources, chosen per file (`by`):
- `runner`: the source profile's (or the source recipe's) `test_list` lists the tests its runner sees, without running
  them (pytest's collection through the kit's plugin, `go test -list`, node:test through the kit's lister), in the
  copy of the source with its packages (.tak/deps/source_env). The names and lines are the tool's: a count of the old
  code's own tests, so a case it lists and the map leaves out is an error (tests.map_runner), with hints off too. One
  listing for every test file of the translation units, kept in .tak/tests/source_list.json by the hash of the
  commands and of each file; a file the runner did not load (a package its tests need, a compile error), skipped as a
  whole, or in which it lists no case (rich's tests/test_win32_console.py defines its 27 tests only on Windows) falls
  to the parser, with the reason.
- `syntax`: the test cases the source language's parser finds (its syntax.scm's @test.name), a hint (tak/run/hints.py):
  the translator maps the file's cases, the parser's or ones it missed; a case it leaves out is advice
  (tests.map_draft). A test-judge reads a sample of the maps
  of these files (testmap.sample_units).

The lister only says what each source test file is (`files`: tests, support, skip).
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
from pathlib import Path

from tak.core import checks, logs, syntax
from tak.core.util import (
    PLUGIN_ROOT,
    TakError,
    json_file,
    now,
    read_json,
    run_timed,
    write_json,
)
from tak.run import hints, recipe, sandbox
from tak.run.ws import Workspace
from tak.source import analyze, deps
from tak.testing.translated import junit, runnerlist, testunits

LIST = "source_list"            # the job's receipt (tests phase): the runner's listing of the source tests
RULE = "source_rule"            # the part of the measure that says what each source test file is (tak/phases/measure/measure.py)
FILE_KINDS = ("tests", "support", "skip")
LIST_TIMEOUT = runnerlist.LIST_TIMEOUT


def list_path(ws: Workspace) -> Path:
    return ws.tak / "tests" / "source_list.json"


def rule_path(ws: Workspace) -> Path:
    return ws.tak / "tests" / "source_rule.json"


def has_runner(ws: Workspace) -> bool:
    return runnerlist.lists(ws.profile.source.test_list, PARSERS)


def _units(ws: Workspace) -> list[dict]:
    """The translation units with test cases (not support files, not probes)."""
    return [u for u in testunits.inventory(ws)["units"] if "support" not in u and not u.get("package")]


def test_files(ws: Workspace) -> list[str]:
    """The source files of the translation units that hold test cases (not the helpers a unit translates too)."""
    return sorted({f for u in _units(ws) for f in testunits.unit_test_files(u)})


def runner_files(ws: Workspace) -> list[str]:
    """The files the source's runner lists before the list of the test files is written (its count is that list's draft
    and the measure of its list): every test file to translate but the analysis's support files."""
    if testunits.inventory_path(ws).exists():
        return test_files(ws)
    return [f for f in testunits.candidate_files(ws) if analyze.base.support_reason(ws, f) is None]


def source_text(ws: Workspace, rel: str) -> str:
    p = ws.source / rel
    return p.read_text(errors="replace") if p.is_file() else ""


# ---- the test cases the source language's parser finds (its syntax.scm's @test.name)

def syntax_cases(ws: Workspace, rel: str) -> list[dict]:
    """[{line, name}] of the test cases the source language's parser finds in source file `rel` (tak/core/syntax.py);
    none with no parser."""
    s = ws.profile.source
    return [{"line": line, "name": name}
            for line, name in syntax.read(syntax.of(s.lang, s.syntax), source_text(ws, rel), rel).tests]


# ---- the source's runner (the source profile's test_list)

def _key(ws: Workspace, rel: str) -> str:
    tl = ws.profile.source.test_list or {}
    h = hashlib.sha256(json.dumps({k: tl.get(k) for k in sorted(tl)}, sort_keys=True).encode())
    h.update(b"\0" + (ws.source / rel).read_bytes() if (ws.source / rel).is_file() else b"\0")
    return h.hexdigest()[:16]


def _fill(cmd: str, env: dict, **kw) -> str:
    out = cmd.replace("{env}", shlex.quote(env.get("env", ""))).replace("{src}", shlex.quote(env.get("src", "")))
    out = out.replace("{kit}", shlex.quote(str(PLUGIN_ROOT)))
    for k, v in kw.items():
        out = out.replace("{" + k + "}", v)
    return out


def _env(ws: Workspace) -> dict:
    """The copy of the source with its packages installed (deps.setup_env), made now when the deps phase did not."""
    env = deps.ready_env(ws)
    if (not env or not env.get("ok") or not Path(env.get("src", "")).is_dir()) and ws.profile.source.env_setup:
        env = deps.setup_env(ws)
    if env and env.get("ok") and Path(env.get("src", "")).is_dir():
        return env
    # no env_setup (or it failed): a copy of the source, so the runner never writes in the source itself (writable, as
    # the copy deps.setup_env makes: the source's files are read-only while tak locks it)
    d = deps.deps_dir(ws) / "source_env"
    src = d / "src"
    if not src.is_dir():
        sandbox.copy(ws, src)
    return {"ok": True, "env": str(d / "venv"), "src": str(src),
            **({"error": env.get("error", "")} if env and not env.get("ok") else {})}


def _sh(ws: Workspace, cmd: str, cwd: str, out_file: Path, timeout: int = LIST_TIMEOUT):
    return run_timed(cmd, timeout, cwd=cwd, shell=True, env={**ws.profile.source.run_env, "TAK_LIST_OUT": str(out_file)})


def _locate(lines: list[str], line: int, name: str, quoted: bool = False) -> int | None:
    """The line holding `name` at or after `line` (a decorator stands before a Python `def`), else anywhere in the
    file; None when no line holds it (a name the code builds when it runs)."""
    pat = re.compile(rf"""(['"`]){re.escape(name)}\1""" if quoted else rf"(?<![\w$]){re.escape(name)}(?![\w$])")
    order = list(range(max(line, 1) - 1, min(len(lines), max(line, 1) + 40))) if line else []
    order += [i for i in range(len(lines)) if i not in set(order)]
    return next((i + 1 for i in order if pat.search(lines[i])), None)


def _node_parse(ws: Workspace, env: dict, files: list[str], out: str) -> dict:
    """The kit's node:test lister (profiles/targets/ts/runner/list.mjs): one JSON line per file with its JUnit. A
    test's line is the one holding its own name (after the last ` > `) in quotes; a name built when it runs (a test
    made in a loop) holds no line: the parser's test cases of the file that have no case yet stand for those calls."""
    found = []
    loaded, failed, seen = runnerlist.node_files(out, lambda f: f, lambda why: why[-3000:])
    for f, data in loaded:
        lines = source_text(ws, f).splitlines()
        lost = 0
        for t in data["tests"] + [{"name": n} for n in data.get("ignored_names") or []]:
            leaf = t["name"].split(junit.NEST)[-1].strip()
            at = _locate(lines, 0, leaf, quoted=True)
            if at:
                found.append({"file": f, "line": at, "name": leaf})
            else:
                lost += 1
        if lost:
            have = {c["line"] for c in found if c["file"] == f}
            found += [{"file": f, "line": c["line"], "name": c["name"], "by": "syntax"}
                      for c in syntax_cases(ws, f) if c["line"] not in have]
    return {"tests": found, "failed_files": failed, "ok": seen}


# parser -> (the {files} it is given, the reader of the output)
def _as_files(files: list[str]) -> str:
    return " ".join(shlex.quote(f) for f in files)


PARSERS = {"node_list_junit": (_as_files, _node_parse)}
# A second command a reader here cannot do without (as testmap.NEEDS; tak/testing/readers.py): none.
NEEDS: dict[str, dict[str, str]] = {}


def _by_command(parser: str):
    """A list reader given as a command (cmd:<command>, tak/run/recipe.py): a recipe's, or a script beside the
    profile (profiles/langs/python/runner/pytest_list.py, profiles/targets/go/runner/gotest.py). {files} is the
    files, shell-quoted; the reader prints the common form, each test with its `file` and `line`, and the files that
    did not load. Run in the copy of the source, with the source's environment."""

    def parse(ws: Workspace, env: dict, files: list[str], out: str) -> dict:
        cmd = _fill(parser[len(recipe.CMD):], env)
        got, _ = recipe.run_reader(cmd, out, cwd=env.get("src") or None, env=ws.profile.source.run_env)
        lc = recipe.list_common(got or {})
        tests = [{"file": t["file"], "line": t["line"], "name": t["name"]} for t in lc["tests"] if t["file"]]
        for t in tests:
            if t["file"] in files and (at := _locate(source_text(ws, t["file"]).splitlines(), t["line"], t["name"])):
                t["line"] = at
        return {"tests": tests, "failed_files": lc["failed_files"], "ok": got is not None}

    return _as_files, parse


def _given(ws: Workspace, files: list[str]) -> tuple[list[str], list[str]]:
    """(files given to the runner, files it is not for: their text does not match `only`)."""
    only = (ws.profile.source.test_list or {}).get("only")
    if not only:
        return files, []
    rx = re.compile(only)
    yes = [f for f in files if rx.search(source_text(ws, f))]
    return yes, [f for f in files if f not in set(yes)]


def listing(ws: Workspace) -> dict:
    return read_json(list_path(ws), default={"files": {}})


def run_list(ws: Workspace) -> dict:
    """`tak tests source-list`: the source's runner lists the tests of every translation unit's file (not run again
    for a file whose hash and the commands did not change). Writes its receipt; a file not listed falls to the regex,
    which is not an error of the step."""
    files = runner_files(ws)
    data = listing(ws)
    cache: dict = data.get("files") or {}
    out: dict = {}
    if not has_runner(ws):
        return ws.write_receipt("tests", LIST, True, {"errors": [], "listed": 0, "no_runner": len(files),
                                                       "note": "the source profile has no test_list"})
    tl = ws.profile.source.test_list
    given, other = _given(ws, files)
    keys = {f: _key(ws, f) for f in given}
    todo = [f for f in given if (cache.get(f) or {}).get("key") != keys[f]]
    run_info = data.get("run") or {}
    if todo:
        env = _env(ws)
        tmp = ws.tak / "tests" / "source_list.out"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        setup_rec = {}
        if tl.get("setup"):
            cmd = _fill(tl["setup"], env)
            r = _sh(ws, cmd, env["src"], tmp, 3600)
            setup_rec = {"exit": r.returncode, **logs.save(ws, "tests", "tests:source_list:setup", cmd=cmd,
                                                            exit=r.returncode, stdout=r.stdout, stderr=r.stderr)}
        as_args, parse = PARSERS.get(tl["parser"]) or _by_command(tl["parser"])
        cmd = _fill(tl["cmd"], env, files=as_args(todo))
        tmp.unlink(missing_ok=True)
        r = _sh(ws, cmd, env["src"], tmp)
        text = r.stdout + ("\n" + tmp.read_text(errors="replace") if tmp.is_file() else "")
        tmp.unlink(missing_ok=True)
        rec = logs.save(ws, "tests", "tests:source_list", cmd=cmd, exit=r.returncode, stdout=text, stderr=r.stderr)
        got = parse(ws, env, todo, text)
        run_info = {"at": now(), "cmd": cmd, "exit": r.returncode, "log": rec.get("id"),
                    **({"setup": setup_rec} if setup_rec else {}), **({"env_error": env["error"]} if env.get("error")
                                                                        else {})}
        why_all = ("" if got["ok"] else f"the runner gave no list (exit {r.returncode}): "
                   + logs.excerpt(r.stderr + r.stdout, 1500, rec, ws))
        for f in todo:
            if f in got["failed_files"]:
                out[f] = {"key": keys[f], "ok": False, "why": logs.excerpt(got["failed_files"][f], 1500, rec, ws)}
            elif why_all:
                out[f] = {"key": keys[f], "ok": False, "why": why_all}
            else:
                seen: set = set()
                cases = []
                for t in got["tests"]:
                    if t["file"] != f or (t["line"], t["name"]) in seen:
                        continue
                    seen.add((t["line"], t["name"]))
                    cases.append({"line": t["line"], "name": t["name"], **({"by": t["by"]} if t.get("by") else {})})
                if not cases:      # not sure: a test defined only on another platform, a file of helpers
                    out[f] = {"key": keys[f], "ok": False, "why": "the runner lists no test case in this file here "
                              "(a test defined only on another platform or with a package missing, or a file with "
                              "no test of its own)"}
                    continue
                out[f] = {"key": keys[f], "ok": True, "cases": sorted(cases, key=lambda c: (c["line"], c["name"]))}
    for f in given:
        if f not in out:
            out[f] = cache[f]
    for f in other:
        out[f] = {"key": "", "ok": False, "not_given": True,
                  "why": f"the runner is not for this file (its text does not match the profile's `only`: {tl['only']})"}
    write_json(list_path(ws), {"at": now(), "run": run_info, "files": out})
    bad = {f: e["why"][-300:] for f, e in out.items() if not e["ok"] and not e.get("not_given")}
    return ws.write_receipt("tests", LIST, True, {
        "errors": [], "listed": sum(1 for e in out.values() if e["ok"]), "not_listed": bad,
        "not_given": sum(1 for e in out.values() if e.get("not_given")),
        "cases": sum(len(e.get("cases") or []) for e in out.values()), **({"run": run_info} if run_info else {})})


def listed_fresh(ws: Workspace) -> bool:
    """The listing covers every current test file (the source does not change during a run)."""
    if not ws.receipt("tests", LIST):
        return False
    have = listing(ws).get("files") or {}
    return all(f in have for f in runner_files(ws))


# ---- the list of the source test files

def runner_ok(ws: Workspace, rel: str) -> dict | None:
    e = (listing(ws).get("files") or {}).get(rel)
    return e if e and e.get("ok") else None


def load_rule(ws: Workspace) -> dict | None:
    p = rule_path(ws)
    return read_json(p, default=None)


def _files_shape(files) -> list[str]:
    form = ('"files" is a list [{"path": "<source test file>", "kind": "tests" | "support" | "skip", "why": "...", '
            '"used_by": ["<test file>", ...]}, ...]: `why` for support and skip, `used_by` (a support file) the test '
            'files that use it')
    if not isinstance(files, list):
        return [form]
    probs = []
    for i, e in enumerate(files):
        at = f"files[{i}]"
        if not isinstance(e, dict) or not isinstance(e.get("path"), str) or not e["path"].strip():
            probs.append(f"{at}: {form}")
            continue
        at = f"files[{i}] ({e['path']})"
        if e.get("kind") not in FILE_KINDS:
            probs.append(f"{at}: `kind` is one of {', '.join(FILE_KINDS)}")
        elif e["kind"] != "tests" and not str(e.get("why") or "").strip():
            probs.append(f"{at}: a {e['kind']} file says `why` (what the file is)")
        ub = e.get("used_by")
        if ub is not None and (not isinstance(ub, list) or not all(isinstance(f, str) for f in ub)):
            probs.append(f"{at}: `used_by` is a list of source test files")
    return probs


def _shape(data) -> list[str]:
    if not isinstance(data, dict) or "files" not in data:
        return [('the answer is a JSON object {"files": [{"path", "kind", "why", "used_by"}, ...]}')]
    return _files_shape(data["files"])


def file_kinds(ws: Workspace) -> dict[str, dict] | None:
    """The list of the source test files (path -> {kind, why, used_by}) when it reads, else None (the draft)."""
    data = load_rule(ws)
    if not isinstance(data, dict) or "files" not in data or _files_shape(data["files"]):
        return None
    return {e["path"]: e for e in data["files"]}


def submit_rule(ws: Workspace, path: str) -> dict:
    """`tak tests rule <file.json>`: keep the list of the source test files (its shape is checked now; what it says,
    by `tak verify tests source_rule`)."""
    data = json_file(path)
    if probs := _shape(data):
        raise TakError("the list is not written: " + "; ".join(probs[:20]))
    write_json(rule_path(ws), {"at": now(), "files": data["files"]})
    return {"ok": True, "list": str(rule_path(ws)), "files": len(data["files"]),
            "next": f"tak verify tests {RULE} --ws {ws.root}"}


def _list_problems(ws: Workspace, files: list[dict]) -> list:
    """The list of the source test files: every test file to translate once (protocol: the inventory is built from
    it), `used_by` names test files of the list; a file the source's runner lists cases in holds tests (outcome:
    the runner ran the old code's own listing); a list that does not follow the draft is advice."""
    cands = testunits.candidate_files(ws)
    seen: dict[str, int] = {}
    for e in files:
        seen[e["path"]] = seen.get(e["path"], 0) + 1
    probs = []
    if miss := [f for f in cands if f not in seen]:
        probs.append(checks.fail(ws, "tests.list_files", "missing",
                                 f"{len(miss)} test files to translate are not in the list: {miss[:30]}", unit=RULE))
    if extra := [f for f in seen if f not in set(cands)]:
        probs.append(checks.fail(ws, "tests.list_files", "unknown",
                                 f"not test files to translate (the analysis's `test` files of a translated suite, "
                                 f"with some text): {extra[:30]}", unit=RULE))
    if twice := [f for f, n in seen.items() if n > 1]:
        probs.append(checks.fail(ws, "tests.list_files", "twice", f"listed more than once: {twice[:30]}", unit=RULE))
    kinds = {e["path"]: e for e in files}
    testsf = {f for f, e in kinds.items() if e["kind"] == "tests"}
    for f, e in kinds.items():
        if bad := [u for u in e.get("used_by") or [] if u not in testsf]:
            probs.append(checks.fail(ws, "tests.list_files", f"used_by:{f}",
                                     f"{f}: used_by names files that are not `tests` files of the list: {bad[:10]}",
                                     unit=RULE))
    for f, e in kinds.items():
        if e["kind"] == "tests":
            continue
        lst = runner_ok(ws, f)
        own = [c for c in (lst or {}).get("cases") or [] if not c.get("by")]
        if own:
            probs.append(checks.fail(
                ws, "tests.list_runner", f,
                f"{f}: called {e['kind']}, but the source's runner lists {len(own)} test cases in it "
                f"({', '.join(c['name'] for c in own[:5])}): a file with test cases of its own is a `tests` file",
                unit=RULE))
            continue
        n = len(syntax_cases(ws, f))
        if n:
            checks.fail(ws, "tests.list_draft", f,
                        f"{f}: called {e['kind']}, but the parser finds {n} test cases in it (a hint that can be "
                        "wrong: helpers often look like tests)", unit=RULE)
    for f in sorted(testsf):
        if (why := analyze.base.support_reason(ws, f)) is not None:
            checks.fail(ws, "tests.list_draft", f, f"{f}: called a tests file; the analysis calls it a support file "
                        f"({why})", unit=RULE)
    return probs


def verify_rule(ws: Workspace) -> dict:
    """`tak verify tests source_rule`: the list of the source test files (while the inventory is not built from it
    yet; after, the inventory is what it is)."""
    rule = load_rule(ws)
    probs: list = []
    if not testunits.inventory_path(ws).exists():
        if rule is None:
            probs.append(f"no answer submitted: `tak tests rule <answer.json> --ws {ws.root}`")
        elif sp := _shape(rule):
            probs.append(checks.fail(ws, "tests.list_shape", "shape", "; ".join(sp[:15]), unit=RULE))
        else:
            probs += _list_problems(ws, rule["files"])
    probs = [p for p in probs if p]
    return ws.write_receipt("tests", RULE, not probs, {"errors": probs})


# ---- the draft of one unit

def draft(ws: Workspace, unit: dict) -> list[dict]:
    """[{source, name, by}] of the unit's source files: the runner's (always: a measure of the old code), else the
    parser's (a hint: none with hints off, tak/run/hints.py)."""
    out = []
    for rel in testunits.unit_test_files(unit):
        if lst := runner_ok(ws, rel):
            cases, by = lst.get("cases") or [], "runner"
        elif not hints.off(ws):
            cases, by = syntax_cases(ws, rel), "syntax"
        else:
            continue
        out += [{"source": f"{rel}:{c['line']}", "name": c["name"], "by": c.get("by") or by} for c in cases]
    return out


def draft_by(ws: Workspace, unit: dict) -> dict:
    """file -> where its draft comes from, and why the runner did not list it when it did not."""
    out = {}
    for rel in testunits.unit_test_files(unit):
        e = (listing(ws).get("files") or {}).get(rel)
        out[rel] = {"by": "runner" if e and e.get("ok") else "syntax",
                    **({"runner_did_not_list": e["why"]} if e and not e.get("ok") else {})}
    return out


def counts(ws: Workspace) -> dict:
    """Test files of the translation units by where their draft comes from (REPORT.md)."""
    try:
        units = _units(ws)
    except Exception:  # noqa: BLE001
        return {}
    out = {"runner": 0, "syntax": 0}
    for u in units:
        for v in draft_by(ws, u).values():
            out[v["by"]] += 1
    return out
