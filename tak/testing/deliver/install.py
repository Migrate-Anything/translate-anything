"""Running a build in a clean copy: its install tree, its installed text files, the build system's own checks; and the
source's build kept as the baseline."""

from __future__ import annotations

import difflib
import hashlib
import os
import shlex
from pathlib import Path

from tak.core import logs
from tak.core.util import (
    rmtree,
    slug,
    write_json,
)
from tak.profiles.cards import build_system_names, load_build_system
from tak.run import sandbox
from tak.run.delivercontract import (
    TREE_SHOWN,
    _base,
    _files,
    _ignored,
    _rel,
    baseline_path,
    contract,
    ddir,
    texts_dir,
)
from tak.run.ws import Workspace
from tak.testing.deliver.commands import _digest, commands_of
from tak.testing.deliver.libraries import (
    library_exports,
    library_imports,
    library_loads,
    library_needs,
)


def _copy(ws: Workspace, src: Path, dest: Path, ignore: list[str], gone=None) -> Path:
    """A fresh writable copy of src with .git and the ignored paths left out, and the paths `gone` (path from src ->
    bool) says."""

    def drop(d, names):
        rel = Path(d).relative_to(src)
        rs = {n: _rel(rel, n) for n in names}
        return {n for n, r in rs.items() if n == ".git" or _ignored(r, ignore) or gone is not None and gone(r)}
    return sandbox.copy(ws, dest, src=src, ignore=drop)


def install_tree(prefix: Path) -> dict[str, str]:
    """What an install made: path -> file | exec | link:<target> (folders are implied by their files)."""
    out = {}
    for f in _files(prefix, []):
        p = prefix / f
        if p.is_symlink():
            out[f] = f"link:{os.readlink(p)}"
        elif p.is_file():
            out[f] = "exec" if os.access(p, os.X_OK) else "file"
    return out


SOURCE_BUILD = "the source's build"


def tree_problems(want: dict[str, str], have: dict[str, str], whose: str = SOURCE_BUILD,
                  why: dict[str, str] | None = None, where: str = "") -> tuple[list[str], list[str]]:
    """`whose` names the measure: the source's build, or the contract's install list (a build the source lacks).
    Against the source's build, a path missing, more or of another kind passes with the deliverer's reason (`why`,
    deliver_notes.json, keyed by the install path, written to `where`), as an installed text file's content does: a
    JS -> TS delivery installs `.d.ts` files the source's build never had. The contract's list is the user's word: no
    reason passes it. -> (problems, the paths that differ with a reason)."""
    why = (why or {}) if whose == SOURCE_BUILD else {}
    miss = sorted(set(want) - set(have))
    extra = sorted(set(have) - set(want))
    diff = sorted(f for f in set(want) & set(have) if want[f] != have[f])
    given = sorted(f for f in (*miss, *extra, *diff) if f in why)
    miss, extra, diff = ([f for f in x if f not in why] for x in (miss, extra, diff))
    out = []
    if miss:
        out.append(f"{len(miss)} installed paths of {whose} are missing: {miss[:TREE_SHOWN]}")
    if extra:
        out.append(f"{len(extra)} installed paths {whose} does not "
                   f"{'install' if whose == SOURCE_BUILD else 'have'}: {extra[:TREE_SHOWN]}")
    out += [f"{f}: {whose} installs it as {want[f]}, this one as {have[f]}" if whose == SOURCE_BUILD else
            f"{f}: {whose} has it as {want[f]}, this build installs it as {have[f]}" for f in diff[:TREE_SHOWN]]
    if out and whose == SOURCE_BUILD:
        out[-1] += ("\nInstall the paths the source's build installs, as it does, or, if a difference is right, give "
                    "the reason " + (f"in {where} " if where else "") + "as {\"<install path>\": \"<why>\"}")
    return out, given


def whose_tree(b: dict) -> str:
    return SOURCE_BUILD if b.get("source", True) else "the contract's `install` list"


