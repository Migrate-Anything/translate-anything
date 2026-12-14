"""The contract as a measure of each test round, its failures, and the deliverer's word that a failure is the code's
(`tak deliver code-bug`)."""

from __future__ import annotations

from pathlib import Path

from tak.core import logs
from tak.core.util import (
    TakError,
    now,
    one_line,
    read_json,
    rmtree,
    slug,
    write_json,
)
from tak.run import build as mbuild
from tak.run import moved
from tak.run.delivercontract import PHASE, UID, active, contract, ddir, delivered
from tak.run.ws import Workspace
from tak.testing import mixedbook
from tak.testing.deliver.commands import commands_of
from tak.testing.deliver.install import _copy, _side_paths, run_cmds
from tak.testing.deliver.place import _assemble, placed
from tak.testing.translated import testunits, writers
from tak.units import plan as uplan


# ---------------------------------------------------------------- the contract as a measure of each test round
def round_active(ws: Workspace) -> bool:
    """Each test round runs the contract's builds on the target put in a copy of the source: a
    run with a contract that is not split in modules. A module's own rounds hold a part of the target only: a split
    repo runs the contract in its final check (wire_active), on the tree of every module wired in."""
    return not ws.module and not ws.modules_done and active(ws)


def wire_active(ws: Workspace) -> bool:
    """A repo split in modules runs the contract in each round of its final check (tak/phases/modules/wire.py), where the
    whole target is there: on the mixed tree with every module's new code (mixedbook.final_tree), as the delivery starts
    from it."""
    return not ws.module and bool(ws.modules_done) and active(ws)


def measured(ws: Workspace) -> bool:
    """A loop of this run measures the contract: a failure the deliverer reports can go back to it."""
    return round_active(ws) or wire_active(ws)


def round_path(ws: Workspace, r: int) -> Path:
    return testunits.tests_dir(ws) / f"round_{r}" / "deliver.json"


def wire_path(ws: Workspace, r: int) -> Path:
    return mixedbook.wdir(ws) / f"round_{r}" / "deliver.json"


def _round_builds(ws: Workspace, c: dict) -> list[dict]:
    """The builds a round runs, with the commands of each (commands_of, delivered side) and the contract's checks."""
    out = []
    for b in c["build"]:
        cmds, whose = commands_of(ws, b, "delivered")
        out.append({**b, "commands": cmds, "whose": whose})
    return out


def check_round(ws: Workspace, n: int, path: Path | None = None, start: Path | None = None) -> dict:
    """Test round n: the contract's builds run on the target as a delivery would hold it (a copy of the source, the
    target's files placed, the files the contract deletes left out, and the folders they leave with no file; what the
    deliverer did kept), every command and check, not stopping at the first that fails: a formatter's check, the
    tests, a forbidden import and the shape of the API each say their own failure. Written to .tak/tests/round_<n>/deliver.json: {round, builds: {name: {whose,
    log, runs: [{kind, i, cmd, exit, out (an excerpt), after_fail?}]}}};
    a build no one gives commands for is skipped, with why. `path`: where (a final check's round: wire_path); `start`:
    the tree the target goes into (a split repo's mixed tree), else a copy of the source."""
    c = contract(ws)
    path = path or round_path(ws, n)
    base = ddir(ws) / "round"
    if base.exists():
        rmtree(base)
    tree = base / "tree"
    _assemble(ws, c, tree, start or ws.source, delete=True)
    out: dict = {"round": n, "builds": {}}
    builds = _round_builds(ws, c)
    for k, b in enumerate(builds):
        name = b["name"]
        if not b["commands"]:
            out["builds"][name] = {"skipped": "no command builds it yet (the deliverer gives them at the delivery)"}
            continue
        work = tree if k == len(builds) - 1 else _copy(ws, tree, base / f"work-{slug(name)}", c["ignore"])
        log = path.parent / f"deliver-{slug(name)}.log"
        runs, _errs, _built = run_cmds(c, b, work, base / f"prefix-{slug(name)}", log, keep_going=True)
        for x in runs:
            x["out"] = logs.excerpt(x["out"], 4000, where=str(log))
        out["builds"][name] = {"whose": b["whose"], "log": str(log), "runs": runs}
    write_json(path, out)
    rmtree(base, ignore_errors=True)
    runs = [x for v in out["builds"].values() for x in v.get("runs") or []]
    return {"runs": len(runs), "failed": sum(1 for x in runs if x["exit"] != 0)}


def summary(ws: Workspace, r: int, path: Path | None = None) -> dict:
    """{total, passed} of round r's contract runs ({} when the round ran none)."""
    path = path or round_path(ws, r)
    d = read_json(path) if path.is_file() else None
    if not d:
        return {}
    runs = [x for v in d["builds"].values() for x in v.get("runs") or []]
    return {"total": len(runs), "passed": sum(1 for x in runs if x["exit"] == 0)}


