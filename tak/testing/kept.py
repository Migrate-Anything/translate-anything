"""Kept test suites: the source's own tests, run as they are against the target build (analyze strategy keep/both).

The format of .tak/kept/<suite>/config.json and target.json is SCHEMA below (`tak schema kept`): the text for the
agent that writes them. For who changes this code: `normalize` is tak/testing/normalize.py, the stand-in
tak/testing/standin.py; the cases of the test files `target_build` leaves out are NOT_BUILT.
"""

from __future__ import annotations

import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tak.core import checks, logs, octets
from tak.core.util import (
    TakError,
    json_sha,
    now,
    read_json,
    read_object,
    rmtree,
    write_json,
)
from tak.run import env as runenv
from tak.run import sandbox
from tak.run.ws import Workspace
from tak.source.analyze import keptbook
from tak.testing import answers, keptskip, leftout, normalize, standin
from tak.testing.recheck import NO_ANSWER

# The format, as the agent that writes these files reads it: `tak schema <name>` prints this text (tak/testing/schemas.py).
# It names no file and no function of the kit. It is one of the words an agent reads: a change to it is measured
# first (the step run again 5 times, before and after). Notes for who changes the code are in the module docstring.
SCHEMA = r"""Kept test suites: the source's own tests, run as they are against the target build (analyze strategy keep/both).

The analyst names each such suite and the commands it needs (`runner`). The suite has two halves: the source half (how to build and run it on the old code) is written once, at the
repo level, right after the analysis (the repo-tests step, every repo); the target half (how to build it against the
new code) where it runs: a repo of one module in its tests phase, a module's mixed build (integrate.json), the final
wire. One harness-builder unit per suite (`kept.<suite>`) writes the source half, .tak/kept/<suite>/config.json:
  {"suite": "tests/",                          # the suite's path, as in the analysis
   "needs": ["cc", "sh"],                      # commands the suite needs (checked on PATH)
   "source_build": "make -C tests",            # runs in a fresh copy of the source (.tak/kept/<suite>/source)
   "programs": ["calc"],                       # the files of the built copy the target replaces: the program
                                               #   under test ([] when the cases run test programs built from the
                                               #   old tests against the library)
   "cases": [{"id": "reader", "cmd": "./t reader", "check": "exit"},
             {"id": "parse-a", "cmd": "./run-parser examples/a.yaml", "check": "same", "stdin": null,
              "timeout": 60, "normalize": [["0x[0-9a-f]+", "0xADDR"]], "files": ["tests/run-parser.c"]}],
                                               # stdin: text, or bytes as {"b64": ...} / {"hex": ...}
   "expand": [{"glob": "examples/*.yaml", "id": "parse:{stem}", "cmd": "./run-parser {path}", "check": "same"}],
   "split": [{"id": "tcl", "cmd": "tclsh test/all.test", "regex": "^(?P<status>ok|FAILED) (?P<id>\S+)",
              "pass": "ok"}]}
  check `exit`: the case passes when its command exits 0 (it must on the source); check `same`: stdout and exit
  code equal the source's (after `normalize`: [regex, replacement, why]; `"stderr": true`:
  stderr too). A command runs with `sh -c` in its side's copy, env TAK_SIDE = source|target and TAK_SUITE_DIR = the
  suite's folder (.tak/kept/<suite>/): a file an agent writes for the suite (a runner script, a wrapper) lives
  there, and a command reaches it as "$TAK_SUITE_DIR/<file>", never by a path out of its copy (`..`): tak builds each
  side in a fresh copy whose place changes (a test round, a fixer's check, the final wire), and
  `tak verify kept` builds in a folder that holds nothing else, so such a path fails there. The baseline also runs
  every case with each of `programs` replaced by a stand-in that does nothing: a case that
  still passes is weak, and so is a `same` case whose `normalize` rules erase the source's output; the suite goes
  back to its harness-builder, and after its tries weak cases are left out.
  `expand`: one case per file the glob matches in the source ({path}, {name}, {stem}); its "files" may use them too,
  and default to ["{path}"] (the case's own file: a failure is routed, and the case mapped to a module, by it).
  `split`: one command, many cases: each output line that matches `regex` is the case `<id>:<the id group>`,
  passed when the status group equals `pass`. `files`: the source test files a case runs (for routing a failure;
  each one must be a file of the source).
  The baseline runs every case twice on the source. A case that fails (`exit`), whose two runs differ in what its
  check compares, or that did not run (exit 126/127, a timeout, no case in a split command's output) is unsettled:
  each one is saved whole (`tak show source:<suite>:<case>`), and the harness-builder makes it pass or answers it in
   "cannot_run": [{"cases": ["net-get"] | "match": "net-.*",     # case ids, or a regex every id of them matches
                   "kind": "fails_on_source" | "needs" | "changes_each_run", "needs": "network",
                   "sign": "Network is unreachable",           # in the saved output of every case of the entry
                   "evidence": ["cmd:<log id>:3-4"], "why": "the tests download their inputs"}]
  "skipped": "^SKIP " (a regex, multi-line): how the suite's runner says it skipped a test while it exits as a pass
  (a test that needs what the build left out); a case whose output matches it did not run, and is answered too.
  Only a case that cannot run here at all is left out, never a hard one; a case that passed twice is always kept.
  A case of the last baseline whose build (source_build, needs, programs) and definition did not change is not run
  again.
A repo of one module: unit `kept.<suite>.target` (tests phase) writes the target half, .tak/kept/<suite>/target.json:
  {"target_prebuild": "<the target's build command>", # runs in target/ (under the build lock); "" when not needed
   "target_build": "cc -Iinclude -o t tests/t.c $TAK_TARGET_DIR/<the library>",
   "not_built": [{"cases": [ids] | "match": "<regex>", "files": ["tests/Hidden.cs"], "why": "..."}]}
                                               # optional: the cases of the test files target_build leaves out
                                               # (they use what the old code hides): counted as not passed when
                                               # they do not run, sent to no fixer
                                               # runs in another fresh copy of the source (.tak/kept/<suite>/target),
                                               # env TAK_TARGET (the target repo), TAK_TARGET_DIR (its build dir),
                                               # TAK_SUITE_DIR (the suite's folder, above)
.tak/kept/<suite>/baseline.json   tak: the source's outputs (every case twice): "cases" (the answers), "excluded"
                                  (unsettled ones with their "state" and log, "left_out" once answered; weak ones)
.tak/kept/results_<n>.json        tak: test round n on the target side
"""

