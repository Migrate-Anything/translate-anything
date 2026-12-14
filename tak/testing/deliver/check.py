"""The deliverer's check (`tak verify deliver`), and the export of the delivered repo."""

from __future__ import annotations

from pathlib import Path

from tak.core import checks
from tak.core.checks import Problem
from tak.core.paths import glob_part
from tak.core.util import (
    TakError,
    read_json,
)
from tak.run import srclock, targetpkgs, trust
from tak.run.delivercontract import (
    PHASE,
    TREE_SHOWN,
    UID,
    _base,
    _deletes,
    _files,
    _kept,
    contract,
    delivered,
    texts_dir,
)
from tak.run.ws import Workspace
from tak.source import deps
from tak.testing.deliver.commands import (
    answer,
    answer_problems,
    build_path,
    commands_of,
    notes_path,
    reasons,
    recipe_commands,
)
from tak.testing.deliver.install import (
    _env,
    _run_logged,
    _side_paths,
    findings_problems,
    install_texts,
    run_build,
    text_problems,
    tree_problems,
    whose_tree,
)
from tak.testing.deliver.libraries import _library_boundaries, library_problems
from tak.testing.deliver.place import _put, placed


# ---------------------------------------------------------------- the check
def _check_runs(ws: Workspace, c: dict, name: str, cmds: list[str], side: str) -> dict[str, int | str] | None:
    """The deliverer's checks of one build, run in the copy a build of that side left (its install folder as
    {prefix}), in order: command -> exit. None: that side's copy is not there (not built)."""
    work, prefix, log = _side_paths(ws, side, name, ".checks.log")
    if not work.is_dir():
        return None
    out: dict[str, int | str] = {}
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w") as fh:
        for cmd in cmds:
            _cmd, r, _out = _run_logged(fh, cmd, work, prefix, _env(c, prefix), c["timeout"])
            out[cmd] = r["exit_code"]
    return out


def verify(ws: Workspace) -> dict:
    """The deliverer's check: the old files are gone, the kept ones and the target's code are as they were (a file
    of tests a unit wrote for its own code may be gone: placed.json `own_tests`; one that stays is as it was), and each
    build of a clean copy, with the contract's commands (else the recipe's, else the deliverer's), installs what
    the source's build installs, passes the contract's checks and the deliverer's own checks."""
    c = contract(ws)
    d = delivered(ws)
    if not d.is_dir():
        return ws.write_receipt(PHASE, UID, False, {"errors": [f"{d} is missing: `tak next` makes it"]})
    files = _files(d, c["ignore"])
    probs = [checks.fail(ws, "deliver.build_shape", "build.json", x) for x in answer_problems(ws, c)]
    left = [f for f in files if _deletes(c, f)]
    if left:
        probs.append(checks.fail(ws, "deliver.deleted", "delete",
                                 f"{len(left)} files the contract deletes are still there: {left[:TREE_SHOWN]}"))
    for f in _files(ws.source, c["ignore"]):
        if _kept(c, f):
            q = d / f
            if not q.exists():
                probs.append(checks.fail(ws, "deliver.kept", f, f"{f}: the contract keeps it, but it is gone"))
            elif q.is_file() and q.read_bytes() != (ws.source / f).read_bytes():
                probs.append(checks.fail(ws, "deliver.kept", f, f"{f}: the contract keeps it byte for byte, but it "
                                                                 "changed"))
    exts = tuple(ws.profile.target.exts)
    pl = placed(ws)
    own = pl.get("own_tests") or {}     # files of units' own tests: the deliverer deletes the ones that are only that
    for rel, f in pl.get("files", {}).items():
        if not rel.endswith(exts):
            continue
        q = d / rel
        if rel in own and not q.exists() and not q.is_symlink():
            continue
        if not q.is_file():
            probs.append(checks.fail(ws, "deliver.code", rel, f"{rel}: the target's code file is gone (the delivered "
                                                               "repo must hold all of the target)"))
        elif q.read_bytes() != (ws.target / f).read_bytes():
            probs.append(checks.fail(ws, "deliver.code", rel, f"{rel}: the target's code changed; a delivery changes "
                                                               "only the build, not the code"))
    why = reasons(ws)
    for rel, what in pl.get("measure", {}).items():       # advice: the deliverer may want one back
        if ((d / rel).exists() or (d / rel).is_symlink()) and rel not in why:
            checks.fail(ws, "deliver.measure_file", rel,
                        f"{rel}: only for the kit's measures ({what}), left out of the delivery, but it is in the "
                        f"delivered repo: delete it, or say why it ships in {notes_path(ws)} (\"{rel}\": \"<why>\")",
                        unit=UID)
    if deps.std_only(ws):              # the user's word: it fails the delivery, for what the delivery adds only
        added = [checks.fail(ws, "std_only", x, f"{x}: the delivery adds a package from outside the workspace; this "
                             "run allows none (std_only)", unit=UID) for x in _added_packages(ws, d)]
    else:
        added = []
    builds = {}
    mine = answer(ws)
    if not probs:
        for b in c["build"]:
            builds[b["name"]], errs = _verify_build(ws, c, d, b, mine, why)
            probs += errs
    probs += added                      # after the builds: a package the delivery adds does not stop them running
    return ws.write_receipt(PHASE, UID, not probs, {"errors": probs, "builds": builds})