def passed_delivered(ws: Workspace, r: int, path: Path | None = None) -> set[str]:
    """Round r's failing runs that the delivered repo's own check passes, by their keys (key_of).
    A round runs the contract on tak's own copy of what the delivery will be, made before the deliverer's work is
    done: with no build file of the deliverer's yet, or with the one it wrote before the fix loop ran again and
    changed the code. The deliverer's check (tak/testing/deliver/check.py verify) then runs the same commands and
    checks on a clean copy of the delivered repo, and that run is the delivery's. Without this, a run can end
    "delivered with known failures" for commands that passed there: the round had no build file for the new code
    yet, or an old one that listed files the loop had moved.
    A run counts only by what was measured: the same build, the same place in it (kind, i), the same command as
    written, and exit 0 in the receipt of the deliverer's check. So a delivery that failed still settles the runs
    that passed in it. Nothing is settled with no receipt, with a check that stopped before its builds, or with a
    receipt of a kit that kept no runs."""
    path = path or round_path(ws, r)
    d = read_json(path) if path.is_file() else None
    builds = (ws.receipt(PHASE, UID) or {}).get("builds") if d else None
    if not isinstance(builds, dict):
        return set()
    out = set()
    for name, v in d["builds"].items():
        got = builds.get(name)
        passed = {(x.get("kind"), x.get("i"), x.get("cmd")) for x in (got.get("runs") or [] if isinstance(got, dict)
                                                                       else []) if x.get("exit") == 0}
        out |= {key_of(name, x["kind"], x["i"]) for x in v.get("runs") or []
                if x["exit"] != 0 and (x["kind"], x["i"], x["cmd"]) in passed}
    return out


def key_of(build: str, kind: str, i: int) -> str:
    """A failing command's key: one per command or check of a build, whatever its output names."""
    return f"deliver:{slug(build)}:{kind}{i}"


def failures(ws: Workspace, r: int, path: Path | None = None) -> list[dict]:
    """Round r's contract runs that failed, one item per failing command or check, `deliver:<build>:<kind><i>`: the
    one fact tak measures is its exit code, and the item passes when the command passes. Which file holds the cause
    is no rule's guess: the output is in the item, for the agent that owns the fix loop to read.
    - A failing run after a command of its build failed may only follow from it: no item, unless the deliverer named
      files for it.
    - The files the deliverer said hold the cause (`tak deliver code-bug`) are the item's `files`, its reasons in the
      detail: when they are one unit's, that unit is the item's first candidate (`by: deliverer`); files of two
      units or more are candidates each (`by: said`). A translated test among them is the item's `test_file` when
      it is the only one. All of it is a hint for the agent that owns the fix loop."""
    path = path or round_path(ws, r)
    d = read_json(path) if path.is_file() else None
    if not d:
        return []
    bugs = [x for x in read_bugs(ws).values() if x.get("status") in ("open", "sent")]
    owner = uplan.file_owners(ws) or {}
    items = []
    for name, v in d["builds"].items():
        runs = v.get("runs") or []
        broke = False                         # a command of this build failed before the run
        for x in runs:
            if x["exit"] == 0:
                continue
            after, broke = broke, broke or x["kind"] == "command"
            key = key_of(name, x["kind"], x["i"])
            told = {b["file"]: b for b in bugs if b["build"] == slug(name) and b["kind"] == x["kind"]
                    and b["i"] == x["i"]}
            if not told and after:
                continue                      # it may only follow from the failed command
            units = sorted({u for f in told if not f.endswith("/") for u in mbuild.owner_of(owner, mbuild.canon(f))})
            tests = {f: w for f in told if not f.endswith("/") and not mbuild.owner_of(owner, mbuild.canon(f))
                     and (w := writers._writer(ws, f)[0])}
            if len(units) == 1:
                b = max(told.values(), key=lambda b: b.get("at", ""))
                cands = [{"unit": units[0], "score": 1.0, "hint": True, "by": "deliverer", "placed_by": "deliverer",
                          "why": b["why"], "at": b.get("at", "")}]
            else:
                cands = [{"unit": u, "score": 1.0, "by": "said"} for u in units]
            detail = (f"The delivery contract's {x['kind']} `{x['cmd']}` (build `{name}`) fails (exit {x['exit']}) "
                      "on the target put into the source repo. The failure is the whole command's: it passes when "
                      "the command passes"
                      + (". The deliverer says the cause is in: "
                         + "; ".join(f"`{f}` ({b['why']})" for f, b in list(told.items())[:12])
                         + (f" ... ({len(told) - 12} more: {bugs_path(ws)})" if len(told) > 12 else "")
                         + (": when one cause spans them, the fix changes them together" if len(units) > 1 else "")
                         if told else "")
                      + "".join(f". `{f}` is a translated test (written by `{w}`)" for f, w in tests.items())
                      + f". Its output (whole: {v['log']}):\n{x.get('out', '')}")
            items.append({"key": key, "kind": "deliver", "detail": detail, "candidates": cands,
                          **({"files": sorted(told)} if told else {}),
                          **({"test_file": next(iter(tests)), "test_unit": next(iter(tests.values()))}
                             if len(tests) == 1 else {}),
                          **({"after_fail": True} if x.get("after_fail") else {})})
    return items