TARGET_KEYS = ("target_prebuild", "target_build")
CHECKS = ("exit", "same")
VERIFY_CASES = 5           # cases the unit's verify step runs (the baseline job runs all): a budget, not calibrated
# What a case did on the source, from its two runs (facts, no judgment): `pass` (the answer), `fails` (an `exit` case
# that exits non-zero), `flaky` (the two runs differ in what the check compares), `did_not_run` (the command could not
# run: answers.no_run, a case runs in sh, plus no case in a split command's output; one run of two is `flaky`),
# `skipped` (it exits as a pass, but its output matches the config's `skipped`: the suite's runner says it skipped the
# test). The last four are unsettled: the harness-builder answers each one (`cannot_run`, tak/testing/answers.py).
NO_RUN_TOO = ("no_cases", "missing")     # a split command that printed no case; a target program that is not there
UNSETTLED = answers.UNSETTLED


OWNED = ("baseline.json", "source", "target")   # tak's entries of a suite's folder (tak/core/owned.py)


def measure_files(ws: Workspace, s: dict) -> list[Path]:
    """Every file of the suite's folder an agent wrote: its cases (config.json, unit
    kept.<suite>), its bridge (target.json, unit kept.<suite>.target) and the helper files they use; not what tak
    writes there (OWNED: the answers, the two built copies)."""
    d = keptbook.suite_dir(ws, s)
    out: list[Path] = []
    for p in sorted(d.iterdir()) if d.is_dir() else []:
        if p.name in OWNED:
            continue
        out += [p] if p.is_file() else sorted(x for x in p.rglob("*") if x.is_file()) if p.is_dir() else []
    return out


def full_config(ws: Workspace, s: dict) -> dict:
    """The suite's config with its target half (target.json) when it has one. Each half is one object to every
    reader: another value is NotJson, which fails the receipt of the check that reads it."""
    return read_object(keptbook.config_path(ws, s)) | read_object(keptbook.target_path(ws, s), default={})


# ---------------------------------------------------------------- running
def elsewhere(ws: Workspace, s: dict) -> Path:
    """Where `tak verify kept` builds a suite's copy: a folder that holds nothing but that copy, so a command that
    reaches out of its copy (`../helper`) fails there as it does in a fixer's check (removed after)."""
    return ws.top.tak / "tests" / "elsewhere" / keptbook.sid(s)


def cases(cfg: dict, root: Path) -> list[dict]:
    """The config's cases with `expand` resolved against the source (split commands stay one entry each)."""
    out = [dict(c) for c in cfg.get("cases") or []]
    for e in cfg.get("expand") or []:
        for p in sorted(root.glob(e.get("glob", ""))):
            rel = str(p.relative_to(root))
            fill = {"path": rel, "name": p.name, "stem": p.stem}
            c = {k: v for k, v in e.items() if k not in ("glob", "id", "cmd", "files")}
            files = [str(f).format(**fill) for f in e.get("files") or ["{path}"]]    # the file it runs, by default
            out.append({**c, "id": e["id"].format(**fill), "cmd": e["cmd"].format(**fill), "files": files})
    for s in cfg.get("split") or []:
        out.append({**s, "check": "split"})
    return out


