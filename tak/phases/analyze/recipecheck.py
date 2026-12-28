"""`tak verify recipe <side>`: a recipe of commands (tak/run/recipe.py) is checked by running it.

The recipe-writer writes the commands of one side and a small sample program of that side's language, in
.tak/recipes/draft/<side>/sample/ (a kit target profile drafts one, its [sample]: recipe.sample_of; its `files` are
the program to write there, and a key of `sample` this check does not name is not read). tak runs the commands on a copy of the sample and asks what every measure of the
run will need from them, the same questions in every language:
- target: the build passes on the sample (`recipe.build_ok`) and fails once the sample's `bad` text is put in
  (`recipe.build_bad`: a build command that does nothing, or always exits 0, is seen here); the test command, read by
  the recipe's reader, gives every sample test with the status the recipe says, at least one passing and one failing
  (`recipe.tests_read`: a command that runs no test, or a reader that reads none, is seen here, the stand-in of the
  test command); `run_one` runs the failing test alone (`recipe.run_one`); `run_program` runs the sample program and
  it prints what the recipe says (`recipe.program`); a list command (given as a command reader) lists the sample's
  tests (`recipe.list_tests`) and gives each the (path, name) the test command's reader gives it
  (`recipe.list_names`); a `packages` command does not list the package of `sample.package` on the sample, and
  lists it once that package is written into the sample's manifest (`recipe.packages`, the stand-in of the packages
  command: one that lists nothing is seen here; no command at all leaves the packages not measured).
- source: `setup` installs the source's packages (`recipe.setup`); `run_program` runs the sample program twice and it
  prints what the recipe says, the same both times (`recipe.program`); a `test` command on a copy of the old code reads
  at least one test (`recipe.tests_read`), and a list command that counts many fewer or more cases than it is advice
  (`recipe.count`).
A recipe that passes is frozen (recipe.freeze) and every command of the run is its own. Its shape is `recipe.shape`.
Both sides: a command that has a placeholder tak does not fill there (`recipe.placeholder`, recipe.PLACES), or a reader
tak does not have (`recipe.reader`, tak/testing/readers.py), goes back to the writer with the names tak has. Every command
is run from the recipe with {recipe} filled (recipe.resolved); one that still has {recipe} is the kit's bug (a
warning, `analyze.recipe_unfilled`), never the writer's.
"""
from __future__ import annotations

import dataclasses
import os
import shlex
import shutil
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

from tak.core import checks, logs
from tak.core.util import TakError, json_sha, read_json, rmtree, run_proc, swapped
from tak.driver import team
from tak.profiles.readernames import PACKAGE_READERS
from tak.run import delivercontract, env, recipe, recipewrong, targetpkgs, trust
from tak.run.ws import Workspace
from tak.source import analyze, deps
from tak.testing import deliver, readers, unmeasured
from tak.testing.translated import sourcelist, testcmd, testmap
from tak.testing.translated.junit import NEST, parse_junit
from tak.testing.translated.testcmd import filter_arg, parse_results, test_env

TIMEOUT = 1800
SAMPLE = "sample"


PREFIX = "recipe."       # + a side: the unit that writes and checks that side's recipe


def uid(side: str) -> str:
    return f"{PREFIX}{side}"


def check_dir(ws: Workspace, side: str) -> Path:
    """Where tak runs the sample (its builds write there); gone once the recipe passes."""
    return recipe.recipes_dir(ws) / "check" / side


def view(ws: Workspace, side: str, rec: dict):
    """The profile side the run would read with this recipe frozen (`rec` as `recipe.resolved` gives it: {recipe}
    its draft folder for now)."""
    p = ws.profile_hints
    base = p.side(side)
    return dataclasses.replace(base, **recipe.fields_of(side, rec, base))