def _verify_build(ws: Workspace, c: dict, d: Path, b: dict, mine: dict, why: dict[str, str]) -> tuple[dict, list]:
    """One build of the delivered repo `d`, checked against the source's (verify): (its record in the receipt, its
    problems). `mine`: the deliverer's build.json (answer); `why`: its reasons (deliver_notes.json)."""
    name = b["name"]
    cmds, whose = commands_of(ws, b, "delivered")
    if c_mine := mine.get(name, {}).get("commands"):
        if whose == "contract":
            checks.fail(ws, "deliver.commands_changed", name,
                        f"build `{name}`: the contract gives its commands (the user's word): yours in "
                        f"{build_path(ws)} are not run", unit=UID)
        elif b["source"] and (rc := recipe_commands(ws).get(name)) and rc != c_mine:
            checks.fail(ws, "deliver.commands_changed", name,
                        f"build `{name}` is built with other commands than the source's ({rc} -> {c_mine}): "
                        "users call the repo's build another way now; the deliverer's reason: "
                        + (mine[name]["why"] or "none given"), unit=UID)
    base = _base(ws, name)
    want = base.get("tree", {})
    r = run_build(ws, c, {**b, "commands": cmds}, "delivered", d, keep_going=True)
    tp, texts = text_problems(texts_dir(ws, name), base.get("texts") or {}, base.get("unstable") or [],
                              install_texts(Path(r["prefix"]), Path(r["work"])), why,
                              str(notes_path(ws)), _side_paths(ws, "delivered", name, ".texts.diff")[2])
    errs = [checks.fail(ws, "deliver.build", name, e) for e in r["errors"]]
    ran = {}
    given: list[str] = []
    if r["built"]:
        tps, given = tree_problems(want, r["tree"], whose_tree(b), why, str(notes_path(ws)))
        errs += [checks.fail(ws, "deliver.tree", name, f"build `{name}`: {e}") for e in tps]
        errs += [Problem(f"build `{name}`: {e}", e.check, e.case) if isinstance(e, Problem) else e
                 for e in library_problems(ws, base, r, name)]
        errs += [checks.fail(ws, "deliver.texts", name, f"build `{name}`: {e}") for e in tp]
        for e in findings_problems(base.get("findings") or {}, r["findings"], why) \
                + [x for x in r.get("finding_errors") or []]:
            checks.fail(ws, "deliver.findings", name, f"build `{name}`: {e}", unit=UID)
        errs += _agent_checks(ws, c, b, mine.get(name, {}).get("checks") or [], ran)
        if not r["systems"] and not mine.get(name, {}).get("checks"):
            trust.record(ws, PHASE, f"{UID}:{name}:unchecked",
                         [(f"build `{name}`: no build system card knows its build folders and the deliverer "
                           "gave no check of its own: only its commands and install tree are checked")],
                         next="the delivered build system is checked by its commands only", not_run=True,
                         kind="deliver.build_unchecked")
        if c.get("abi", True) and not _library_boundaries(ws, "library_needs") \
                and not _library_boundaries(ws, "library_imports"):
            trust.record(ws, PHASE, f"{UID}:{name}:libraries",
                         [(f"build `{name}`: no boundary card reads a shared library's needs or imports: what "
                           "the installed libraries link is not compared with the source's")],
                         next="the libraries are not compared",
                         not_run=True, kind="deliver.libraries_unchecked")
    # `runs`: each command and check as it ended here ({kind, i, cmd, exit}). A test round runs the same ones on
    # tak's own copy of what the delivery will be, before the deliverer's work is done; the report reads here
    # which of the round's failures the delivered repo itself passes (tak/testing/deliver/rounds.py
    # passed_delivered).
    rec = {"ok": not errs, "installed": len(r["tree"]), "log": r["log"], "commands": whose, "runs": r["runs"],
           "needs": r["needs"], "imports": r["imports"], "loads": r["loads"],
           "findings": r["findings"], **({"checks": ran} if ran else {}),
           **({"texts": texts} if r["built"] else {}),
           **({"tree": {"reason": given}} if given else {})}
    return rec, errs