def run_entry(c: dict, cwd: Path, env: dict, ends: dict | None = None) -> dict[str, dict]:
    """One case (a split command gives many): case id -> {stdout, exit_code}. `ends`: a split command's own end
    (exit code, whole stdout and stderr) is put there under its id, for kepttarget.run_on to tell the cases it did not
    run."""
    try:
        stdin = octets.unpack(c.get("stdin"))
    except ValueError as e:
        return {c["id"]: {"stdout": "", "exit_code": "exec_error", "stderr": f"stdin: {e}"}}
    r = sandbox.sh(c["cmd"], cwd, env, timeout=c.get("timeout", 60), stdin=stdin, reap=True)
    if ends is not None and c["check"] == "split":
        ends[c["id"]] = {"cmd": c["cmd"], "exit_code": r["exit_code"], "stdout": r["stdout"], "stderr": r["stderr"]}
    if c["check"] != "split":
        rules = c.get("normalize")
        gone = normalize.erased(r, rules, ["stdout", *(["stderr"] if c.get("stderr") else [])]) \
            if c["check"] == "same" else []
        return {c["id"]: {"stdout": normalize.apply(r["stdout"], rules), "exit_code": r["exit_code"], "stderr": r["stderr"],
                          **({"stderr_n": normalize.apply(r["stderr"], rules)} if c.get("stderr") else {}),
                          **({"erased": gone} if gone else {})}}
    rx, out = re.compile(c["regex"], re.MULTILINE), {}
    for m in rx.finditer(r["stdout"] + "\n" + r["stderr"]):
        out[f"{c['id']}:{m.group('id')}"] = {"stdout": m.group(0), "exit_code": 0 if m.group("status") == c.get(
            "pass", "ok") else 1, "stderr": ""}
    if not out:
        out[c["id"]] = {"stdout": r["stdout"][-1500:], "exit_code": r["exit_code"] or "no_cases",
                        "stderr": r["stderr"]}
    return out


def _seen(check: str, r: dict | None) -> tuple | None:
    """What a check compares of a run: `exit` the exit code only (a runner that prints its time taken is not
    flaky), `same` the stdout and exit code (stderr never)."""
    if r is None:
        return None
    return (r["exit_code"],) if check == "exit" else (r["stdout"], r["exit_code"], r.get("stderr_n"))


def run_all(ws: Workspace, cs: list[dict], cwd: Path, env: dict,
            envs: list[dict] | None = None, ends: dict | None = None) -> list[dict[str, dict]]:
    """The cases, `jobs` at a time; the
    results in the cases' order. A test that cannot run beside others shows up as flaky in the baseline.
    `envs`: one env per case instead of `env`; `ends`: each split command's own end (run_entry)."""
    return list(run_each(ws, cs, cwd, env, envs, ends))


def run_each(ws: Workspace, cs: list[dict], cwd: Path, env: dict,
             envs: list[dict] | None = None, ends: dict | None = None):
    """`run_all`, each result given as soon as it and the ones before it are in: a caller that writes what it
    learns as it goes (tak/testing/recheck.py) keeps it when it is stopped."""
    envs = envs or [env] * len(cs)
    if len(cs) < 2 or sandbox.jobs(ws) == 1:
        for c, e in zip(cs, envs, strict=True):
            yield run_entry(c, cwd, e, ends)
        return
    with ThreadPoolExecutor(max_workers=sandbox.jobs(ws)) as pool:
        yield from pool.map(lambda ce: run_entry(ce[0], cwd, ce[1], ends), zip(cs, envs, strict=True))


def passes(check: str, src: dict, tgt: dict) -> bool:
    if check == "same":
        return (src["stdout"] == tgt["stdout"] and src["exit_code"] == tgt["exit_code"]
                and src.get("stderr_n") == tgt.get("stderr_n"))
    return tgt["exit_code"] == 0


def _build_source(ws: Workspace, where: Path, cfg: dict, sdir: Path | None = None) -> tuple[Path, dict]:
    copy = sandbox.copy(ws, where / "source")
    r = sandbox.sh(cfg["source_build"], copy, sandbox.env(ws, "source", sdir)) if cfg.get("source_build") else {"exit_code": 0}
    return copy, r


def _build_log(ws: Workspace, label: str, cfg: dict, b: dict) -> str:
    """A failed source_build: its excerpt, the whole output saved (`tak show source_build:<suite>`)."""
    text = b.get("stderr", "") + b.get("stdout", "")
    return logs.excerpt(text, 1500, logs.save(ws, "baseline", f"source_build:{label}", cmd=cfg.get("source_build"),
                                              exit=b.get("exit_code"), stdout=b.get("stdout", ""),
                                              stderr=b.get("stderr", "")), ws)


def _sha(obj) -> str:
    return json_sha(obj, 16, default=str)


def build_sha(cfg: dict) -> str:
    """What every case of a baseline depends on: how the source copy is built, which files the stand-ins replace and
    how the runner says it skipped a test (and how tak normalizes: the outputs are stored after it)."""
    return _sha({**{k: cfg.get(k) for k in ("source_build", "needs", "programs", "skipped")},
                 "normalize": normalize.VERSION,         # the outputs are stored normalized
                 "skip_scan": 1})                        # and hold the skip-like lines of passing cases