def _sh(ws: Workspace, cmd: str, cwd: Path, env: dict | None, timeout: int = TIMEOUT) -> dict:
    if left := recipe.unfilled(cmd):          # every command of the check comes from recipe.resolved and the run's fill
        why = (f"kit bug: tak did not fill {', '.join('{' + n + '}' for n in left)} in `{cmd[:300]}` before running "
               "it; the recipe is not at fault (do not work around it), the kit's check is")
        trust.record(ws, "analyze", "recipe.unfilled", [why], kind="analyze.recipe_unfilled")
        return {"exit": "kit", "stdout": "", "stderr": why}
    try:
        r = run_proc(cmd, cwd=cwd, shell=True, timeout=timeout, env={**os.environ, **(env or {})}, reap=True)
        return {"exit": r.returncode, "stdout": r.stdout, "stderr": r.stderr}
    except subprocess.TimeoutExpired:
        return {"exit": "timeout", "stdout": "", "stderr": f"timed out after {timeout}s"}
    except (subprocess.SubprocessError, OSError) as e:
        return {"exit": "error", "stdout": "", "stderr": str(e)}


def _show(ws: Workspace, side: str, what: str, cmd: str, r: dict) -> str:
    rec = logs.save(ws, "analyze", f"recipe:{side}:{what}", cmd=cmd, exit=r["exit"], stdout=r["stdout"],
                    stderr=r["stderr"], unit=uid(side))
    return logs.excerpt(r["stderr"] + r["stdout"], 1500, rec, ws)


def _fail(probs: list, ws, check: str, side: str, text: str) -> None:
    checks.add(probs, ws, check, uid(side), text)


# ---------------------------------------------------------------- shape
READER_HELP = ("a reader tak has (`tak parse --list`) or {\"cmd\": \"<a command that reads the "
               "output on its stdin and prints the common form>\"}")


def shape_problems(side: str, rec) -> list[str]:
    """What the next step cannot read in a recipe (its shape; tak/run/recipe.py)."""
    if not isinstance(rec, dict):
        return ["the recipe is not a JSON object"]
    bad = []
    g = recipe._get

    def text(keys, need=True):
        v = g(rec, keys)
        if v is None and not need:
            return
        if not isinstance(v, str) or not v.strip():
            bad.append(f"`{'.'.join(keys)}` is a command (a non-empty string)")

    if side == "target":
        text(("build", "cmd"))
        text(("test", "cmd"))
        text(("run_program", "cmd"))
        if not isinstance(rec.get("exts"), list) or not rec["exts"] or not all(isinstance(e, str) for e in rec["exts"]):
            bad.append("`exts` lists the file endings of the target's code ([\".rs\"])")
        r = g(rec, ("test", "reader"))
        if not (isinstance(r, str) and r) and not (isinstance(r, dict) and isinstance(r.get("cmd"), str)):
            bad.append(f"`test.reader` is {READER_HELP}")
        b = g(rec, ("build", "reader"))
        if b is not None and not isinstance(b, (str, dict)):
            bad.append("`build.reader` is text, {\"regex\", \"levels\"} or {\"cmd\"}")
        s = rec.get(SAMPLE) or {}
        if not isinstance(s.get("bad"), dict) or not s["bad"].get("file") or not isinstance(s["bad"].get("text"), str):
            bad.append("`sample.bad` is {\"file\": a file of the sample, \"text\": that file with a build error}")
        ts = s.get("tests")
        if not isinstance(ts, list) or not all(isinstance(t, dict) and t.get("name") and t.get("status") in
                                               ("pass", "fail") for t in ts):
            bad.append("`sample.tests` lists the sample's tests: [{\"name\", \"status\": \"pass\" | \"fail\"}]")
        elif not ({t["status"] for t in ts} >= {"pass", "fail"}):
            bad.append("`sample.tests` has at least one test that passes and one that fails (the failing one shows "
                       "that the test command and its reader see a failure)")
        for k in ("run_one", "env", "list_tests", "packages"):
            if k in rec and not isinstance(rec[k], dict):
                bad.append(f"`{k}` is an object")
        bad += _packages_shape(rec)
    else:
        text(("run_program", "cmd"))
        text(("setup",), need=False)
        if "test" in rec:
            text(("test", "cmd"))
            r = g(rec, ("test", "reader"))
            if not (isinstance(r, str) and r) and not (isinstance(r, dict) and isinstance(r.get("cmd"), str)):
                bad.append(f"`test.reader` is {READER_HELP}")
        if not isinstance(rec.get("installed", []), list):
            bad.append("`installed` is a list of globs under {env}")
        dl = rec.get("deliver", {})
        if not isinstance(dl, dict) or not all(isinstance(v, list) and v and all(isinstance(c, str) and c.strip()
                                                                                 for c in v) for v in dl.values()):
            bad.append("`deliver` is {\"<build of the delivery contract>\": [commands that build and install into "
                       "{prefix}]}")
    ts = rec.get("tools", [])
    if not isinstance(ts, list) or not all(isinstance(t, str) and t.strip() for t in ts):
        bad.append("`tools` lists the programs the commands run ([\"cargo\", \"cargo-nextest\"]): each one must be on "
                   "this machine")
    p = (rec.get(SAMPLE) or {}).get("program")
    if not isinstance(p, dict) or not p.get("file") or not isinstance(p.get("prints"), str):
        bad.append("`sample.program` is {\"file\": the sample program (in the sample folder), \"prints\": what it "
                   "prints}")
    return bad