# ---------------------------------------------------------------- the deliverer: "this failure is the code's"
def bugs_path(ws: Workspace) -> Path:
    return ddir(ws) / "code_bugs.json"


def read_bugs(ws: Workspace) -> dict[str, dict]:
    """`<command key>|<file>` -> {build, kind, i, file, why, try, at, status: open | sent | left}: failures of the
    contract the deliverer said are the translated code's (`tak deliver code-bug`), one record per file it named for
    a command (the failure is the command's: key_of). `open`: said in the last try, not acted on; `sent`: the fix
    loop ran again for it; `left`: no fix round was left for it.
    `file` is the path the file has now: the fix loop that ran again for a failure may move the file it names (for
    "a public class outside the package", the loop's agent moves the files; without this, the deliverer's next brief
    lists them under paths that are gone, and no unit can be named for them). The move is read in the target's
    history (tak/run/moved.py); the key, and the book on the disk, keep the path the deliverer gave."""
    data = _bugs_written(ws)
    if not data or not moved.on(ws) or not moved.table(ws):
        return data
    out = {}
    for k, x in data.items():
        f = x.get("file") if isinstance(x, dict) else None
        to = moved.follow(ws, [f]) if isinstance(f, str) else []
        out[k] = {**x, "file": to[0]} if len(to) == 1 and to[0] != f else x
    return out


def _bugs_written(ws: Workspace) -> dict[str, dict]:
    """The book as it is on the disk, for the commands that write it back."""
    return read_json(bugs_path(ws), default={}) if bugs_path(ws).is_file() else {}


def report_bug(ws: Workspace, file: str, command: str, why: str, build: str | None = None) -> dict:
    """`tak deliver code-bug <file> --command <command> --why <a line of its output>`: a failure of the contract that
    the deliverer may not fix, because its cause is in the target's code (or a translated test). tak checks only what
    the next step reads: the build and command exist, the file is the target's and the delivered repo holds it as the
    target does (else the deliverer changed it), and `why` is a line of that command's output in the delivered
    build's log."""
    if ws.state.get("phase") != PHASE:
        raise TakError("a failure of the code is reported at the delivery only")
    c = contract(ws)
    builds = {slug(b["name"]): b for b in c["build"]}
    if build is None and len(builds) == 1:
        build = next(iter(builds))
    if build is None or slug(build) not in builds:
        raise TakError(f"--build: one of {sorted(b['name'] for b in c['build'])}")
    b = builds[slug(build)]
    cmds, _w = commands_of(ws, b, "delivered")
    runs = [("command", i, x) for i, x in enumerate(cmds)] + [("check", i, x) for i, x in enumerate(b["checks"])]
    hit = [(k, i) for k, i, x in runs if command.strip() in (x.strip(), f"{k}{i}")]
    if not hit:
        raise TakError(f"--command: a command or check of build `{b['name']}` as the contract writes it, or its label "
                       f"({', '.join(f'{k}{i}' for k, i, _ in runs)}): " + "; ".join(f"{k}{i}: {x}" for k, i, x in runs))
    kind, i = hit[0]
    pl = placed(ws).get("files", {})
    rel = file.removeprefix("./")
    tgt = pl.get(rel) or (rel if rel in pl.values() else None)
    if tgt is None:
        raise TakError(f"`{file}` is no file of the target placed in the delivered repo ({ddir(ws) / 'placed.json'}): "
                       "a failure in the repo's own build files is the delivery's to fix")
    drel = next((k for k, v in pl.items() if v == tgt), rel)
    q = delivered(ws) / drel
    if q.is_file() and q.read_bytes() != (ws.target / tgt).read_bytes():
        raise TakError(f"`{drel}` in the delivered repo is not the target's file any more: put it back as it was "
                       "(a delivery changes no code), check again, and report what still fails")
    log = _side_paths(ws, "delivered", b["name"])[2]
    text = one_line(log.read_text(errors="replace")) if log.is_file() else ""
    if not text:
        raise TakError(f"no output of the delivered build yet ({log}): run `tak verify deliver` first")
    if len(why.strip()) < 10 or one_line(why) not in text:
        raise TakError(f"--why: copy a line of the command's output, as it is in {log}, that shows the cause in "
                       f"`{tgt}`")
    key = key_of(b["name"], kind, i)
    data = _bugs_written(ws)
    data[f"{key}|{tgt}"] = {"build": slug(b["name"]), "kind": kind, "i": i, "file": tgt, "why": one_line(why),
                            "try": ws.attempts(PHASE, UID) + 1, "at": now(), "status": "open"}
    write_json(bugs_path(ws), data)
    return {"ok": True, "key": key, **data[f"{key}|{tgt}"]}


def open_bugs(ws: Workspace) -> list[str]:
    return [k for k, x in read_bugs(ws).items() if x.get("status") == "open"]


def mark_bugs(ws: Workspace, frm: str, to: str) -> list[str]:
    data = _bugs_written(ws)
    ks = [k for k, x in data.items() if x.get("status") == frm]
    for k in ks:
        data[k]["status"] = to
    if ks:
        write_json(bugs_path(ws), data)
    return ks