def case_sha(c: dict) -> str:
    """One case of the config as it runs (an `expand` case filled in; a split command once for all its cases)."""
    return _sha(c)


def answer_sha(check: str, r: dict) -> str:
    """A recorded answer as its check sees it (`_seen`): what a failure carries of the answer it was held to
    (tak/testing/recheck.py)."""
    return _sha(_seen(check, r))


def _reusable(prior: dict | None, bsha: str) -> dict[str, dict]:
    """The records of an earlier baseline that a run of the same build can use again, by the config's case id:
    {case id: {"sha", "keep": {id: record}, "excluded": [records]}} (a baseline of an older tak has no sha: none)."""
    if not prior or prior.get("build_sha") != bsha:
        return {}
    out: dict[str, dict] = {}
    for i, r in (prior.get("cases") or {}).items():
        if r.get("sha"):
            out.setdefault(r.get("case", i), {"sha": r["sha"], "keep": {}, "excluded": []})["keep"][i] = r
    for e in prior.get("excluded") or []:
        if e.get("sha"):
            e = {k: v for k, v in e.items() if k != "left_out"}     # the answer is read again from the config
            out.setdefault(e.get("case", e["id"]), {"sha": e["sha"], "keep": {}, "excluded": []})["excluded"].append(e)
    return out


def _same(old: dict[str, dict], c: dict) -> bool:
    return old.get(c["id"], {}).get("sha") == case_sha(c)


WHY = {"fails": "fails on the source (exit {e})",
       "flaky": "flaky on the source (the two runs differ in what its check compares)",
       "did_not_run": "did not run on the source (exit {e}: a command not found or not executable, a timeout, or no "
                      "case in its output)",
       "skipped": "skipped on the source (it exits {e}, but its output matches \"skipped\": the runner did not run "
                  "the test)"}


def _unsettled(ws: Workspace, name: str, unit: str | None, c: dict, i: str, state: str, o: dict, o2: dict | None,
               sha: str) -> dict:
    """The record of a case that did not pass on the source, its two runs saved whole for the agent who answers it."""
    rec = answers.unsettled(ws, "baseline", answers.log_key(name, i), state, o, o2, cmd=c["cmd"], unit=unit)
    why = WHY[state].format(e=o["exit_code"])
    return {"id": i, "case": c["id"], "sha": sha, **rec,
            "why": why + (f"; both runs: {logs.ref(ws, rec['log'])}" if rec.get("log") else "")}


def source_runs(ws: Workspace, where: Path, cfg: dict, limit: int | None = None, prior: dict | None = None,
                name: str = "", unit: str | None = None, sdir: Path | None = None) -> tuple[dict, list[dict], dict]:
    """Build a source copy in `where` and run the cases twice, then once with each stand-in in place of `programs`:
    (stable passing outputs by case id, the cases that are not (an unsettled one has "state", a weak one "weak": the
    stand-in it passed with), build). A case of `prior` (an earlier baseline.json) whose build and definition are the
    same is not run again: its records are used as they are (nothing is built when no case is new). `sdir`: the
    suite's folder ($TAK_SUITE_DIR)."""
    bsha = build_sha(cfg)
    old = _reusable(prior, bsha)
    listed = cases(cfg, ws.source)[:limit]
    b: dict = {"exit_code": 0}
    copy = where / "source"
    if not listed or not all(_same(old, c) for c in listed):
        copy, b = _build_source(ws, where, cfg, sdir)
        if b["exit_code"] == 0 and (gone := standin.missing(copy, cfg.get("programs") or [])):
            b = {"exit_code": "no programs", "stdout": "",
                 "stderr": f'"programs" names files source_build did not make (paths in the built copy): {gone}'}
        if b["exit_code"] != 0:
            return {}, [], b
        listed = cases(cfg, copy)[:limit]
    env = sandbox.env(ws, "source", sdir)
    keep, excluded = {}, []
    skip = re.compile(cfg["skipped"], re.MULTILINE) if cfg.get("skipped") else None
    words = keptskip.skip_regex(ws)
    cs = [c for c in listed if not _same(old, c)]
    b["reused"] = len(listed) - len(cs)
    for c in listed:
        if _same(old, c):
            keep |= old[c["id"]]["keep"]
            excluded += old[c["id"]]["excluded"]
    firsts = run_all(ws, cs, copy, env)                  # all once, then all again: a case never runs beside itself
    for c, r1, r2 in zip(cs, firsts, run_all(ws, cs, copy, env), strict=True):
        sha = case_sha(c)
        for i, o in r1.items():
            info = {"check": "exit" if c["check"] == "split" else c["check"], "files": c.get("files", []),
                    "cmd": c["cmd"], "case": c["id"], "sha": sha}
            o2 = r2.get(i)
            state = answers.state_of(o, o2, lambda x, ch=info["check"]: _seen(ch, x), shell=True,
                                     more=NO_RUN_TOO)       # only what the check compares
            if state is None and info["check"] == "exit" and o["exit_code"] != 0:
                state = "fails"
            elif state is None and skip and skip.search(
                    f"{octets.show(o.get('stdout') or '')}\n{octets.show(o.get('stderr') or '')}"):
                state = "skipped"
            elif state is None and o.get("erased"):     # its rules make it pass with any output: weak, as a stand-in
                excluded.append({"id": i, "case": c["id"], "sha": sha, "weak": normalize.ERASED,
                                 "why": "weak: " + normalize.erased_why(o["erased"])})
                continue
            elif state is None:
                keep[i] = {**info, "stdout": o["stdout"], "exit_code": o["exit_code"],
                           **({"stderr_n": o["stderr_n"]} if "stderr_n" in o else {}),
                           **({"skip_lines": sl} if (sl := keptskip.skip_lines(words, c["id"], o)) else {})}
                continue
            excluded.append(_unsettled(ws, name or str(cfg.get("suite", "")), unit, c, i, state, o, o2, sha))
    ran = {c["id"] for c in cs}
    fresh = {i for i, r in keep.items() if r["case"] in ran}
    for i, kind in _weak(ws, cfg, copy, where / "standin", env, cs, {i: keep[i] for i in fresh}).items():
        progs = ", ".join(f"`{x}`" for x in cfg["programs"])
        excluded.append({"id": i, "case": keep[i]["case"], "sha": keep[i]["sha"], "weak": kind,
                         "why": f"weak: passes when {progs} is replaced by {standin.WHAT[kind]}"})
        del keep[i]
    return keep, excluded, b