def _packages_shape(rec: dict) -> list[str]:
    """The `packages` command (optional) and the sample's package it is tried on."""
    pk = rec.get("packages")
    if not isinstance(pk, dict):
        return []
    bad = []
    rd = pk.get("reader") or "json"
    if not (isinstance(rd, str) and rd) and not (isinstance(rd, dict) and isinstance(rd.get("cmd"), str)):
        bad.append(f"`packages.reader` is one of {', '.join(PACKAGE_READERS)} or {{\"cmd\": \"<your reader>\"}}")
    if not (isinstance(pk.get("cmd"), str) and pk["cmd"].strip()):
        bad.append("`packages.cmd` is a command, run in the folder to read, that prints the packages the code uses")
    fs = pk.get("files", [])
    if not isinstance(fs, list) or not all(isinstance(f, str) and f for f in fs):
        bad.append("`packages.files` lists the names (or globs) of the files that name packages: the manifests, "
                   "the lockfiles")
    sp = (rec.get(SAMPLE) or {}).get("package")
    if not isinstance(sp, dict) or not sp.get("file") or not isinstance(sp.get("text"), str) \
            or not isinstance(sp.get("name"), str) or not sp["name"]:
        bad.append("`sample.package` is {\"file\": a file of the sample, \"text\": that file naming one package "
                   "from outside, \"name\": that package}: tak checks that `packages` lists it (no build is run)")
    return bad


def read(ws: Workspace, side: str) -> dict:
    """The recipe-writer's answer, as the next step reads it (raises when it cannot)."""
    p = recipe.draft_path(ws, side)
    if not p.is_file():
        raise TakError(f"no recipe at {p}")
    rec = read_json(p)
    if bad := shape_problems(side, rec):
        raise TakError("; ".join(bad))
    return rec


# ---------------------------------------------------------------- the target
# What some runners put before a test's own name (a module path, a subtest's parent, a class, a test binary). The
# sample names a test by its own name, and a reader may give the longer one: the same name always fits, these only
# let a longer one fit too. A runner that joins with another mark is read when its reader gives the test's own name.
_JOINERS = ("::", "/", ".", NEST, "$")


def _status_of(data: dict, name: str) -> str | None:
    for t in data.get("tests") or []:
        if t["name"] == name or t["name"].endswith(tuple(j + name for j in _JOINERS)):
            return t["status"]
    return None


def _same_names(ws: Workspace, sample: list[dict], listed: list[dict], data: dict, miss: list, probs: list) -> None:
    """The list and the test command name each sample test the same way: a unit's own test is found by the pairs
    (path, name) the list gives it (testmap.run_keys: the same name, else the one whose last part it is), and every
    one of them is looked up in the round's results (driver/verify.py unit_test_problems). A reader whose two modes
    name a test two ways (a test binary named one way when listed, another when run) tells every unit that names that
    test that it did not run."""
    ran = {(x["path"], x["name"]) for x in data.get("tests") or []}
    bad = []
    for e in sample:
        if e["name"] in miss:
            continue
        own = [x for x in listed if x["name"] == e["name"]] or [
            x for x in listed if x["name"].endswith(("::" + e["name"], NEST + e["name"]))]
        if len({x["name"] for x in own}) > 1:          # two tests end so: a unit names neither by this name
            continue
        for x in own:
            if (x["path"], x["name"]) not in ran:
                runs = sorted({p for p, n in ran if n == x["name"]}) or ["(none of that name)"]
                bad.append(f"`{x['name']}`: the list gives path `{x['path']}`, the test command's reader "
                           f"{', '.join(f'`{p}`' for p in runs[:4])}")
    if bad:
        _fail(probs, ws, "recipe.list_names", "target",
              f"`list_tests` and the test command name a sample test two ways: {'; '.join(bad[:6])}. tak finds the "
              "tests a unit names by the (path, name) the list gives, in the test command's results: a unit that "
              "names such a test is told it did not run. Make the list reader give each test the path the test "
              "reader gives it.")