# ---------------------------------------------------------------- the content of installed text files
def install_texts(prefix: Path, work: Path) -> dict[str, list[str]]:
    """Each text file an install made (a file, not a link, with no NUL byte: any language, any build) -> its lines
    as compared: the install folder and the build folder written as {prefix} and {build} (a build writes its own
    folders into what it installs), blank lines and spaces at line ends left out (an empty line more says
    nothing). The order of the lines stays: in a script or a build system's package file it is meaning."""
    subs = sorted({(v, r) for p, r in ((prefix, "{prefix}"), (work, "{build}")) for v in (str(p), os.path.realpath(p))},
                  key=lambda x: -len(x[0]))
    out = {}
    for f in _files(prefix, []):
        p = prefix / f
        if p.is_symlink() or not p.is_file():
            continue
        b = p.read_bytes()
        if b"\0" in b:
            continue
        t = b.decode("utf-8", "replace")
        for s, r in subs:
            t = t.replace(s, r)
        out[f] = [x.rstrip() for x in t.splitlines() if x.strip()]
    return out


def _sha(lines: list[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def text_problems(base: Path, want: dict[str, str], unstable: list[str], have: dict[str, list[str]],
                  why: dict[str, str], where: str = "", log: Path | None = None) -> tuple[list[str], dict]:
    """A text file the source's build installs has the same content once delivered (install_texts): a build
    system's package file, a generated header, a `-config` script say how to use what is installed, and a
    delivery that installs the right names with the wrong content (a static build's package file saying SHARED)
    breaks the programs that read them. Not judged: a file one side installs as binary, a file the source's own
    build installs with other content from another folder (`unstable`), a file with the deliverer's reason (`why`).
    -> (problems, {same, differ, reason, unstable}); the whole diff goes to `log`."""
    same, differ, given, full = [], [], [], []
    for f in sorted(set(want) & set(have)):
        if f in unstable:
            continue
        if _sha(have[f]) == want[f]:
            same.append(f)
            continue
        (given if f in why else differ).append(f)
        old = (base / f).read_text().splitlines() if (base / f).is_file() else []
        full += list(difflib.unified_diff(old, have[f], f"source: {f}", f"delivered: {f}", lineterm="", n=1))
    if log is not None:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("\n".join(full) + "\n" if full else "")
    probs = []
    for f in differ[:TREE_SHOWN]:
        old = (base / f).read_text().splitlines() if (base / f).is_file() else []
        d = list(difflib.unified_diff(old, have[f], lineterm="", n=1))[2:14]
        probs.append(f"{f}: its content is not the source's (the install and build folders, blank lines and spaces "
                     "at line ends aside):\n" + "\n".join(d)
                     + "\nInstall the same content as the source's build, or, if the difference is right, give the "
                     + (f"reason in {where} as {{\"{f}\": \"<why>\"}}" if where else "reason")
                     + (f" (whole diff: {log})" if log is not None else ""))
    if len(differ) > TREE_SHOWN:
        probs.append(f"{len(differ) - TREE_SHOWN} more installed text files differ: {differ[TREE_SHOWN:][:TREE_SHOWN]}")
    return probs, {"same": len(same), "differ": differ, "reason": given,
                   "unstable": sorted(set(unstable) & set(want) & set(have))}


# ---------------------------------------------------------------- the build system's own checks
def build_folders(work: Path) -> list[tuple]:
    """(build system, folder) for each build folder a build left in its copy: a folder holding one of the `detect`
    files of a profile of profiles/builds/ (what the build really used, however the commands call it). One folder
    can be two systems' (a generated Makefile is make's too)."""
    systems = [load_build_system(n) for n in build_system_names()]
    out = []
    for dp, dns, fns in os.walk(work):
        dns[:] = sorted(d for d in dns if d != ".git")
        out += [(s, Path(dp)) for s in systems
                if any(d in fns if "/" not in d else (Path(dp) / d).is_file() for d in s.detect)]
    return out


def build_findings(work: Path, env: dict, timeout: int) -> tuple[dict[str, list[str]], dict[str, list[str]], list[str]]:
    """Each check of each build system found in the copy, run on each of its build folders: ({"<system>/<check>":
    [findings]}, {system: [its folders]}, errors). A finding is `<folder in the copy>: <line>`, the copy's path written
    as {build}, so the source's build and the delivered one compare. A check that fails to run is an error, never a
    pass."""
    out: dict[str, list[str]] = {}
    systems: dict[str, list[str]] = {}
    errs = []
    subs = sorted({str(work), os.path.realpath(work)}, key=len, reverse=True)
    for sysm, folder in build_folders(work):
        rel = folder.relative_to(work).as_posix()
        systems.setdefault(sysm.name, []).append(rel)
        for ch in sysm.checks:
            cmd = ch.command.replace("{dir}", shlex.quote(str(sysm.dir.resolve()))) \
                .replace("{folder}", shlex.quote(str(folder.resolve())))           # the command runs in the copy
            r = sandbox.sh(cmd, work, env, timeout=timeout)
            key = f"{sysm.name}/{ch.name}"
            if r["exit_code"] != 0:
                errs.append(f"the {key} check of the build system's profile ({sysm.dir}) failed on {rel} "
                            f"(exit {r['exit_code']}): `{cmd}`: "
                            f"{logs.excerpt(r['stderr'] or r['stdout'], 1000)}")
                continue
            lines = out.setdefault(key, [])
            for x in r["stdout"].splitlines():
                if x.strip():
                    for w in subs:
                        x = x.replace(w, "{build}")
                    lines.append(f"{rel}: {x.strip()}")
    return {k: sorted(set(v)) for k, v in out.items()}, systems, errs


def findings_problems(want: dict[str, list[str]], have: dict[str, list[str]], why: dict[str, str] | None = None
                      ) -> list[str]:
    """A finding of a build system's check the delivered build has and the source's does not (what the source's
    own build already does is not the delivery's to fix). Advice (deliver.findings): the card's check is a rule of
    the kit; the deliverer's reason ({"<system>/<check>": "<why>"} in deliver_notes.json) goes with it."""
    out = []
    for key in sorted(have):
        new = sorted(set(have[key]) - set(want.get(key) or []))
        if not new:
            continue
        name, _, check = key.partition("/")
        ch = next((c for c in load_build_system(name).checks if c.name == check), None)
        out.append(f"{len(new)} findings of the {name} build's `{check}` check the source's build does not have"
                   + (f" ({ch.what})" if ch and ch.what else "") + f": {new[:TREE_SHOWN]}"
                   + (f". Fix: {ch.fix}" if ch and ch.fix else "")
                   + (f". The deliverer's reason: {(why or {})[key]}" if (why or {}).get(key) else ""))
    return out


# ---------------------------------------------------------------- running a build
def _env(c: dict, prefix: Path) -> dict:
    return {**os.environ, **c["env"], "TAK_PREFIX": str(prefix)}


def _run_logged(fh, cmd: str, work: Path, prefix: Path, env: dict, timeout: int) -> tuple[str, dict, str]:
    """Run one command in `work` ({prefix} filled in) and write it to the open log `fh` as `$ cmd`, its output and
    `# exit <code>`: (the command run, the result, its output)."""
    run_cmd = cmd.replace("{prefix}", str(prefix))
    r = sandbox.sh(run_cmd, work, env, timeout=timeout)
    out = r["stdout"] + r["stderr"]
    fh.write(f"$ {run_cmd}\n{out}\n# exit {r['exit_code']}\n")
    return run_cmd, r, out


def run_cmds(c: dict, b: dict, work: Path, prefix: Path, log: Path, keep_going: bool = False,
             upto: tuple[str, int] | None = None) -> tuple[list[dict], list[str], bool]:
    """Run one build's commands, then its checks, in `work`, with a fresh `prefix`; the whole output to `log`.
    Returns (runs, errors, built): runs is one {kind, i, cmd, exit, out} per command run (`cmd` as written, with
    {prefix}; `out` its whole output). Without `keep_going` the first failing command stops the build and the checks
    do not run; with it every command and every check runs (a check may still tell something after a command
    failed: the delivery's own checks name a forbidden import or a missing name of the API whatever the install
    did), and a run after a failed command says so (`after_fail`). `upto` (kind, i): only what that run needs, the
    commands up to it (or all of them, for a check) and it."""
    if prefix.exists():
        rmtree(prefix)
    prefix.mkdir(parents=True)
    log.parent.mkdir(parents=True, exist_ok=True)
    env = _env(c, prefix)
    runs: list[dict] = []
    errs: list[str] = []
    built, failed = True, False
    with open(log, "w") as fh:
        for kind, cmds in (("command", b["commands"]), ("check", b["checks"])):
            for i, cmd in enumerate(cmds):
                if upto and (kind == "command" and upto[0] == "command" and i > upto[1]
                             or kind == "check" and (upto[0] != "check" or i != upto[1])):
                    continue
                run_cmd, r, out = _run_logged(fh, cmd, work, prefix, env, c["timeout"])
                runs.append({"kind": kind, "i": i, "cmd": cmd, "exit": r["exit_code"], "out": out,
                             **({"after_fail": True} if failed else {})})
                if r["exit_code"] != 0:
                    errs.append(f"build `{b['name']}`: {kind} `{run_cmd}` failed (exit {r['exit_code']}); log {log}; "
                                f"its output:\n{logs.excerpt(out, 2000, where=str(log))}")
                    failed = True
                    if kind == "command":
                        built = False
                        if not keep_going:
                            break
            if not built and not keep_going:
                break
    return runs, errs, built


def _side_paths(ws: Workspace, side: str, name: str, log: str = ".log") -> tuple[Path, Path, Path]:
    """Where a build of one side (`source`, `source-again`, `delivered`) runs: (its clean copy, its install folder,
    its log: `log` is the ending, `.checks.log` for the deliverer's checks, `.texts.diff` for the text files)."""
    n = f"{side}-{slug(name)}"
    return ddir(ws) / "work" / n, ddir(ws) / "prefix" / n, ddir(ws) / "logs" / f"{n}{log}"


def run_build(ws: Workspace, c: dict, b: dict, side: str, tree: Path, card_checks: bool = True,
              keep_going: bool = False) -> dict:
    """Build one configuration in a clean copy of `tree`, install it into a fresh prefix, run its checks.
    {ok, built, errors, tree, log, runs}: the first failing command stops the build (built: false, no check runs),
    else every check runs; with `keep_going` every command and check runs (run_cmds). `b["commands"]` are the ones to run
    (commands_of). A build system card's check that fails to run is no error of the build (`finding_errors`: a
    hint's)."""
    work, prefix, log = _side_paths(ws, side, b["name"])
    work = _copy(ws, tree, work, c["ignore"])
    env = _env(c, prefix)
    runs, errs, built = run_cmds(c, b, work, prefix, log, keep_going)
    findings: dict[str, list[str]] = {}
    systems: dict[str, list[str]] = {}
    ferrs: list[str] = []
    if built and card_checks:
        findings, systems, ferrs = build_findings(work, env, c["timeout"])
        ferrs = [f"build `{b['name']}`: {e}" for e in ferrs]
    tree = install_tree(prefix)
    return {"ok": not errs, "built": built, "errors": errs, "tree": tree, "log": str(log), "findings": findings,
            "runs": [{k: v for k, v in x.items() if k != "out"} for x in runs],
            "finding_errors": ferrs,
            "systems": systems,
            "prefix": str(prefix), "work": str(work),
            "texts": {f: _sha(x) for f, x in install_texts(prefix, work).items()},
            "exports": library_exports(ws, prefix, tree), "needs": library_needs(ws, prefix, tree),
            "imports": library_imports(ws, prefix, tree), "loads": library_loads(ws, prefix, tree)}


def baselined(ws: Workspace) -> bool:
    """Every build's baseline exists and was made with this contract (and by a kit that reads the libraries'
    exports, needs, imports and loads, the installed text files, and the findings of the build system's checks)."""
    d = _digest(ws)
    return all((x := _base(ws, b["name"])).get("contract") == d
               and "exports" in x and "needs" in x and "imports" in x and "texts" in x
               and "findings" in x and "systems" in x for b in contract(ws)["build"])


def baseline(ws: Workspace) -> dict:
    """`tak deliver baseline` (a job): run each build on the source as it is, and keep its install tree and its
    text files. Each build runs twice, from copies in two folders: a text file the two installs write with other
    content (a parser generator turning the build folder into an include guard, a hash of a file that holds it, the
    time of the install) would differ in any delivery too, so it is not judged."""
    c, out = contract(ws), {}
    for b in c["build"]:
        if not b["source"]:
            rmtree(texts_dir(ws, b["name"]), ignore_errors=True)
            write_json(baseline_path(ws, b["name"]), from_contract(ws, b))
            out[b["name"]] = {"ok": True, "installed": len(b["install"]), "errors": [], "from_contract": True}
            continue
        cmds, whose = commands_of(ws, b, "source")
        if not cmds:
            r = {"ok": False, "errors": [(f"build `{b['name']}`: no command builds it (the contract gives none, nor "
                                          "the source's recipe, `deliver`)")], "tree": {}, "texts": {}, "findings": {},
                 "systems": {}, "exports": {}, "needs": {}, "imports": {}, "loads": {}}
            write_json(baseline_path(ws, b["name"]), {**r, "unstable": [], "contract": _digest(ws)})
            out[b["name"]] = {"ok": False, "installed": 0, "errors": r["errors"]}
            continue
        b = {**b, "commands": cmds, "whose": whose}
        r = run_build(ws, c, b, "source", ws.source)
        if r["ok"] and not r["tree"]:
            r = {**r, "ok": False, "errors": [(f"build `{b['name']}` installed nothing into {{prefix}}: the commands "
                                              "must install, so the delivered build can be checked against it")]}
        unstable: list[str] = []
        if r["ok"]:
            again = run_build(ws, c, b, "source-again", ws.source)
            if again["ok"]:
                unstable = sorted(f for f in set(r["texts"]) | set(again["texts"])
                                  if r["texts"].get(f) != again["texts"].get(f))
            else:
                r = {**r, "ok": False, "errors": [(f"build `{b['name']}` ran on the source once but not a second time, "
                                                  "from another folder: a delivery cannot be checked against a build "
                                                  "that does not run twice")] + again["errors"]}
            for p in (again["prefix"], again["work"]):
                rmtree(p, ignore_errors=True)
        td = texts_dir(ws, b["name"])
        rmtree(td, ignore_errors=True)
        for f, lines in install_texts(Path(r["prefix"]), Path(r["work"])).items():
            (td / f).parent.mkdir(parents=True, exist_ok=True)
            (td / f).write_text("\n".join(lines))
        write_json(baseline_path(ws, b["name"]), {**r, "unstable": unstable, "contract": _digest(ws)})
        out[b["name"]] = {"ok": r["ok"], "installed": len(r["tree"]), "errors": r["errors"],
                          **({"unstable": unstable} if unstable else {})}
    return {"ok": all(v["ok"] for v in out.values()), "builds": out}


def from_contract(ws: Workspace, b: dict) -> dict:
    """The baseline of a build the source does not have (source = false): the contract's install list is the tree
    to make; there is no library, text file or build-system finding of the source to compare with (so every finding
    of a build system card's check on the delivered build is new: advice)."""
    return {"ok": True, "built": False, "errors": [], "tree": dict(b["install"]), "log": "", "findings": {},
            "systems": {}, "exports": {}, "needs": {}, "imports": {}, "loads": {}, "texts": {}, "unstable": [],
            "from_contract": True, "contract": _digest(ws)}


def baseline_errors(ws: Workspace) -> list[str]:
    return [e for b in contract(ws)["build"] for e in _base(ws, b["name"]).get("errors", [])]