def _weak(ws: Workspace, cfg: dict, copy: Path, marks_dir: Path, env: dict, cs: list[dict],
          keep: dict) -> dict[str, str]:
    """case id -> the stand-in it passes with, for the cases of `keep` that ran it (each graded by its own check;
    a case that never runs a program of `programs` cannot tell, and is not weak). `marks_dir`: an empty folder of
    this call's, where each run's stand-in leaves its mark."""
    progs, out = cfg.get("programs") or [], {}
    for kind in standin.KINDS:
        live = [c for c in cs if c["check"] == "split" or (c["id"] in keep and c["id"] not in out)]
        if not progs or not live:
            break
        rmtree(marks_dir, ignore_errors=True)
        marks_dir.mkdir(parents=True)
        marks = [marks_dir / str(k) for k in range(len(live))]
        with standin.swap(copy, progs, kind):
            runs = run_all(ws, live, copy, env, envs=[{**env, standin.LOG: str(m)} for m in marks])
        for r, ran in zip(runs, marks, strict=True):
            for i, o in r.items():
                if ran.exists() and i in keep and i not in out and passes(keep[i]["check"], keep[i], o):
                    out[i] = kind
    rmtree(marks_dir, ignore_errors=True)
    return out


# ---------------------------------------------------------------- checks
def schema(ws: Workspace, s: dict, cfg: dict, need_cases: bool = True) -> list[str]:
    """The config's shape. `need_cases`: a mixed build whose module the kept suites' cases reach may have none."""
    probs = []
    if str(cfg.get("suite", "")).rstrip("/") != str(s["path"]).rstrip("/"):
        probs.append(f'"suite" must be "{s["path"]}" (the suite\'s path in the analysis)')
    needs = cfg.get("needs")
    if not isinstance(needs, list) or not all(isinstance(n, str) and n for n in needs):
        probs.append('"needs" must list the commands the suite needs (e.g. ["cc", "sh"])')
    else:
        probs += [f'"needs": `{n}` is not on PATH' for n in runenv.absent(ws, needs)]
    for k in ("source_build", *TARGET_KEYS):
        if not isinstance(cfg.get(k, ""), str):
            probs.append(f'"{k}" must be a shell command (or "")')
    progs = cfg.get("programs")
    if progs is None and s.get("path") != "integrate":
        probs.append('"programs" must list the files of the built copy that the target replaces (the program '
                     "under test, e.g. the interpreter the cases run), or be [] when the cases run test programs "
                     "built from the old tests against the library: tak replaces them by a program that does "
                     "nothing, to check that each case's check fails then")
    elif progs is not None and not isinstance(progs, list):
        probs.append('"programs" must be a list of paths')
    else:
        probs += [f'"programs": {why}' for x in progs or [] if (why := standin.bad_path(x))]
    if s.get("path") != "integrate" and any(k in cfg for k in TARGET_KEYS):
        probs.append(f'leave {" and ".join(TARGET_KEYS)} out: ' + (
            "this repo is split into modules, so the target side is built where it runs (each module's mixed "
            "build, then the final wire), not here" if keptbook.split_repo(ws) else
            f"the target half is written after this one, in {keptbook.target_path(ws, s)} (unit {keptbook.target_uid(s)})"))
    seen = set()
    for c in [*(cfg.get("cases") or []), *(cfg.get("expand") or [])]:
        probs += normalize.rule_problems(c.get("normalize"), f'case {c.get("id")}')
    for i, c in enumerate(cfg.get("cases") or []):
        if not c.get("id") or not c.get("cmd"):
            probs.append(f'cases[{i}]: give "id" and "cmd"')
        if c.get("check") not in CHECKS:
            probs.append(f'cases[{i}] ({c.get("id")}): "check" must be one of {", ".join(CHECKS)}')
        if c.get("id") in seen:
            probs.append(f'cases[{i}]: the id {c.get("id")} is used twice')
        seen.add(c.get("id"))
    for i, e in enumerate(cfg.get("expand") or []):
        if not all(e.get(k) for k in ("glob", "id", "cmd")) or e.get("check") not in CHECKS:
            probs.append(f'expand[{i}]: give "glob", "id", "cmd" and "check" ({", ".join(CHECKS)})')
        elif not list(ws.source.glob(e["glob"])):
            probs.append(f'expand[{i}]: the glob {e["glob"]} matches no file of the source')
    for i, sp in enumerate(cfg.get("split") or []):
        try:
            rx = re.compile(sp.get("regex", ""))
            if not {"id", "status"} <= set(rx.groupindex):
                probs.append(f'split[{i}]: "regex" needs the named groups (?P<id>...) and (?P<status>...)')
        except re.error as e:
            probs.append(f'split[{i}]: "regex" does not compile: {e}')
        if not sp.get("id") or not sp.get("cmd"):
            probs.append(f'split[{i}]: give "id" and "cmd"')
    if cfg.get("skipped") is not None:
        try:
            re.compile(str(cfg["skipped"]), re.MULTILINE)
        except re.error as e:
            probs.append(f'"skipped" does not compile: {e}')
    if not isinstance(cfg.get(keptskip.NOT_A_SKIP, []), list):
        probs.append(f'"{keptskip.NOT_A_SKIP}" must be a list of {{"line", "evidence", "why"}}')
    probs += answers.shape_problems(cfg.get("cannot_run"))      # its entries are checked against the baseline
    if not probs:
        cs = cases(cfg, ws.source)
        if need_cases and not cs:
            probs.append("no cases: give cases, expand or split")
        gone = [(c["id"], f) for c in cs for f in c.get("files") or [] if not (ws.source / str(f)).exists()]
        if gone:
            probs.append(checks.fail(ws, "kept.files", str(s.get("path", "")),
                                     f'{len(gone)} "files" of cases are no file of the source: '
                                     + "; ".join(f"{i}: `{f}`" for i, f in gone[:20])
                                     + " (a case's files are the source test files it runs: a failure is routed, "
                                       "and the case mapped to a module, by them)"))
    return probs