# ---------------------------------------------------------------- a list that says it may run beside another
BESIDE_SLOT = "7919"        # the slot of the check's call: no run gives it (a run's slots are 1 to its list jobs)


def _files_at(tree: Path) -> dict[str, tuple]:
    """Every file under `tree` with what a write changes of it (folders left out: a temp folder made and removed
    beside a call's own changes its parent's time and nothing a reader reads)."""
    out = {}
    for f in tree.rglob("*"):
        try:
            st = f.lstat()
        except OSError:
            continue
        if not stat.S_ISDIR(st.st_mode):
            out[f.relative_to(tree).as_posix()] = (st.st_ino, st.st_size, st.st_mtime_ns)
    return out


def _moved(before: dict, after: dict) -> list[str]:
    """The files made, changed or removed between two looks, but for the ones named with the check's slot."""
    return sorted(f for f in {*before, *after} if before.get(f) != after.get(f) and BESIDE_SLOT not in f)


def _listed_names(t, tl: dict, r: dict, work: Path, env: dict) -> list:
    if str(tl.get("parser")).startswith(recipe.CMD):
        got, _ = recipe.run_reader(tl["parser"][len(recipe.CMD):], r["stdout"], r["stderr"], cwd=work, env=env)
        lc = recipe.list_common(got or {})
        return sorted([x["path"], x["name"]] for x in lc["tests"]) + sorted(lc["failed_files"])
    data = parse_junit(r["stdout"])
    return (sorted([x["path"], x["name"]] for x in data["tests"]) + sorted(data.get("ignored_names") or [])
            + sorted(b["path"] for b in data.get("load_errors") or []))


def _list_beside(ws: Workspace, t, tdir: Path, s: dict, work: Path, probs: list, out: dict) -> None:
    """`recipe.list_beside`: a `list_tests.cmd` that names $TAK_SLOT tells tak that calls of it may run at once
    (tak/testing/translated/testmap.py `beside`); the word is measured on the sample, not taken on trust. With the sample built
    by a list alone, a call with a slot ends with exit 0, lists the same tests, and makes, changes or removes no
    file but ones named with its slot; with the sample's build error in the program it still leaves every other
    file as it was (a build step that built beside a reader would put a new folder in the place of the one being
    read, or remove it). A recipe that fails it would give agents list errors that come from another agent's call."""
    tl = t.test_list or {}
    if not testmap.names_slot(tl.get("cmd") or "") or (tl.get("targets") or "").strip():
        return
    lc = tl["cmd"].replace("{scope}", "").replace("{target_dir}", shlex.quote(str(tdir)))
    env = test_env(t)
    slot = {**env, testmap.SLOT: BESIDE_SLOT}
    alone = _sh(ws, lc, work, env)
    if alone["exit"] != 0:                  # the list itself does not run on the sample: not this check's to say
        return
    bad = []
    before = _files_at(work)
    r = _sh(ws, lc, work, slot)
    moved = _moved(before, _files_at(work))
    if r["exit"] != 0:
        bad.append(f"on the sample a list alone has just built, it exits {r['exit']} (it must list, exit 0: tak runs "
                   f"a call that exits non-zero again alone, so every list would run twice): "
                   + _show(ws, "target", "list_beside", lc, r))
    elif _listed_names(t, tl, r, work, env) != _listed_names(t, tl, alone, work, env):
        bad.append("it does not list the tests the same command lists alone: " + _show(ws, "target", "list_beside", lc, r))
    with swapped(work / s["bad"]["file"], s["bad"]["text"]):
        before = _files_at(work)
        rb = _sh(ws, lc, work, slot)
        moved_bad = _moved(before, _files_at(work))
    if moved or moved_bad:
        both = [*moved, *(x for x in moved_bad if x not in moved)]
        bad.append(f"it made, changed or removed {both[:8]}"
                   + (f" ({len(both)} files)" if len(both) > 8 else "")
                   + ("" if moved else f" with the build error of `sample.bad` in {s['bad']['file']}")
                   + ", files other calls read or write at the same moment")
    out["list_beside"] = [r["exit"], rb["exit"]]
    if bad:
        _fail(probs, ws, "recipe.list_beside", "target",
              f"`list_tests.cmd` names $TAK_SLOT, which tells tak that calls of it may run at once, each given a "
              f"TAK_SLOT of its own. Run with TAK_SLOT={BESIDE_SLOT}: {'; '.join(bad)}. A call given a slot writes "
              "only files and folders named with that slot, and builds nothing the other calls read (when it would "
              "have to, it exits non-zero and tak runs it again alone, TAK_SLOT empty). Make the command do that, or "
              "take $TAK_SLOT out of it: its lists then run one at a time.")