def _added_packages(ws: Workspace, d: Path) -> list[str]:
    """The packages from outside the workspace the delivered repo `d` lists and the target's code does not: the
    delivery changes only the build, so a package already in the code is its unit's, not the deliverer's."""
    got, _ = targetpkgs.list_packages(ws, d)       # None: not measured (unmeasured.py says so)
    had, _ = targetpkgs.list_packages(ws, ws.target)
    def key(e: dict) -> str:
        return targetpkgs.norm_name(e["name"]) if e.get("name") else targetpkgs.describe(e)
    old = {key(e) for e in had or []}
    return [targetpkgs.describe(e) for e in got or [] if key(e) not in old]


def _agent_checks(ws: Workspace, c: dict, b: dict, cmds: list[str], ran: dict) -> list:
    """The deliverer's checks of one build: run in the delivered build's copy and in the source's (the baseline's,
    when the source has the build). One that fails delivered and passes on the source (or the source has no such
    build) fails the check (deliver.checks); one that fails on both is not judged (a line of the warnings)."""
    if not cmds:
        return []
    name = b["name"]
    got = _check_runs(ws, c, name, cmds, "delivered") or {}
    old = _check_runs(ws, c, name, cmds, "source") if b["source"] else None
    errs = []
    for cmd in cmds:
        ran[cmd] = {"delivered": got.get(cmd), **({"source": old.get(cmd)} if old is not None else {})}
        if got.get(cmd) == 0:
            continue
        if old is not None and old.get(cmd) != 0:
            trust.record(ws, PHASE, f"{UID}:{name}:check:{cmd}",
                         [(f"build `{name}`: your check `{cmd}` fails on the source's build too "
                           f"(exit {old.get(cmd)}): not judged")], next="the check is not judged", not_run=True,
                         kind="deliver.check_fails_on_source")
            continue
        log = _side_paths(ws, "delivered", name, ".checks.log")[2]
        errs.append(checks.fail(ws, "deliver.checks", name,
                                f"build `{name}`: your check `{cmd}` exits {got.get(cmd)} on the delivered build"
                                + (" and 0 on the source's" if old is not None else "") + f" (log {log})"))
    return errs


# ---------------------------------------------------------------- export
def export(ws: Workspace, dest: Path, force: bool = False) -> dict:
    """`tak deliver export <dir>`: make dir hold exactly the delivered repo (its .git and ignored paths stay). Files
    of dir the delivery does not have are deleted, so a folder with files in it must be a git repo (they can be got
    back), or `force`."""
    c = contract(ws)
    d = delivered(ws)
    dest = dest.resolve()
    if not d.is_dir():
        raise TakError(f"nothing delivered yet ({d} is missing)")
    if dest == d.resolve() or dest == ws.root or ws.root in dest.parents or dest in ws.root.parents:
        raise TakError(f"export to a folder outside the workspace {ws.root}, not {dest}")
    if dest == ws.source and read_json(srclock.path(ws), default={}).get("locked"):
        raise TakError(f"{dest} is the source repo, still locked while the migration runs: export after the end, or "
                       f"`tak source unlock --ws {ws.root}` first")
    if dest.is_dir() and any(dest.iterdir()) and not (dest / ".git").exists() and not force:
        raise TakError(f"{dest} has files and is not a git repo: the export deletes the files the delivery does not "
                       "have, with no way back. Export into an empty folder or a git repo, or pass --force")
    dest.mkdir(parents=True, exist_ok=True)
    want = set(_files(d, c["ignore"]))
    removed = [f for f in _files(dest, c["ignore"]) if f not in want]
    for f in removed:
        (dest / f).unlink()
    for f in sorted(want):
        _put(d / f, dest / f)
    for p in sorted(dest.rglob("*"), key=lambda x: -len(x.parts)):      # folders the removed files leave empty
        rel = str(p.relative_to(dest))
        if p.is_dir() and not p.is_symlink() and not any(p.iterdir()) and ".git" not in p.relative_to(dest).parts \
                and not any(glob_part(rel, x) for x in c["ignore"]):
            p.rmdir()
    rec = ws.receipt(PHASE, UID) or {}
    return {"ok": True, "dest": str(dest), "files": len(want), "removed": removed,
            "verified": bool(rec.get("ok")),
            **({} if rec.get("ok") else {"warning": "the delivery did not pass its check (REPORT.md, Delivery)"})}