def verify_source(ws: Workspace, s: dict) -> dict:
    """The source half's own check, kept short: the schema, the source build and the first cases (twice), and the
    answers of `cannot_run` for those that do not pass (cases of the last baseline with the same build and definition
    are not run again)."""
    uid = keptbook.uid_of(s)
    p = keptbook.config_path(ws, s)
    if not p.exists():
        return ws.write_receipt("tests", uid, False, {"errors": [f"missing {p}"]})
    cfg = read_object(p)
    probs = schema(ws, s, cfg)
    if not probs:                   # built elsewhere: the baseline builds in suite_dir(ws, s) right after
        odd = elsewhere(ws, s)
        try:
            probs = first_cases(ws, odd, cfg, keptbook.baseline_path(ws, s), s["path"], keptbook.sid(s), uid, sdir=keptbook.suite_dir(ws, s))
        finally:
            sandbox.drop(odd)
    return ws.write_receipt("tests", uid, not probs, {"errors": probs})


def files_note(sdir: Path) -> str:
    return (f"a file you wrote for the suite is in `{sdir}`, and a command reaches it as \"$TAK_SUITE_DIR/<file>\", "
            "never by a path out of its copy such as `../<file>`: each build's copy is in another place")


def _where_note(where: Path, sdir: Path) -> str:
    return f" (tak built it in `{where}`, a fresh copy in a folder that holds nothing else: {files_note(sdir)})"


def first_cases(ws: Workspace, where: Path, cfg: dict, base: Path, label: str, name: str, unit: str,
                last: bool = False, sdir: Path | None = None) -> list[str]:
    """A harness unit's quick check: the source build and the first VERIFY_CASES cases, each one passing, weak, or
    answered by `cannot_run` (only the answers of the cases that ran are checked here; the baseline checks them all).
    `last`: the unit's tries are used up, so a case not answered is left out as `unanswered` (as in the baseline).
    `sdir`: the suite's folder ($TAK_SUITE_DIR)."""
    keep, excluded, b = source_runs(ws, where, cfg, limit=VERIFY_CASES, prior=read_json(base, default={}),
                                    name=name, unit=unit, sdir=sdir)
    if b["exit_code"] != 0:
        return [f"source_build failed (exit {b['exit_code']}): {_build_log(ws, label, cfg, b)}"
                + (_where_note(where / "source", sdir) if sdir is not None else "")]
    probs = answer(ws, cfg, keep, excluded, name, unit=unit, full=False, last=last)
    weak = [e for e in excluded if e.get("weak")]
    return probs + [checks.fail(ws, "kept.normalize", e["id"], f"case {e['id']}: {e['why']}", unit=unit)
                    if e["weak"] == normalize.ERASED else f"case {e['id']}: {e['why']}"
                    for e in weak] + ([standin.HOW] if weak else [])