def _target(ws: Workspace, rec: dict, probs: list) -> dict:
    t = view(ws, "target", rec)
    tdir = ws.profile_hints.target_dir
    s = rec[SAMPLE]
    src = recipe.files_dir(ws, "target", draft=True) / SAMPLE
    work = check_dir(ws, "target") / "sample"
    if not src.is_dir():
        _fail(probs, ws, "recipe.shape", "target", f"write the sample program in {src}")
        return {}
    rmtree(work.parent, ignore_errors=True)
    shutil.copytree(src, work, symlinks=True)
    out: dict = {}
    r = _sh(ws, t.check, work, t.run_env)
    out["build"] = r["exit"]
    if r["exit"] != 0:
        _fail(probs, ws, "recipe.build_ok", "target", f"`build.cmd` fails on the sample (exit {r['exit']}): "
              + _show(ws, "target", "build", t.check, r))
    with swapped(work / s["bad"]["file"], s["bad"]["text"]):
        rb = _sh(ws, t.check, work, t.run_env)
    out["build_bad"] = rb["exit"]
    if rb["exit"] == 0:
        _fail(probs, ws, "recipe.build_bad", "target", f"`build.cmd` passes with the build error of `sample.bad` in "
              f"{s['bad']['file']}: a build that does not see an error measures nothing")
    if t.test_build:
        r = _sh(ws, t.test_build, work, test_env(t))
        if r["exit"] != 0:
            _fail(probs, ws, "recipe.tests_read", "target", f"`test.build` fails on the sample (exit {r['exit']}): "
                  + _show(ws, "target", "test_build", t.test_build, r))
            return out
    cmd = testcmd.test_command(t, tdir)
    r = _sh(ws, cmd, work, test_env(t))
    data = parse_results(t, r["stdout"], work, r["stderr"])
    out["tests"] = {x["name"]: x["status"] for x in data.get("tests") or []}
    wrong = [f"{e['name']}: {_status_of(data, e['name']) or 'not read'} (the recipe says {e['status']})"
             for e in s["tests"] if _status_of(data, e["name"]) != e["status"]]
    if data.get("unread") or wrong:
        _fail(probs, ws, "recipe.tests_read", "target",
              f"the test command on the sample, read by `test.reader`: {data.get('unread') or '; '.join(wrong[:10])}"
              f" (it read {len(data.get('tests') or [])} tests: {sorted(out['tests'])[:10]}; output: "
              + _show(ws, "target", "test", cmd, r) + ")")
    elif t.test_filter:
        failing = next(x for x in data["tests"] if x["status"] == "fail")
        one = testcmd.test_command(t, tdir, filter_arg(t, [failing]))
        r1 = _sh(ws, one, work, test_env(t))
        d1 = parse_results(t, r1["stdout"], work, r1["stderr"])
        names = {x["name"] for x in d1.get("tests") or []}
        if failing["name"] not in names or len(names) > 1:
            _fail(probs, ws, "recipe.run_one", "target",
                  f"`run_one` for {failing['name']} ran {sorted(names)[:10]} (`{one}`): a fixer's check runs only "
                  "the tests given to it")
    tl = t.test_list or {}
    if tl.get("cmd") and str(tl.get("parser")).startswith(recipe.CMD):
        lc = tl["cmd"].replace("{scope}", "").replace("{target_dir}", shlex.quote(str(tdir)))
        r = _sh(ws, lc, work, test_env(t))
        got, why = recipe.run_reader(tl["parser"][len(recipe.CMD):], r["stdout"], r["stderr"], cwd=work,
                                     env=test_env(t))
        listed = [x for x in recipe.list_common(got or {})["tests"] if not x["ignored"]]     # as a run reads it
        names = {x["name"] for x in listed}
        if miss := [e["name"] for e in s["tests"] if not any(n == e["name"] or n.endswith(e["name"]) for n in names)]:
            _fail(probs, ws, "recipe.list_tests", "target", f"`list_tests` does not list {miss[:10]} of the "
                  f"sample{f' ({why})' if why else ''}: " + _show(ws, "target", "list", lc, r))
        if not data.get("unread") and not wrong:
            _same_names(ws, s["tests"], listed, data, miss, probs)
    _list_beside(ws, t, tdir, s, work, probs, out)
    if isinstance(t.packages, dict) and t.packages:
        _packages(ws, t.packages, rec, work, probs, out)
    _program(ws, "target", t.snippet_run, rec, work, t.run_env, probs, out,
             target=shlex.quote(str(work)))
    return out