def baseline(ws: Workspace, suite_id: str) -> dict:
    """Every case twice on the source; the cases that do not pass are answered by the harness-builder
    (`cannot_run`), or, once its tries are used up, left out as unanswered."""
    s = next((x for x in keptbook.suites(ws) if keptbook.sid(x) == suite_id), None)
    if s is None:
        raise TakError(f"no kept suite {suite_id} (suites: {[keptbook.sid(x) for x in keptbook.suites(ws)]})")
    last = answers.out_of_tries(ws, "tests", keptbook.uid_of(s))      # no try left to answer or fix them
    probs, n_keep, n_excl = run_baseline(ws, keptbook.suite_dir(ws, s), read_json(keptbook.config_path(ws, s)), keptbook.baseline_path(ws, s),
                                         s["path"], last=last, name=keptbook.sid(s), unit=keptbook.uid_of(s), sdir=keptbook.suite_dir(ws, s))
    return ws.write_receipt("tests", keptbook.baseline_uid(s), not probs,
                            {"errors": probs, "cases": n_keep, "excluded": n_excl,
                             **receipt_counts(read_json(keptbook.baseline_path(ws, s), default={}))})


def receipt_counts(d: dict) -> dict:
    """What a baseline's receipt says of its cases left out: weak ones, by why they cannot run, how many came from
    the baseline before."""
    ex = d.get("excluded") or []
    left: dict[str, int] = defaultdict(int)
    for e in ex:
        if lo := e.get("left_out"):
            left[answers.kind_of(lo)] += 1
    return {"weak": sum(1 for e in ex if e.get("weak")), **({"left_out": dict(left)} if left else {}),
            "reused": d.get("reused", 0), **({"notes": d["notes"]} if d.get("notes") else {})}


def exclusions(ws: Workspace) -> list[dict]:
    """The cases of the repo's kept suites left out (answered, unanswered, weak), as rows of tak/testing/leftout.py.
    A module's mixed-build cases are its own book (hybrid.exclusions)."""
    if ws.module:
        return []
    return [r for s in keptbook.baselined(ws) for r in leftout.answer_rows(
        (read_json(keptbook.baseline_path(ws, s), default={}) or {}).get("excluded"), "kept", str(s["path"]), keptbook.uid_of(s))]


def run_baseline(ws: Workspace, where: Path, cfg: dict, out: Path, label: str, last: bool = False,
                 name: str | None = None, unit: str | None = None,
                 sdir: Path | None = None) -> tuple[list[str], int, int]:
    """Every case twice on a source copy; the stable passing ones that are not weak are written to `out`. A case
    that does not pass (unsettled) must be fixed or answered in `cannot_run` (tak/testing/kept.py), a weak one made
    strong: the baseline fails, and its unit goes back to its agent, unless `last` (its tries are used up: those
    cases are left out, unanswered, and an answer that does not hold is only noted). There is no share of cases a
    baseline may leave out: a case that can run is kept. (problems, kept, left out)"""
    name = name or label
    keep, excluded, b = source_runs(ws, where, cfg, prior=read_json(out, default={}), name=name, unit=unit, sdir=sdir)
    probs: list[str] = []
    notes: list[str] = []
    weak = [e for e in excluded if e.get("weak")]
    if b["exit_code"] != 0:
        probs.append(f"source_build failed (exit {b['exit_code']}): {_build_log(ws, label, cfg, b)}")
    else:
        (notes if last else probs).extend(answer(ws, cfg, keep, excluded, name, unit=unit, full=True, last=last))
        (notes if last else probs).extend(keptskip.skip_problems(ws, cfg, keep, name, unit=unit))
        if not keep and not weak:
            probs.append("no case passes on the source")
    n = len(keep) + len(excluded)
    if weak and not probs and (not last or not keep):
        probs.append(f"{len(weak)} of {n} cases are weak (the first one {weak[0]['why'][6:]}): "
                     + ", ".join(e["id"] for e in weak[:30]) + (" ..." if len(weak) > 30 else "") + ". "
                     + standin.HOW)
    write_json(out, {"suite": label, "at": now(), "build_sha": build_sha(cfg), "reused": b.get("reused", 0),
                     "cases": keep, "excluded": excluded, **({"notes": notes} if notes else {})})
    return probs, len(keep), len(excluded)