def _packages(ws: Workspace, cmd: dict, rec: dict, work: Path, probs: list, out: dict) -> None:
    """The `packages` command on the sample: it reads, it does not list the sample's package, and it lists it (as
    named by the code, `direct`) once `sample.package.text` is written over its file; the file is put back."""
    sp = rec[SAMPLE]["package"]
    want = targetpkgs.norm_name(sp["name"])
    got, why = targetpkgs.list_packages(ws, work, cmd)
    if got is None:
        _fail(probs, ws, "recipe.packages", "target", f"`packages` on the sample: {why}")
        return
    if any(targetpkgs.norm_name(e["name"]) == want for e in got):
        _fail(probs, ws, "recipe.packages", "target", f"`packages` lists `{sp['name']}` on the sample before "
              f"`sample.package` is put in (it read {[e['name'] for e in got][:10]}): the sample names no package, "
              "or the command lists what is not there")
    with swapped(work / sp["file"], sp["text"]):
        got2, why2 = targetpkgs.list_packages(ws, work, cmd)
    out["packages"] = [e["name"] for e in got2 or []]
    if got2 is None:
        _fail(probs, ws, "recipe.packages", "target", f"`packages` with `sample.package` in {sp['file']}: {why2}")
    elif not any(targetpkgs.norm_name(e["name"]) == want and e.get("direct", True) for e in got2):
        _fail(probs, ws, "recipe.packages", "target", f"`packages` does not list `{sp['name']}` once {sp['file']} "
              f"names it (it read {out['packages'][:10]}): a package list that misses a package measures nothing")


def _program(ws: Workspace, side: str, tpl: str, rec: dict, where: Path, run_env: dict, probs: list, out: dict,
             times: int = 1, **fill) -> None:
    """The sample program, run by `run_program` in a case folder of its own, prints `sample.program.prints`."""
    p = rec[SAMPLE]["program"]
    f = where / p["file"]
    case = check_dir(ws, side) / "case"
    seen = []
    for _ in range(times):
        rmtree(case, ignore_errors=True)
        case.mkdir(parents=True)
        for rel, text in (p.get("files") or {}).items():           # what the program reads in its case's folder
            (case / rel).parent.mkdir(parents=True, exist_ok=True)
            (case / rel).write_text(str(text))
        try:            # filled as the run fills it (tak/testing/acceptance/run.py, tak/source/deps.py)
            cmd = tpl.format(**{**({"file": shlex.quote(str(f)), "name": f.stem, "tmp": str(case)} if side == "target"
                                   else {"file": f, "tmp": case, "flags": ""}), **fill})
        except (KeyError, IndexError, ValueError) as e:
            _fail(probs, ws, "recipe.shape", side, f"`run_program.cmd` has a placeholder tak does not fill ({e}); "
                  "write a literal brace as {{ }}")
            return
        r = _sh(ws, cmd, case, run_env, 600)
        seen.append(r)
        if r["exit"] != 0 or r["stdout"].strip() != p["prints"].strip():
            _fail(probs, ws, "recipe.program", side, f"`run_program` on {p['file']} exits {r['exit']} and prints "
                  f"{r['stdout'].strip()[:300]!r}, not {p['prints'].strip()[:300]!r}: " + _show(ws, side, "program", cmd, r))
            return
    if len({(x["stdout"], x["exit"]) for x in seen}) > 1:
        _fail(probs, ws, "recipe.program", side, "`run_program` prints differently in two runs of the sample program "
              "(set what makes a run print the same, in `env`)")
    out["program"] = seen[-1]["exit"]


# ---------------------------------------------------------------- the source
def _source(ws: Workspace, rec: dict, probs: list) -> dict:
    s = view(ws, "source", rec)
    sample = recipe.files_dir(ws, "source", draft=True) / SAMPLE
    if not (sample / rec[SAMPLE]["program"]["file"]).is_file():
        _fail(probs, ws, "recipe.shape", "source", f"write the sample program in {sample}")
        return {}
    out: dict = {}
    env = {"env": "", "src": ""}
    if s.env_setup:
        env = deps.setup_env(ws, s)
        out["setup"] = env.get("ok")
        if not env.get("ok"):
            _fail(probs, ws, "recipe.setup", "source", f"`setup` failed: {env.get('error', '')}")
            return out
    _program(ws, "source", s.probe_run, rec, sample, s.run_env, probs, out, times=2, env=env.get("env", ""))
    _install(ws, rec, probs, out)
    if isinstance(rec.get("test"), dict):
        senv = sourcelist._env(ws) if not env.get("src") else env
        cmd = sourcelist._fill(rec["test"]["cmd"], senv)              # as the run fills the source's commands
        r = _sh(ws, cmd, Path(senv["src"]), s.run_env, 3600)
        reader = SimpleNamespace(test_parser=recipe.reader_field(rec["test"].get("reader")), test_path=[])
        data = parse_results(reader, r["stdout"], Path(senv["src"]), r["stderr"])     # as a test round reads
        out["tests"] = len(data.get("tests") or [])
        if not data.get("tests"):
            _fail(probs, ws, "recipe.tests_read", "source", f"`test.cmd` on the old code reads no test "
                  f"({data.get('unread') or 'none read'}): " + _show(ws, "source", "test", cmd, r))
        elif s.test_list.get("cmd"):
            _count(ws, s, senv, out, probs)
    return out


def _install(ws: Workspace, rec: dict, probs: list, out: dict) -> None:
    """The builds of the delivery contract that give no commands (tak/testing/deliver/commands.py): the recipe gives
    them, and each one, run once on a clean copy of the source, must build and install something (recipe.install)."""
    if not delivercontract.active(ws):
        return
    c = delivercontract.contract(ws)
    mine = rec.get("deliver") or {}
    for name in deliver.commands.needs_recipe(c):
        if not mine.get(name):
            _fail(probs, ws, "recipe.shape", "source", f"`deliver` gives no commands of the delivery contract's build "
                  f"`{name}` (the contract has none): the commands that build the source and install it into {{prefix}}")
            continue
        b = next(x for x in c["build"] if x["name"] == name)
        r = deliver.install.run_build(ws, c, {**b, "commands": mine[name], "checks": []}, "recipe", ws.source,
                              card_checks=False)
        out.setdefault("deliver", {})[name] = {"built": r["built"], "installed": len(r["tree"])}
        if not r["ok"] or not r["tree"]:
            _fail(probs, ws, "recipe.install", "source",
                  f"`deliver.{name}` " + ("; ".join(r["errors"])[:1500] if not r["ok"] else
                                          "installed nothing into {prefix}: the delivered repo is compared with what "
                                          "it installs"))
        for x in (r["work"], r["prefix"]):
            rmtree(x, ignore_errors=True)