# ---------------------------------------------------------------- answers to the cases that do not pass
def answer_note(ws: Workspace, base: Path) -> str:
    """The brief's part on cases that do not pass on the source: the rules, and the last baseline's unsettled cases
    in draft groups."""
    d = read_json(base, default={}) or {}
    ex = d.get("excluded") or []
    open_ = [e for e in ex if e.get("state") in UNSETTLED and "left_out" not in e]
    out = ("\nCases that do not pass on the source (`cannot_run`). A case that does not pass on the source (it fails, "
           "its two runs differ, it did not run, or its runner skipped it) is either made to pass or answered in "
           "`cannot_run`. " + answers.rules(skipped=True, named=True) + "\n")
    if open_:
        out += (f"\nThe last baseline ({base}) has {len(open_)} such cases not answered yet, in groups (a draft by what "
                "each printed last, or the first line its two runs differ on; split or merge them as the logs say): "
                + answers.drafts_text(ws, open_, groups=30, ids=5) + ". Every one, with its log, is in "
                "\"excluded\" of that file.\n")
    return out


def answer(ws: Workspace, cfg: dict, keep: dict, excluded: list[dict], name: str, unit: str | None = None,
           full: bool = True, last: bool = False) -> list[str]:
    """Check `cannot_run` against what the cases did on the source, and mark the unsettled cases it answers
    ("left_out" in their record): tak/testing/answers.py. `full`: every case ran (the baseline), so an entry that
    names a case that does not exist, or matches none, is wrong too; else (the unit's first cases) only what ran is
    checked. `last`: the unit's tries are used up, so a case not answered is left out as `unanswered`."""
    uns = {e["id"]: e for e in excluded if e.get("state") in UNSETTLED}
    return answers.settle(ws, "kept", [e for e in cfg.get("cannot_run") or [] if isinstance(e, dict)], uns,
                          set(keep) | {e["id"] for e in excluded}, name, unit=unit, full=full, last=last,
                          every='every case: "excluded" of the baseline.json')


# ---------------------------------------------------------------- the old code asked once more (recheck.py)
def _suite_of_key(ws: Workspace, key: str) -> tuple[dict | None, str]:
    """(the suite, the case id) of a `kept:<suite>:<case>` key."""
    rest = key[len("kept:"):]
    every = {keptbook.sid(s): s for s in keptbook.suites(ws)}
    k = max((x for x in every if rest.startswith(x + ":")), key=len, default=None)
    return (every[k], rest[len(k) + 1:]) if k else (None, "")


def source_recheck(ws: Workspace, items: list[dict], seen=None) -> dict[str, dict | None]:
    """The failing cases of `items` run once more on the suite's built source copy (the one the baseline ran in), and
    compared with the recorded answer the way the baseline compares (`_seen`). {key: None | NO_ANSWER | {"why",
    "old", "new"}}; a suite with no built copy is not asked (None: the item goes on to a fixer), a
    case that did not run now (or did not come out of its command's output) gives no answer. `seen(key, verdict)` as
    each is known (a split command gives all its cases at once)."""
    out: dict[str, dict | None] = {it["key"]: None for it in items}
    by: dict[str, list[tuple[str, str, dict]]] = defaultdict(list)
    for it in items:
        s, i = _suite_of_key(ws, it["key"])
        if s is not None and it.get("kind") == "kept":
            by[keptbook.sid(s)].append((it["key"], i, s))
    for rows in by.values():
        s = rows[0][2]
        copy = keptbook.suite_dir(ws, s) / "source"
        base = read_json(keptbook.baseline_path(ws, s), default={}).get("cases", {})
        if not copy.exists():
            continue
        cfg = full_config(ws, s)
        byid = {c["id"]: c for c in cases(cfg, copy)}
        want = {base[i]["case"]: byid[base[i]["case"]] for _, i, _s in rows
                if i in base and base[i].get("case") in byid}
        cs = list(want.values())
        got: dict[str, dict] = {}

        def judge(key: str, i: str, base=base, got=got) -> None:
            rec, new = base.get(i), got.get(i)
            if rec is None:
                return
            if answers.no_run(new, shell=True, more=NO_RUN_TOO):
                out[key] = NO_ANSWER
            elif _seen(rec["check"], rec) != _seen(rec["check"], new):
                out[key] = {"why": f"the source gave another answer when asked again: exit {rec['exit_code']} -> "
                                   f"{new['exit_code']}" + ("" if rec["check"] == "exit" else ", its output differs"),
                            "old": rec, "new": new}
            if seen:
                seen(key, out[key])
        left = {key: i for key, i, _s in rows}
        for r in run_each(ws, cs, copy, sandbox.env(ws, "source", keptbook.suite_dir(ws, s))):
            got |= r
            for key in [k for k, i in left.items() if i in r]:
                judge(key, left.pop(key))
        for key, i in left.items():     # the cases no command gave out: no answer
            judge(key, i)
    return out