def _count(ws: Workspace, s, senv: dict, out: dict, probs: list) -> None:
    """Advice: the list command counts about as many cases as the test command runs."""
    try:
        files = analyze.base.source_test_files(ws)
        as_args, parse = sourcelist.PARSERS.get(s.test_list["parser"]) or sourcelist._by_command(s.test_list["parser"])
        cmd = sourcelist._fill(s.test_list["cmd"], senv, files=as_args(files))
        r = _sh(ws, cmd, Path(senv["src"]), s.run_env)
        n = len(parse(ws, senv, files, r["stdout"])["tests"])
    except Exception as e:  # noqa: BLE001  (advice only)
        n, out["count_error"] = None, str(e)[:300]
    out["listed"] = n
    if n is not None and abs(n - out["tests"]) > max(2, out["tests"] // 10):
        _fail(probs, ws, "recipe.count", "source", f"`list_tests` lists {n} cases and `test` runs {out['tests']}")


def _tools(ws: Workspace, side: str, rec: dict, probs: list) -> None:
    """Each program of `tools` is on this machine: on PATH (the run's book applied) or in the book."""
    if gone := env.absent(ws, rec.get("tools")):
        _fail(probs, ws, "recipe.tools", side,
              f"`tools` names {', '.join(gone)}, not on this machine: use commands that run what is here, or (a "
              "yolo run) ask for them in .tak/env/wanted/<your unit>.json and end your turn")


# ---------------------------------------------------------------- the check
def verify(ws: Workspace, side: str) -> dict:
    """Check the recipe-writer's answer by running it; freeze it when it passes. While units' reports have the
    recipe open again (tak/run/recipewrong.py), the answer is that batch's (its own receipt), and a pass is
    frozen over the old recipe with a line of history. So is a pass while the lead writes the code (tak/phases/measure/
    lead.py: the recipe is its own to change); its answer has a receipt of its own too, so that one that fails says
    nothing against the recipe in use."""
    batch = recipewrong.current_batch(ws, side) if side in recipewrong.SIDES else None
    led = not batch and recipe.load(ws, side) is not None and team.lead_dispatch(ws) is not None
    unit = recipewrong.batch_uid(side, batch) if batch else uid(side) + (".lead" if led else "")
    probs: list = []
    try:
        rec = read(ws, side)
    except Exception as e:  # noqa: BLE001
        _fail(probs, ws, "recipe.shape", side, str(e))
        return ws.write_receipt("analyze", unit, False, {"errors": probs})
    raw, rec = rec, recipe.resolved(ws, side, draft=True)     # every command run below: {recipe} filled
    for why in recipe.unknown_places(side, raw):
        _fail(probs, ws, "recipe.placeholder", side, why)
    for why in readers.unknown(side, raw) + readers.missing(side, raw):
        _fail(probs, ws, "recipe.reader", side, why)
    _tools(ws, side, rec, probs)
    out = (_target if side == "target" else _source)(ws, rec, probs)
    ok = not probs
    if ok and not getattr(ws, "dry", False):             # `tak lint` writes nothing
        old = recipe.load(ws, side)
        _freeze(ws, side)
        rmtree(check_dir(ws, side), ignore_errors=True)
        if batch or led:
            recipewrong.note_change(ws, side, old, raw, batch)
    h = json_sha(raw, 12)
    return ws.write_receipt("analyze", unit, ok, {"errors": probs, "ran": out, "hash": h,
                                                  **({"frozen": str(recipe.path(ws, side))} if ok else {})})


def _freeze(ws: Workspace, side: str) -> None:
    """The answer becomes the run's recipe (recipe.freeze), and the target's commands are known now: the measures
    they leave out say so (tak/testing/unmeasured.py)."""
    recipe.freeze(ws, side)
    if side == "target":
        unmeasured.note(ws)


def accept(ws: Workspace, side: str) -> None:
    """Out of tries, an answer the run can read is taken as it is (trust.settle): frozen with its check failing."""
    read(ws, side)
    _freeze(ws, side)
