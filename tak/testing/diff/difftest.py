"""Differential testing: run source and target programs on the same inputs.

The format of .tak/difftest/config.json and of the cases is SCHEMA below (`tak schema difftest`): the text for the
agent that writes them. For who changes this code:
- `target_files` are left out of the delivery by tak/testing/deliver/place.py `measure_files`; an "api_dump" program
  must give them (`target_files_problems`), and it and a program with "target_files" must give "driver"
  (`driver_problems`). No one reads the two drivers side by side any more: the page of the target side says what a
  driver may not do.
- The two parts of the harness are tak/testing/diff/sourceside.py; one agent builds both (tak/phases/measure/measure.py).
- The stand-in is tak/testing/standin.py, the rules of `normalize` tak/testing/normalize.py, the answers of
  "cannot_run" tak/testing/answers.py, the corpus tak/testing/diff/corpus.py, the stub server tak/testing/stub.py.
- What each case gave is kept (source_check.json.rows) while the old side is the same (side_key): a later check
  runs the cases that are new or changed, and no other. The cases to run go several at once (source_check
  `measured`); what an agent is told of a case comes from runs made with the case alone. A row keeps the old
  program's answer (`ans`): a round runs the new program first and asks the old one only when the two differ
  (_run_all). The copy of the old code and its build stand as long (source_copy.key: `build`), while no file of the
  copy changed since. The check first looks at what needs no build and no run (tak/testing/diff/harnesscheck.py)
  and stops there when it finds something; its receipt says what it ran and how long each part took (`did`).
- Each run notes the other files it wrote in the case's folder (`wrote`): tak/testing/diff/reach.py counts those of
  the old program that nothing compares.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import shutil
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from tak.core import checks, logs, octets, owned
from tak.core.util import (
    CASE_OUTPUT_MAX,
    NotJson,
    TakError,
    append_jsonl,
    file_sha,
    json_lines,
    json_sha,
    now,
    read_json,
    read_object,
    rmtree,
    run,
    run_case,
    write_atomic,
    write_json,
)
from tak.run import sandbox, trust
from tak.run.ws import Workspace
from tak.source import moduletree
from tak.testing import answers, deliver, leftout, normalize, standin
from tak.testing.diff import sourceside
from tak.testing.recheck import NO_ANSWER
from tak.testing.stub import StubServer
from tak.units import plan as uplan
from tak.units.route import Router

# The format, as the agent that writes these files reads it: `tak schema <name>` prints this text (tak/testing/schemas.py).
# It names no file and no function of the kit. It is one of the words an agent reads: a change to it is measured
# first (the step run again 5 times, before and after). Notes for who changes the code are in the module docstring.
# "A case runs as `<the program's path> <args...>` ...", four lines under the case's keys: without them, the agent
# that builds the measure searched the kit's code for the function that starts a case, to learn in which folder and
# with which input its program runs (in four of seven runs); the counts are in tak/testing/schemas.py.
SCHEMA = r"""The differential test: the old and the new program run on the same inputs, and what the old one prints is the
answer.

.tak/difftest/config.json:
  {
    "source_build": "make",                 # run inside a scratch COPY of the source repo
    "target_build": "<build command>",      # run inside target/
    "programs": {"calc": {"source": "calc", "target": "target/release/calc"}},
    "stub_server": {"env": {"OPENAI_BASE_URL": "http://127.0.0.1:{port}/v1"}}   # optional: `tak schema stub`
  }
  Program paths are relative to the source copy / target root respectively.
  "corpus", "corpus_budget", "corpus_none_reason", "api_dump": the big input corpus: `tak schema corpus`.
  A program's "source" may be `.twins/<name>/...`: a source-side program written for the measure (a twin, a driver
  that calls the old code), kept in .tak/difftest/twins/<name>/ and copied into the source copy before source_build.
  "target_files": ["cmd/dump/"] on a program: its files in the target (relative to target/, a folder ends in `/`)
  that are there only for this measure, a driver written for it; [] when none is (a real program of the
  product, a driver built from the source copy). They stay in target/ and are left out of the delivery. An
  "api_dump" program, a driver by definition, gives it.
  "reach", "reach_none_reason", "not_called", and "no_errors_reason" on a program: what the runs reach (the public
  functions no run calls; the programs the old code never fails on): `tak schema reach`. A driver prints the
  kind of an error with its message (the source's name of it, on both sides) and exits non-zero.
  "driver": {"source": [...], "target": [...]} on a program: the code of a driver written for this measure, on each
  side (absolute, or relative to the run folder; a folder ends in `/`). An "api_dump" program and one with
  "target_files" give it. A driver that writes a value the library did not return, or asks under
  a condition the other side lacks, makes both sides print the same thing while the library is never asked.
  The harness has two parts: `difftest.source` the source side
  (`source_build`, each program's "source", "driver".source, the corpus, the cases, the twins: the answer; checked by
  `tak verify harness source` on the old code alone, then held by tak), and `difftest.harness` the target side
  (`target_build`, "target", "target_files", "driver".target, "reach", "not_called"; `tak verify harness` checks the
  whole). A change to the held source side is checked on the old code again.
  Each case also runs with the program replaced by a stand-in that does nothing: a case whose
  compared fields still match the source's is weak (it cannot tell a right program from a wrong one); the harness's
  verify step fails on it, and one still weak after the tries is left out of each round ("weak").
  The verify step runs every case twice on the source (.tak/difftest/source_check.json): a case whose
  two runs differ in what it compares, or that did not start or end both times, is no answer; both runs are saved
  (`tak show source:diff:<id>`); fix it, or answer it in
  "cannot_run": [{"cases": [...] | "match": "...", "kind", "sign", "evidence": ["cmd:<log>:<a>-<b>"], "why"}]
  An answered case is left out of each round, and REPORT.md lists it.
  A later check runs the cases that are new or changed, and no other, while the old side is the same. The check
  first looks at what needs no build and no run (the shape of the config and the cases, the files they name) and
  stops there when it finds something.
.tak/difftest/cases/<id>.json:
  {"id": "...", "program": "calc", "args": ["1+2"], "stdin": null,
   "files": {"in.txt": "..."}, "env": {}, "timeout": 10,                 # stdin and files: text, or bytes as
                                                                         # {"b64": ...} / {"hex": ...}
   "compare": ["stdout", "exit_code"], "normalize": [["0x[0-9a-f]+", "0xADDR", "a heap address: changes each run"]],
   "expect_files": ["out.txt"]}                                          # files the run writes in the case's
                                                                         # folder, compared like stdout (a folder ends in `/`)
  A case runs as `<the program's path> <args...>`, with no shell, in a new empty folder of its own where its
  `files` are written first. `stdin` is its input (null: none, the program reads an end of file at once). `env`
  is added to the environment tak runs in. After `timeout` seconds (10 when not given) the run is stopped and
  is no answer.
  `normalize`: the case's rules, each [regex, replacement, why]; nothing else is done to an output (a
  `\r\n` the old program writes is compared as it is). A case whose rules erase the source's output is weak.
  `expect_files`: each is the field `file:<path>` (its text, or None when the run did not write it); one the old
  program does not write fails the check (a wrong path). Each run also notes the other files it
  wrote in the case's folder (`wrote`): tak counts those of the old program that nothing compares (`tak schema
  reach`).
"""


def dt_dir(ws: Workspace) -> Path:
    return ws.tak / "difftest"


def config_path(ws: Workspace) -> Path:
    return dt_dir(ws) / "config.json"


def active(ws: Workspace) -> bool:
    """Is there a difftest harness here (its config.json)?"""
    return config_path(ws).exists()


def source_copy(ws: Workspace) -> Path:
    """tak's copy of the old code, built by `build`."""
    return dt_dir(ws) / "source_copy"


def results_path(ws: Workspace, n: int) -> Path:
    return dt_dir(ws) / f"results_{n}.json"


def empty_results(**tail) -> dict:
    """The results of a difftest round that ran no case; `tail`: why (keys of the caller's own, after these)."""
    return {"total": 0, "matched": 0, "mismatches": [], "flaky": [], **tail}


# The workspace lock of the old code's copy (source_copy), its source check and its recorded answers: taken
# exclusive by what rebuilds the copy or writes them (the harness check, a round's run), shared by what only runs
# the old programs from the copy (a fixer's rerun, the recheck, acceptance's source side). With no lock, an agent's
# `tak verify harness` and a `tak lint harness` seconds later rebuild the copy under each other: nearly every case
# finds no program, and two writers mix one gzip file of answers that then crashes the round.
LOCK = "difftest"


class CopyGone(Exception):
    """A program was gone from tak's own copy of the old code while a check ran it: tak's doing (the copy changed
    under the check), not an answer of the case. Nothing measured on that copy is kept."""


def present(prog: Path) -> None:
    """CopyGone when the program is not in tak's copy (asked before a case runs, and after one that did not run)."""
    if not prog.exists():
        raise CopyGone(str(prog))


def twins_dir(ws: Workspace) -> Path:
    """Source-side programs the harness writes for the measure (a twin, a driver that calls the old code): their
    "source" is `.twins/<name>/...` in the source copy."""
    return dt_dir(ws) / "twins"


def copy_twins(ws: Workspace, copy: Path) -> None:
    """The twins go into the source copy as .twins/ before source_build runs (they call the old code)."""

    d = twins_dir(ws)
    if not d.is_dir():
        return
    dest = copy / ".twins"
    if dest.exists():
        rmtree(dest)
    shutil.copytree(d, dest, symlinks=True)


def config(ws: Workspace) -> dict:
    """The harness's config.json: one object to every reader (another value is NotJson, as a file cut short)."""
    return read_object(config_path(ws))


def config_or_empty(ws: Workspace) -> dict:
    """The config as a reader outside the harness's check reads it: {} when there is none, or it is no JSON, or no
    JSON object (an agent's draft). The check itself reads `config`, and says what is wrong with the file."""
    p = config_path(ws)
    try:
        cfg = read_json(p, default={}) if p.is_file() else {}
    except NotJson:
        return {}
    return cfg if isinstance(cfg, dict) else {}


def programs(cfg) -> dict:
    """The config's programs by name, each an object; none when it has none, when the config is no JSON object, and
    when `programs` is of another shape (programs_problems says which). None at all then, not the entries that
    read: a case that names no program runs the first, and with one entry left out the first would be another."""
    progs = cfg.get("programs") if isinstance(cfg, dict) else None
    return progs if isinstance(progs, dict) and not programs_problems(cfg) else {}


PROGRAM_FORM = '{"source": "<a path relative to the copy>", "target": "<a path relative to the target>"}'


def programs_problems(cfg) -> list[str]:
    """What is wrong with the shape of the config's `programs`: the harness's check says it first and alone (every
    other reader takes such a config as one with no program, so its other problems would be of that)."""
    # Not measured: these three sentences are printed only for a `programs` of another shape, which the step's agent
    # was not seen to write. They came from reading the code: a list here (a kept suite's `programs` is one), or a
    # program given as its path alone, raised in the check and in six other readers, with no receipt.
    progs = cfg.get("programs") if isinstance(cfg, dict) else None
    if not progs:
        return []
    if not isinstance(progs, dict):
        return [f'"programs" must be an object of programs by name: {{"<name>": {PROGRAM_FORM}}}']
    out = []
    for name, p in progs.items():
        if not isinstance(p, dict):
            out.append(f"program `{name}` must be an object ({PROGRAM_FORM})")
            continue
        out += [f'program `{name}`: "{k}" must be a path (a text)' for k in ("source", "target")
                if p.get(k) is not None and not isinstance(p[k], str)]
    return out


def program_of(c: dict, progs: dict) -> str | None:
    """The program a case or a corpus entry runs: its "program", else the config's first (`progs`: its programs)."""
    return c.get("program", next(iter(progs), None))


def cases(ws: Workspace) -> list[dict]:
    d = dt_dir(ws) / "cases"
    return [read_object(p) for p in sorted(d.glob("*.json"))] if d.exists() else []


def target_files_problems(ws: Workspace, cfg: dict) -> list[str]:
    """The files a program names as there only for this measure (`target_files`, left out of the delivery): a list of paths in the target, none of them a file a plan unit owns (that is the product's). An
    "api_dump" program is a driver: it names them ([] when nothing of it is in the target)."""
    owner = uplan.file_owners(ws) or {}
    out = []
    for name, p in programs(cfg).items():
        if not isinstance(p, dict):
            continue
        tf = p.get("target_files")
        if tf is None:
            if p.get("api_dump"):
                out.append(f"program `{name}` is an api_dump driver: list its files in the target in "
                           "\"target_files\" (relative to target/, a folder ends in `/`; [] if none is there): they "
                           "are only for this measure, and the delivery leaves them out")
            continue
        if not isinstance(tf, list) or not all(isinstance(x, str) for x in tf):
            out.append(f"program `{name}`: \"target_files\" is a list of paths relative to target/")
            continue
        for f in tf:
            r = deliver.place.measure_path(ws, f)
            if r is None:
                out.append(f"program `{name}`: target_files `{f}` is not a path inside target/")
            elif not (ws.target / r).exists():
                out.append(f"program `{name}`: target_files `{f}` is not in the target ({ws.target / r})")
            elif own := deliver.place.owned_under(owner, r):
                out.append(f"program `{name}`: target_files `{f}` holds files of the plan's units ({own[:5]}): the "
                           "product's code, which the delivery needs; list only what you wrote for the measure")
    return out


def measure_owner(ws: Workspace, rel: str) -> str | None:
    """The program of the harness whose `target_files` hold this path of the target (a file, or one under a folder
    it names): a file only the measure has, never a unit's (`tak own` refuses it). None when no program names it."""
    cfg = config_or_empty(ws)
    for name, p in programs(cfg).items():
        tf = p.get("target_files") if isinstance(p, dict) else None
        for f in tf if isinstance(tf, list) else []:
            r = deliver.place.measure_path(ws, f) if isinstance(f, str) else None
            if r is not None and (rel == r or rel.startswith(r.rstrip("/") + "/")):
                return name
    return None


DRIVER_SIDES = ("source", "target")


def _is_driver(p: dict) -> bool:
    """A program both of whose sides are a driver written for the measure: an api_dump program (a driver by
    definition), or one with files of its own in the target."""
    return bool(p.get("api_dump")) or bool(p.get("target_files"))


def driver_path(ws: Workspace, f: str) -> Path | None:
    """A path of a driver's code: absolute, or relative to the run folder; None when it is not there."""
    p = Path(f)
    p = p if p.is_absolute() else ws.root / p
    return p.resolve() if ".." not in Path(f).parts and p.exists() else None


def _under(ws: Workspace, f: str, folder: Path) -> bool:
    """Is the path `f` (as driver_path reads it) inside `folder`, whether it exists or not?"""
    p = Path(f)
    p = os.path.normpath(p if p.is_absolute() else ws.root / p)
    return any(x.startswith(str(d) + os.sep) for x in (p, os.path.realpath(p)) for d in (folder, folder.resolve()))


def driver_files(ws: Workspace, p: dict) -> dict[str, list[Path]]:
    """{side: [file...]} of a program's "driver", folders walked into their files; {} when it gives none."""
    d = p.get("driver") if isinstance(p, dict) else None
    if not isinstance(d, dict):
        return {}
    out = {}
    for side in DRIVER_SIDES:
        fs = []
        for f in d.get(side) or [] if isinstance(d.get(side), list) else []:
            r = driver_path(ws, f) if isinstance(f, str) else None
            if r is None:
                continue
            fs += sorted(x for x in r.rglob("*") if _text_file(x)) if r.is_dir() else [r]
        out[side] = sorted(set(fs))
    return out


# entries of .tak/difftest/ that are no glue: tak's own (tak/core/owned.py: results, the source copy and check, the
# reviews, reach), the reviewers' drafts, and the cases and inputs themselves
NOT_GLUE = (*owned.below("difftest"), "draft", "cases", "corpus")


def glue_files(ws: Workspace) -> tuple[list[Path], list[Path]]:
    """The files of the harness an agent wrote that are no case and no input: config.json, the
    twins (twins/), the drivers and the helper scripts its commands run under
    .tak/difftest/ (a driver in target/ is the fixers' to edit already). (every one, the ones only the target side
    reads: a driver named on the target side alone)."""
    d = dt_dir(ws)
    out: set[Path] = set()
    for p in sorted(d.iterdir()) if d.is_dir() else []:
        if p.name.startswith(NOT_GLUE):
            continue
        out |= {p} if p.is_file() else {x for x in p.rglob("*") if x.is_file()} if p.is_dir() else set()
    root = d.resolve()
    sides: dict[str, set[Path]] = {s: set() for s in DRIVER_SIDES}
    for p in programs(config_or_empty(ws)).values():
        for side, fs in driver_files(ws, p).items():
            sides[side] |= {f for f in fs if f.is_relative_to(root)}
    out = {p.resolve() for p in out} | sides["source"] | sides["target"]
    return sorted(out), sorted(sides["target"] - sides["source"])


def _text_file(p: Path) -> bool:
    """A file of a driver's folder worth reading: text (a built program or a cache in it is not code)."""
    try:
        return p.is_file() and b"\0" not in p.read_bytes()[:4096]
    except OSError:
        return False


def driver_problems(ws: Workspace, cfg: dict, sides: tuple[str, ...] = DRIVER_SIDES, built: bool = True) -> list[str]:
    """Each driver program says where its code is on each side (`driver`): tak holds the source side's files from
    there (tak/testing/diff/sourceside.py) and the report names them. A program that is no driver may leave it out.
    `sides` ("source"): the check of the source side alone: its "source" list alone is asked for, the target side
    adds "target". `built` False: asked before the source copy is built, so a file named inside the copy is not
    missed yet."""
    out = []
    both = set(sides) == set(DRIVER_SIDES)
    copy = source_copy(ws)
    for name, p in programs(cfg).items():
        if not isinstance(p, dict):
            continue
        d = p.get("driver")
        if d is None:
            if _is_driver(p) or (not both and p.get("api_dump")):
                out.append(f'program `{name}` is a driver written for this measure: say where its code is in "driver": '
                           + ('{"source": ["<file or folder/>", ...], "target": ["<file or folder/>", ...]} (absolute, or '
                              "relative to the run folder; the same file on both sides when one driver is built against "
                              "both libraries)" if both else
                              '{"source": ["<file or folder/>", ...]} (absolute, or relative to the run folder); '
                              "the target side adds \"target\""))
            continue
        if not (isinstance(d, dict) and all(isinstance(d.get(s), list) and d[s]
                                            and all(isinstance(x, str) for x in d[s]) for s in sides)):
            out.append(f'program `{name}`: "driver" is {{"source": [<paths>], "target": [<paths>]}}, each a non-empty '
                       "list of files or folders (absolute, or relative to the run folder)"
                       + ("" if both else "; the source side gives \"source\", the builder of the target side adds "
                                          "\"target\""))
            continue
        for s in sides:
            for f in d[s]:
                if driver_path(ws, f) is None and (built or not _under(ws, f, copy)):
                    out.append(f"program `{name}`: driver {s} file `{f}` is not there (absolute, or relative to "
                               f"{ws.root})")
    return out


def copy_mark_path(ws: Workspace) -> Path:
    """What tak's copy of the old code was built from, and what it was once built: {"key": side_key, "tree": the
    copy's files, each with its size and time (_tree_mark), "copy": where it is (a build may write that path into
    what it makes: the copy of a cloned run is built again in its own place)}. Written when a copy is built with
    every source program there, removed before a copy is made again. Its name starts with source_copy: tak's
    (tak/core/owned.py)."""
    return dt_dir(ws) / "source_copy.key"


def _copy_stands(ws: Workspace, cfg: dict, key: str) -> bool:
    """The copy is the one tak built from this old side, and nothing wrote in it since: the same key, every source
    program there, and each file as the build left it. A copy anyone wrote in (an agent, a corpus input command,
    an old program that keeps a cache beside itself) is made again, as every copy was before."""
    copy = source_copy(ws)
    try:
        m = read_json(copy_mark_path(ws), default={})
    except ValueError:
        m = {}
    if not (isinstance(m, dict) and m.get("key") == key and m.get("copy") == str(copy.resolve()) and copy.is_dir()):
        return False
    if any(not p.get("source") or not (copy / p["source"]).exists() for p in programs(cfg).values()):
        return False
    return m.get("tree") == _tree_mark(copy)


def build(ws: Workspace, sides: tuple[str, ...] = DRIVER_SIDES) -> dict:
    """Both sides built and their programs there; `sides` ("source",): the old side alone (the check of the source
    side's unit, tak/testing/diff/sourceside.py: no target command runs, no target program is asked for).
    The copy of the old code and its build are kept from one call to the next while the old side is the same
    (`side_key`: what the kept answers stand on too) and the copy is as its build left it (`_copy_stands`); the
    source step then says `kept`. Every harness check and every round copied the old code and built it again: on
    a C++ repo with a copy of 156 MB that was the whole cost of a check that changed nothing."""
    cfg = config(ws)
    key = side_key(ws, cfg)
    stands = _copy_stands(ws, cfg, key)
    t0 = time.monotonic()
    copy = source_copy(ws)
    if not stands:
        copy_mark_path(ws).unlink(missing_ok=True)
        sandbox.copy(ws, copy)                                # writable: the source's files are read-only while locked
        copy_twins(ws, copy)                                # twins call the old code: in the copy
    copied = round(time.monotonic() - t0, 1)                # its time is said (0.0: the copy was kept)
    out = {}
    for side, cwd, cmd in (("source", copy, cfg.get("source_build", "")),
                           ("target", ws.target, cfg.get("target_build", ""))):
        if not cmd or side not in sides:
            out[side] = {"ok": True, "skipped": True}
            continue
        if side == "source" and stands:
            out[side] = {"ok": True, "kept": True, "seconds": 0.0}
            continue
        lock = ws.lock("build") if side == "target" else contextlib.nullcontext()
        t0 = time.monotonic()
        with lock:
            r = run(cmd, cwd=cwd, shell=True, timeout=3600)
        rec = logs.save(ws, "difftest", "diff:build", cmd=cmd, exit=r.returncode, stdout=r.stdout,
                        stderr=r.stderr) if r.returncode != 0 else None
        out[side] = {"ok": r.returncode == 0, "tail": logs.excerpt(r.stdout + r.stderr, 3000, rec, ws),
                     "seconds": round(time.monotonic() - t0, 1),
                     **({"log": rec["id"]} if rec and rec.get("id") else {})}
    missing = []
    for name, prog in programs(cfg).items():
        if not prog.get("source") or not (copy / prog["source"]).exists():
            missing.append(f"source program {name}: {prog.get('source')}")
        if "target" in sides and (not prog.get("target") or not (ws.target / prog["target"]).exists()):
            missing.append(f"target program {name}: {prog.get('target')}")
    if not stands and out["source"]["ok"] and not any(m.startswith("source program") for m in missing):
        write_json(copy_mark_path(ws), {"key": key, "tree": _tree_mark(copy), "copy": str(copy.resolve())})
    ok = all(v["ok"] for v in out.values()) and not missing
    return ws.write_receipt("difftest", "build", ok, {"steps": out, "missing": missing, "copy_seconds": copied},
                            advice=False)


DEFAULT_COMPARE = ("stdout", "exit_code")
FIELDS = ("stdout", "stderr", "exit_code")      # what a run has, so what a case's or a corpus entry's `compare` may name
FILE = "file:"            # a compared field that is a file the program writes in the case's folder: file:<path>
WROTE_SHOWN = 20          # paths a run's `wrote` keeps
WALK_MAX = 2000           # entries of a case's folder looked at for what a run wrote


def expect_files(c: dict) -> list[str]:
    """The files a case or a corpus entry compares, besides its streams (paths in the case's folder; a folder ends in
    `/`)."""
    fs = c.get("expect_files") if isinstance(c, dict) else None
    return [f for f in fs if isinstance(f, str) and f.strip()] if isinstance(fs, list) else []


def compared(c: dict) -> list[str]:
    """What a case or a corpus entry compares: its `compare` streams, and `file:<path>` for each of `expect_files`."""
    return [*c.get("compare", DEFAULT_COMPARE), *(FILE + f for f in expect_files(c))]


def view(c: dict, o: dict) -> dict:
    """What a case compares of a run: its compared fields, each after the case's `normalize` rules."""
    rules = c.get("normalize")
    return {f: normalize.apply(o[f], rules) for f in compared(c)}


def compare_problems(c: dict, where: str) -> list[str]:
    """`compare` of a case or a corpus entry names fields a run has (a file the program writes is `expect_files`'s to
    name). Another name is a field no run has: `view` cannot read it, and two runs that both lack it would compare
    equal."""
    v = c.get("compare", list(DEFAULT_COMPARE))
    ok = isinstance(v, list) and all(isinstance(f, str) and f in FIELDS for f in v)
    return [] if ok else [f"{where}: compare must be among {list(FIELDS)}"]


def expect_files_problems(c: dict, where: str) -> list[str]:
    fs = c.get("expect_files")
    if fs is None:
        return []
    if not (isinstance(fs, list) and all(isinstance(f, str) and f.strip() for f in fs)):
        return [f"{where}: expect_files must be a list of paths in the case's folder (a folder ends in `/`)"]
    bad = [f for f in fs if Path(f).is_absolute() or ".." in Path(f).parts]
    return [f"{where}: expect_files {bad} must be relative paths in the case's folder, without `..`"] if bad else []


def _read_out(p: Path, cap: int) -> str | None:
    """A file the program wrote, as text (bytes that are not UTF-8 kept, as in stdout): a folder is each of its files
    under a `=== <path> ===` line; None when it was not written."""
    def one(f: Path) -> str:
        with f.open("rb") as h:
            b = h.read(cap + 1)
        return octets.decode(b[:cap]) + (f"\n<cut: over {cap} bytes>" if len(b) > cap else "")
    if p.is_file():
        return one(p)
    if p.is_dir():
        return "".join(f"=== {f.relative_to(p)} ===\n{one(f)}\n" for f in sorted(p.rglob("*")) if f.is_file())
    return None


def _snapshot(root: Path) -> dict[str, tuple[int, int]]:
    out = {}
    try:
        for n, p in enumerate(root.rglob("*")):
            if n >= WALK_MAX:
                break
            if p.is_file() and not p.is_symlink():
                st = p.stat()
                out[str(p.relative_to(root))] = (st.st_size, st.st_mtime_ns)
    except OSError:                  # a file the program left half-removed, a folder it made unreadable
        pass
    return out


def _wrote(root: Path, before: dict, listed: list[str]) -> list[str]:
    """The files of the case's folder a run wrote (new, or changed: an input rewritten in place), but those the case
    compares."""
    def compared(rel: str) -> bool:
        return any(rel == f.rstrip("/") or rel.startswith(f.rstrip("/") + "/") for f in listed)
    after = _snapshot(root)
    return sorted(r for r, s in after.items() if before.get(r) != s and not compared(r))[:WROTE_SHOWN]


NO_FILE = "<no file written>"


def show(v) -> str:
    """A compared field for a reader: a file not written says so."""
    return NO_FILE if v is None else octets.show(v)


def exec_case(prog: Path, case: dict, base_env: dict | None = None, max_output: int | None = None) -> dict:
    """One run of a case; `max_output`: bytes of one stream before it is stopped (util.CASE_OUTPUT_MAX). Each of the
    case's `expect_files` is read into `file:<path>` (None: not written); `wrote` lists the other files the run wrote
    in the case's folder (tak/testing/diff/reach.py counts them: a result nobody compares)."""
    listed = expect_files(case)
    with tempfile.TemporaryDirectory(prefix="tak-dt-") as tmp:
        root = Path(tmp)
        try:
            write_files(root, case.get("files"))
            stdin = octets.unpack(case.get("stdin"))
            before = _snapshot(root)
        except (OSError, ValueError) as e:
            return {"stdout": "", "stderr": str(e), "exit_code": "exec_error", **{FILE + f: None for f in listed}}
        out = run_case([str(prog), *case.get("args", [])], cwd=tmp, input=stdin, timeout=case.get("timeout", 10),
                       max_output=max_output, env={**os.environ, **(base_env or {}), **(case.get("env") or {})})
        if answers.no_run(out):
            return {**out, **{FILE + f: None for f in listed}}
        for f in listed:
            try:
                out[FILE + f] = _read_out(root / f, max_output or CASE_OUTPUT_MAX)
            except OSError as e:
                out[FILE + f] = f"<not readable: {e}>"
        if w := _wrote(root, before, listed):
            out["wrote"] = w
        return out


def write_files(root: Path, files: dict | None) -> None:
    """A case's `files` into its folder, each as text or as bytes ({"b64"}/{"hex"}: tak/core/octets.py)."""
    for rel, content in (files or {}).items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(octets.encode(octets.unpack(content)))


def round_cases(ws: Workspace, n: int) -> dict:
    """Test round n's difftest run: the cases of a harness that passed its check (or was taken after its tries);
    a harness that did not is not run: its answers were not checked against two runs of the
    old code, so a round would measure against an unchecked oracle. The round's results say so, and the warnings
    book has one line a round. Under the copy's lock (LOCK): the harness check it may run rebuilds the copy."""
    with ws.lock(LOCK):
        return _round_cases(ws, n)


def _round_cases(ws: Workspace, n: int) -> dict:
    out = results_path(ws, n)
    if out.exists() or not active(ws) or ws.is_done("tests", "difftest.harness") \
            or ws.receipt("tests", "difftest.harness") is None:    # never checked: the rounds run what is there
        return run_cases(ws, n)
    if (ws.receipt("tests", "difftest.harness") or {}).get("blocked_by") == "target build":
        # not at the top: tak.testing.diff.harnesscheck imports this file
        from tak.testing.diff.harnesscheck import verify_harness
        # Recheck the harness once a round can build the target.
        r = verify_harness(ws)
        if r.get("ok"):
            return run_cases(ws, n)
        trust.record(ws, "testfix", f"difftest.recheck_{n}",
                     [f"round {n}: the harness, blocked by the target build in the tests phase, checked again: "
                      + "; ".join(str(e)[:300] for e in r.get("errors") or [])[:600]],
                     next="its cases are not run this round", kind="testfix.difftest_rechecked")
    why = "the difftest harness is not verified: its cases are not run"
    trust.record(ws, "testfix", f"difftest.round_{n}", [why], not_run=True,
                 next="the round measures with the translated tests (and kept suites, acceptance) only",
                 kind="testfix.difftest_not_run")
    data = empty_results(skipped=why)
    write_json(out, data)
    return data


def run_cases(ws: Workspace, n: int, out: Path | None = None) -> dict:
    """Test round n's difftest cases (into `out` instead: a run outside the rounds, donecheck.recheck). Under the copy's
    lock (LOCK): it rebuilds the copy, then runs the old programs from it."""
    with ws.lock(LOCK):
        return _run_cases(ws, n, out)


def _run_cases(ws: Workspace, n: int, out: Path | None) -> dict:
    """`did` in the results: what the run did and how long each part took, as the harness check's receipt says it
    (tak/testing/diff/harnesscheck.py _harness_runs): the seconds of the copy of the old code, the two builds, the cases and
    the corpus, and how many cases asked the old program (`run`). One round held the old code's copy for 398
    seconds and its one number, the round's `difftest` seconds, could not say what share the old code took."""
    out = out or results_path(ws, n)
    if out.exists():
        return read_json(out)
    if not active(ws):
        data = empty_results(skipped="no difftest config")
        write_json(out, data)
        return data
    b = build(ws)
    secs = {"copy": b.get("copy_seconds"),
            **{f"{side}_build": st["seconds"] for side, st in b["steps"].items() if "seconds" in st}}
    if not b["ok"]:
        data = empty_results(build_error=b, did={"seconds": secs})
        write_json(out, data)
        return data
    count: dict = {}

    def go(env):
        t0 = time.monotonic()
        d = _run_all(ws, config(ws), env, count)
        secs["cases"] = round(time.monotonic() - t0, 1)
        t0 = time.monotonic()
        c = _corpus(ws, env, out)
        if c:
            secs["corpus"] = round(time.monotonic() - t0, 1)
        return {**d, **c}
    data = {**with_stubs(ws, go), "did": {"seconds": secs, "cases": count}}
    write_json(out, data)
    return data


def _corpus(ws: Workspace, env: dict, out: Path) -> dict:
    """The big input corpus (tak/testing/diff/corpus.py) on the target: {"corpus": its summary and groups}, {} without one."""
    # not at the top: tak.testing.diff.corpus imports this file
    from tak.testing.diff import corpus
    c = corpus.run_round(ws, env, out.parent / f"{out.stem}.corpus")
    return {"corpus": c} if c is not None else {}


def with_stubs(ws: Workspace, fn):
    cfg = config(ws)
    if cfg.get("stub_server"):
        with StubServer(dt_dir(ws) / "stubs") as srv:
            return fn({k: str(v).format(port=srv.port) for k, v in cfg["stub_server"].get("env", {}).items()})
    return fn({})


def check_path(ws: Workspace) -> Path:
    return dt_dir(ws) / "source_check.json"


def _sha(c: dict) -> str:
    return json_sha(c, 16)


class _SourceRuns:
    """The runs of one source check on the old programs: what it measured so far (`fresh`: (case id, its hash) -> the
    row), and its counts (`count`: cases run now, cases taken from a check before, cases measured again alone)."""

    def __init__(self, ws: Workspace, progs: dict):
        self.ws, self.progs, self.copy = ws, progs, source_copy(ws)
        self.count = {"run": 0, "kept": 0}
        self.fresh: dict[tuple[str, str], dict] = {}

    def pair(self, c: dict, name: str, env) -> tuple[dict, dict, str | None]:
        """The case's two runs on the source, and their state (None: one answer)."""
        prog = self.copy / self.progs[name]["source"]
        present(prog)
        s1, s2 = exec_case(prog, c, env), exec_case(prog, c, env)
        state = answers.state_of(s1, s2, lambda o: view(c, o))
        if state == "did_not_run":
            present(prog)
        return s1, s2, state

    def settled(self, c: dict, name: str, s1: dict, env) -> dict:
        """What a check counts of a case that gave one answer (what `last` changes is not in it: the next check
        may be the last one)."""
        fields, rules = compared(c), c.get("normalize")
        why = ""
        if gone := normalize.erased(s1, rules, fields):
            kind, why = normalize.ERASED, normalize.erased_why(gone)
        elif kind := _standin_passes(self.ws, c, s1, env):
            why = f"its compared fields match the source's when `{name}` is replaced by {standin.WHAT[kind]}"
        return {"failed": isinstance(s1["exit_code"], int) and s1["exit_code"] != 0,
                "wrote": list(s1.get("wrote") or []),
                "missing": [f for f in expect_files(c) if s1.get(FILE + f) is None],
                **({"weak": kind, "why": why} if kind else {}), "ans": _ans(c, s1)}

    def measure(self, c: dict, name: str, env) -> dict:
        """What the case gives on the source, run alone, as a row of the part file: its record when it gave no one
        answer, else what a check counts of it."""
        s1, s2, state = self.pair(c, name, env)
        if state is not None:
            return {"rec": {"id": c["id"], "sha": _sha(c), **answers.unsettled(
                self.ws, "difftest", answers.log_key("diff", c["id"]), state, s1, s2, unit="difftest.harness",
                cmd=" ".join([self.progs[name]["source"], *map(str, c.get("args", []))]))}}
        return self.settled(c, name, s1, env)

    def beside(self, c: dict, name: str, env) -> tuple[dict | None, dict]:
        """The case run while other cases run (a thread of the pool; nothing here writes a file of the run or takes
        a lock of it): (what `settled` says, its first run), or (None, ...) when it gave no one answer there."""
        s1, _, state = self.pair(c, name, env)
        return (self.settled(c, name, s1, env) if state is None else None), s1

    def add(self, c: dict, part: dict) -> None:
        self.fresh[c["id"], _sha(c)] = row = {"id": c["id"], "sha": _sha(c), **part}
        _row_add(self.ws, row)         # as it comes: a check stopped before its end goes on from there
        self.count["run"] += 1

    def measured(self, need: list[tuple[dict, str]], env) -> None:
        """The cases to measure, `jobs` at a time (the corpus's: TAK_CORPUS_JOBS, config tests.jobs, one per CPU);
        with one job, one after another. One by one is slow when each run of the old program starts an interpreter
        and loads its libraries.
        A case run beside others may give another answer than alone (two cases on one port, one file outside the
        case's folder), so only a clean row is taken from there: one answer, the old program exiting 0, not weak,
        every listed file written. All else is what an agent is told, and is measured with the case alone: no
        answer (flaky, did not run) by `measure`, as before; an exit other than 0, a weak case or a missing file
        by one more run alone, and by `measure` when that run answers otherwise."""

        # not at the top: tak.testing.diff.corpus imports this file
        from tak.testing.diff import corpus
        k = corpus.jobs(self.ws)
        if k == 1 or len(need) < 2:
            for c, name in need:
                self.add(c, self.measure(c, name, env))
            return
        again, gone = [], None
        ex = ThreadPoolExecutor(k)
        try:
            futs = {ex.submit(self.beside, c, name, env): n for n, (c, name) in enumerate(need)}
            for f in as_completed(futs):
                c, name = need[futs[f]]
                try:
                    part, s1 = f.result()
                except CopyGone as e:  # the runs under way end before it leaves: no row is measured after it
                    gone = e
                    break
                if part is not None and not (part["failed"] or part["missing"] or part.get("weak")):
                    self.add(c, part)
                else:
                    again.append((futs[f], part, s1))
        finally:
            ex.shutdown(wait=True, cancel_futures=True)
        if gone is not None:
            raise gone
        for n, part, s1 in sorted(again, key=lambda x: x[0]):
            c, name = need[n]
            self.count["alone"] = self.count.get("alone", 0) + 1
            if part is not None:
                prog = self.copy / self.progs[name]["source"]
                present(prog)
                if _src_hash(exec_case(prog, c, env), c) == _src_hash(s1, c):
                    self.add(c, part)
                    continue
            self.add(c, self.measure(c, name, env))


def source_check(ws: Workspace, last: bool = False, stats: dict | None = None) -> tuple[list[str], list[str]]:
    """Every case twice on the (built) source copy. A case whose two runs differ in what it compares
    (`flaky`), or that could not start or never ended both times (`did_not_run`), is not an answer: both runs are saved
    (`tak show source:diff:<id>`) and the harness-builder fixes it or answers it in the config's `cannot_run`
    (tak/testing/answers.py); `last`: its tries are used up, so a case not answered is left out of each round as
    unanswered. A case with one answer is tried with each stand-in (weak), and counted per program (`ran`), with
    those where the old code failed (`fails`, tak/testing/diff/reach.py). Written to source_check.json; a case that
    did not give one answer, unchanged on the same build since the last check, is not run again (its log stands).
    What each case gave is written as it comes (`rows_path`) and kept once the check ended: the next check runs
    only the cases that are new or changed, while the old side is the same (`side_key`); a check stopped before
    its end (a background `tak verify harness` is stopped after 10 minutes) goes on from there the next time.
    `stats`: filled with how many cases this check ran on the old program (`run`) and how many it took from what a
    check before it gave (`kept`); `alone`, when there are some: those of `run` measured again with nothing else
    running (`_SourceRuns.measured`).
    (the named checks' errors, the weak cases' problems)"""
    cfg = config(ws)
    progs = programs(cfg)
    bsha = _check_sha(cfg)
    prior = read_json(check_path(ws), default={}) or {}
    old = (prior.get("cases") or {}) if prior.get("build_sha") == bsha else {}
    key = side_key(ws, cfg)
    done = _rows(ws, key)
    m = _SourceRuns(ws, progs)
    used: dict[str, str] = {}          # case id -> its row as it is kept (the text: answers.settle writes into recs)

    counted: dict[str, dict] = {"ran": {}, "fails": {}, "wrote": {}}   # per program: settled cases, the old code
                                                                         # failing, files written no case compares

    unwritten: list[str] = []          # a listed file the old program did not write: back while tries are left

    def go(env):
        recs, weak, ran, checked = {}, [], set(), {}
        named = [(c, program_of(c, progs)) for c in cases(ws)]
        named = [(c, name) for c, name in named if name in progs]

        def stands(c: dict) -> bool:
            """The same case on the same build that gave no one answer: its two runs and log stand."""
            o = old.get(c["id"])
            return bool(o and o.get("sha") == _sha(c) and o.get("state"))

        def kept(c: dict) -> dict | None:
            """The case's row of a check before; not one that says the case gave an answer and does not hold it
            (a row written before rows kept answers: measured once more)."""
            row = done.get(c["id"])
            return row if row and row.get("sha") == _sha(c) and ("rec" in row or "ans" in row) else None
        m.measured([(c, name) for c, name in named if not stands(c) and kept(c) is None], env)
        for c, name in named:
            ran.add(c["id"])
            checked[c["id"]] = _sha(c)
            if stands(c):
                recs[c["id"]] = {k: v for k, v in old[c["id"]].items() if k != "left_out"}
                m.count["kept"] += 1
                if row := kept(c):
                    used[c["id"]] = json.dumps(row)
                continue                                                  # stand (an answer cites that log)
            row = m.fresh.get((c["id"], _sha(c)))
            if row is None:
                row = kept(c)
                m.count["kept"] += 1
            used[c["id"]] = json.dumps(row)
            if "rec" in row:
                recs[c["id"]] = row["rec"]
                continue
            counted["ran"][name] = counted["ran"].get(name, 0) + 1
            counted["fails"][name] = counted["fails"].get(name, 0) + int(bool(row["failed"]))
            for w in row["wrote"]:
                counted["wrote"].setdefault(name, {})[w] = counted["wrote"].get(name, {}).get(w, 0) + 1
            if not last:
                unwritten.extend(f"case {c['id']}: expect_files `{f}`: the old program wrote no such file in this "
                                 "case (a wrong path? list what this case's run writes, in its folder)"
                                 for f in row["missing"])
            if kind := row.get("weak"):      # kept with its record: a round reads it there and runs no stand-in again
                why = row["why"]
                recs[c["id"]] = {"id": c["id"], "sha": _sha(c), "weak": kind, "why": f"weak: {why}"}
                if not last:
                    weak.append(checks.fail(ws, "diff.normalize", c["id"], f"case {c['id']}: weak: {why}",
                                            unit="difftest.harness") if kind == normalize.ERASED
                                else f"case {c['id']}: weak: {why}")
        return recs, weak, ran, checked
    recs, weak, ran, checked = with_stubs(ws, go)
    if stats is not None:
        stats.update(m.count)
    _rows_keep(ws, key, used)          # before answers.settle: it writes `left_out` into the records of `recs`
    crs = cfg.get("cannot_run")
    probs = answers.shape_problems(crs)
    if not probs:
        uns = {i: r for i, r in recs.items() if r.get("state")}      # a weak case gave an answer: it is not answered
        probs = answers.settle(ws, "diff", [e for e in crs or [] if isinstance(e, dict)], uns, ran, "difftest",
                               unit="difftest.harness", full=True, last=last,
                               fix="its args, files, `normalize` or `timeout`; a source program that cannot start "
                                   "needs a #! line and the exec bit, or a wrapper script, set by source_build",
                               every="both runs of each: `tak show source:diff:<id>`")
    write_json(check_path(ws), {"at": now(), "build_sha": bsha, "cases": recs, "checked": checked, **counted})
    return probs, (weak + [standin.HOW] if weak else []) + unwritten


def rows_path(ws: Workspace) -> Path:
    """What each case gave on the old side: a first line with what the rows depend on ({"key"}: side_key), then one
    row per case as it is run. Kept from one check to the next: without it, every `tak verify harness` runs all
    cases twice again, even when no case and nothing of the old side changed. Its name
    starts with source_check.json, so it is tak's (tak/core/owned.py) and no glue (it is not in its own key)."""
    return dt_dir(ws) / "source_check.json.rows"


KEPT_FORMAT = 1            # how a kept answer of the old side is stored (these rows, the corpus's raw answers)


def deflate(text: str) -> str:
    """A kept answer's JSON text as a store keeps it (KEPT_FORMAT): zlib, then base64."""
    return base64.b64encode(zlib.compress(text.encode("ascii"))).decode("ascii")


def inflate(z: str):
    """The JSON value `deflate` kept (ValueError, zlib.error or TypeError when `z` is no such text)."""
    return json.loads(zlib.decompress(base64.b64decode(z)))


def _tree_mark(root: Path) -> str:
    """The old code's tree as one hash: each file's path, size and time, not its bytes (the copy made at every
    check reads them all anyway; this walk is far cheaper). In a run the source is locked, so the mark stands."""
    h = hashlib.sha256()
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if d != ".git")
        for fn in sorted(fns):
            f = os.path.join(dp, fn)
            try:
                st = os.lstat(f)
            except OSError:
                continue
            h.update(f"{os.path.relpath(f, root)}\0{st.st_size}\0{st.st_mtime_ns}\n".encode(errors="surrogateescape"))
    return h.hexdigest()[:16]


def side_key(ws: Workspace, cfg: dict) -> str:
    """What every answer of the old side depends on beyond its own case or corpus run: the source copy's build, the
    stubs, each program's source path (in order: a case that names none runs the first), tak's rules and stand-ins,
    the old code's tree, and every file of the source side with its exec bit (the twins, the drivers' source files
    wherever they are, the helper scripts: fixed, every kept answer is stale). Nothing of the target side is in it:
    a fix to one path of the target side's driver must not record the whole corpus from the old code again. The
    cases are not in it: each row holds its case's hash."""
    files = set(sourceside.side_files(ws))
    for p in programs(cfg).values():
        files |= set(driver_files(ws, p).get("source") or [])
    d, cs = dt_dir(ws).resolve(), (dt_dir(ws) / "cases").resolve()
    side = []
    for f in sorted(files):
        if f.resolve().parent == cs or not f.is_file():
            continue
        rel = f.relative_to(d).as_posix() if f.is_relative_to(d) else str(f)
        side.append([rel, file_sha(f), bool(f.stat().st_mode & 0o111)])
    return _sha({"format": KEPT_FORMAT, "check": _check_sha(cfg), "standins": sorted(standin.KINDS), "side": side,
                 "tree": _tree_mark(ws.source)})


def _rows_read(ws: Workspace, key: str) -> tuple[dict[str, dict] | None, str]:
    """({case id: row} of the checks before with the same key, None when the file is of another key or not there;
    the file's text). It writes nothing: a round reads the rows with it."""
    p = rows_path(ws)
    text = p.read_text(errors="surrogateescape") if p.is_file() else ""
    lines = json_lines(text)
    try:
        head = json.loads(lines[0])
    except ValueError:
        head = {}
    if not (isinstance(head, dict) and head.get("key") == key):
        return None, text
    rows = {}
    for line in lines[1:]:
        try:
            row = json.loads(line)
        except ValueError:          # the line being written when the check was stopped
            continue
        if isinstance(row, dict) and "id" in row:
            rows[row["id"]] = row
    return rows, text


def _rows(ws: Workspace, key: str) -> dict[str, dict]:
    """{case id: row} of the checks before with the same key; else the rows file starts again, empty."""
    p = rows_path(ws)
    rows, text = _rows_read(ws, key)
    if rows is not None:
        if not text.endswith("\n"):
            with open(p, "a") as fh:
                fh.write("\n")
        return rows
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"key": key}) + "\n")
    return {}


# The old program's answer to a case, kept in the case's row for the rounds (`ans`). Over this many characters of
# JSON it is not kept (`ans` null) and each round asks the old program, as every round did for every case before.
ANSWER_KEPT_MAX = 4 << 20


def _ans(c: dict, s1: dict) -> str | None:
    """What the old program answered, as a row keeps it: the fields the case compares, of its first run, as they
    came (before `normalize`: a round applies the rules, and shows a fixer the whole text); None when too big."""
    text = json.dumps({f: s1.get(f) for f in compared(c)})
    if len(text) > ANSWER_KEPT_MAX:
        return None
    return deflate(text)


def _answer(row: dict | None, c: dict) -> dict | None:
    """The answer a row keeps for the case as it is now ({field: value}); None when it keeps none."""
    if not row or row.get("sha") != _sha(c) or not row.get("ans"):
        return None
    try:
        a = inflate(row["ans"])
    except (ValueError, zlib.error, TypeError):
        return None
    return a if isinstance(a, dict) and all(f in a for f in compared(c)) else None


def _row_add(ws: Workspace, row: dict) -> None:
    append_jsonl(rows_path(ws), row)


def _rows_keep(ws: Workspace, key: str, used: dict[str, str]) -> None:
    """A check that ended: the file holds the rows of the cases there are now, and no other (put in place at once)."""
    write_atomic(rows_path(ws), json.dumps({"key": key}) + "\n" + "".join(r + "\n" for r in used.values()))


def forget_kept(ws: Workspace) -> None:
    """Every kept answer of the old side dropped (the rows of the cases, the corpus's raw answers): a program left
    tak's copy while a check ran it, so nothing measured on that copy is taken for an answer."""
    # not at the top: tak.testing.diff.corpus imports this file
    from tak.testing.diff import corpus
    rows_path(ws).unlink(missing_ok=True)
    corpus.raw_path(ws).unlink(missing_ok=True)
    copy_mark_path(ws).unlink(missing_ok=True)      # nor is the copy itself kept: the next build makes it again


def _check_sha(cfg: dict) -> str:
    """What every case of a source check depends on in the config: the source copy's build, each program's source
    path (in order), the stubs, tak's rules. No key of the target side: the old code reads none of them."""
    progs = cfg.get("programs")
    listed = [[n, p.get("source") if isinstance(p, dict) else p] for n, p in progs.items()] \
        if isinstance(progs, dict) else progs
    return _sha({"source_build": cfg.get("source_build"), "programs": listed, "stub_server": cfg.get("stub_server"),
                 "norm": normalize.VERSION})


def weak_checked(ws: Workspace, cfg: dict) -> dict[tuple[str, str], bool]:
    """(case id, case sha) -> weak, for the cases the last source check ran on this build: a round reads the verdict
    there and runs no stand-in again."""
    d = read_json(check_path(ws), default={}) or {}
    if d.get("build_sha") != _check_sha(cfg):
        return {}
    recs = d.get("cases") or {}
    return {(i, sha): bool((recs.get(i) or {}).get("weak")) for i, sha in (d.get("checked") or {}).items()}


def left_out(ws: Workspace) -> dict[str, dict]:
    """case id -> its `left_out` ({kind, why}) from the last source check, for the cases whose definition is the
    same: an answer of `cannot_run`, or unanswered once the harness-builder's tries were used up."""
    d = read_json(check_path(ws), default={}) or {}
    shas = {c["id"]: _sha(c) for c in cases(ws)}
    return {i: r["left_out"] for i, r in (d.get("cases") or {}).items()
            if r.get("left_out") and shas.get(i) == r.get("sha")}


def exclusions(ws: Workspace) -> list[dict]:
    """The difftest cases left out, as rows of tak/testing/leftout.py: the source check's answers, unanswered and weak
    cases (for the cases as they are now), and what tak itself left out of the last round (flaky, did not run)."""
    d = read_json(check_path(ws), default={}) or {}
    shas = {c["id"]: _sha(c) for c in cases(ws)}
    recs = [r for i, r in (d.get("cases") or {}).items() if shas.get(i) == r.get("sha")]
    out = leftout.answer_rows(recs, "difftest", "difftest",
                              sourceside.UNIT if any(r.get("left_out") for r in recs) else None)
    if (r := leftout.round_of(ws, dt_dir(ws))) is not None:
        res = read_json(results_path(ws, r), default={}) or {}
        seen = {x["key"] for x in out}
        for kind, ids, why in (("flaky", res.get("flaky"), f"its two runs on the source differed in round {r}"),
                               ("did_not_run", res.get("source_did_not_run"),
                                f"the source program did not run in round {r}"),
                               ("weak", res.get("weak"), "it passes on a program that does nothing")):
            out += [leftout.row(i, "difftest", kind, why, "tak", "difftest", rule=True)
                    for i in ids or [] if i not in seen]
    return out


def _standin_passes(ws: Workspace, c: dict, src: dict, env: dict) -> str | None:
    """The stand-in a case passes with (its compared fields equal the source's `src`), or None."""
    fields, rules = compared(c), c.get("normalize")
    if normalize.erased(src, rules, fields):
        return normalize.ERASED

    def passes(prog: Path) -> bool:
        t = exec_case(prog, c, env)
        return all(normalize.apply(src[f], rules) == normalize.apply(t[f], rules) for f in fields)
    return standin.first(passes)


def _run_all(ws: Workspace, cfg: dict, env: dict, count: dict | None = None) -> dict:
    """Every case on the new program, against the old program's answer.
    A case whose answer the harness check kept (its row's `ans`, on the same old side: `side_key`) runs the new
    program first: when the two match, the old program is not asked (else each round asks it every case twice
    again, with nothing of the old side changed). A kept answer only ever says "matches": when the new program
    differs from it, the old program is run twice, as for a case with no kept answer, and the case is judged
    against that (its `expected`, its `src_h`, flaky or not running: tak/testing/recheck.py).
    The answer was measured at another time, maybe under another environment or stub port than the round's: a
    mismatch against it alone could be the old program's own change.
    A case the source check holds as having no answer (sent back by `check again`) is not read from its row.
    Not covered: a case that matches a kept answer the old program would not give any more stays a match.
    `count`: filled with how many cases asked the old program for want of a kept answer (`run`), matched their
    kept answer (`kept`), and asked it because the new program differed from the kept answer (`differed`)."""
    copy = source_copy(ws)
    progs = programs(cfg)
    matched, mism, flaky, no_start, weak = 0, [], [], [], []
    count = {} if count is None else count
    count.update(run=0, kept=0, differed=0)
    all_cases = cases(ws)
    answered = left_out(ws)                  # answered by the harness-builder (or not, in its tries): not run
    checked = weak_checked(ws, cfg)          # its weak verdict from the source check
    rows = _rows_read(ws, side_key(ws, cfg))[0] or {}
    unsettled = {i for i, x in ((read_json(check_path(ws), default={}) or {}).get("cases") or {}).items()
                 if isinstance(x, dict) and x.get("state")}
    for c in all_cases:
        if c["id"] in answered:
            continue
        name = program_of(c, progs)
        if name not in progs:
            mism.append({"id": c["id"], "field": "config", "detail": f"unknown program {name}"})
            continue
        if bad := compare_problems(c, f"case {c['id']}"):       # changed since the harness's check, which says it
            mism.append({"id": c["id"], "field": "config", "detail": bad[0]})
            continue
        fields = compared(c)
        rules = c.get("normalize")
        t = None
        kept = None if c["id"] in unsettled else _answer(rows.get(c["id"]), c)
        if kept is not None:
            w = checked.get((c["id"], _sha(c)))
            if w is None:
                w = bool(_standin_passes(ws, c, kept, env))
            if w:                                  # measures nothing (its builder's tries are used up)
                weak.append(c["id"])
                continue
            t = exec_case(ws.target / progs[name]["target"], c, env)
            if all(normalize.apply(kept[f], rules) == normalize.apply(t[f], rules) for f in fields):
                matched += 1
                count["kept"] += 1
                continue
        count["differed" if kept is not None else "run"] += 1
        s1 = exec_case(copy / progs[name]["source"], c, env)
        s2 = exec_case(copy / progs[name]["source"], c, env)
        state = answers.state_of(s1, s2, lambda o, c=c: view(c, o))
        if state:                                  # nothing to compare: left out (`late_items`, which tak/testing/recheck.py asks)
            (flaky if state == "flaky" else no_start).append(c["id"])
            continue
        w = checked.get((c["id"], _sha(c)))
        if w is None:                              # not in the last source check as it is now
            w = bool(_standin_passes(ws, c, s1, env))
        if w:                                      # measures nothing (its builder's tries are used up)
            weak.append(c["id"])
            continue
        if t is None:
            t = exec_case(ws.target / progs[name]["target"], c, env)
        diffs = [f for f in fields if normalize.apply(s1[f], rules) != normalize.apply(t[f], rules)]
        if diffs:
            exp, act, rec = answers.cut_outputs(ws, "difftest", f"diff:{c['id']}", {f: show(s1[f]) for f in diffs},
                                                {f: show(t[f]) for f in diffs})
            mism.append({"id": c["id"], "program": name, "args": c.get("args", []), "fields": diffs,
                         "src_h": _src_hash(s1, c), "expected": exp, "actual": act,
                         **({"log": rec["id"]} if rec and rec.get("id") else {})})
        else:
            matched += 1
    lo = {i: answers.kind_of(x) for i, x in answered.items() if i in {c["id"] for c in all_cases}}
    return {"total": len(all_cases) - len(flaky) - len(no_start) - len(weak) - len(lo), "matched": matched,
            "mismatches": mism, "flaky": flaky, "source_did_not_run": no_start, "weak": weak,
            **({"left_out": lo} if lo else {}), "at": now()}


def build_error_text(be) -> str:
    """A failed difftest build (the build receipt) as words: each failed step's output, the programs not made."""
    if not isinstance(be, dict):
        return str(be)
    out = [f"{side} build failed:\n{st.get('tail', '')}" for side, st in (be.get("steps") or {}).items()
           if isinstance(st, dict) and not st.get("ok")]
    if be.get("missing"):
        out.append(f"programs missing after the build: {be['missing']}")
    return "\n".join(out) or str(be)


def failures(ws: Workspace, n: int, router: Router | None = None) -> list[dict]:
    p = results_path(ws, n)
    if not p.exists():
        raise TakError(f"no difftest results for round {n}")
    data = read_json(p)
    if router is None:
        router = Router(ws, moduletree.tree(ws))
    items = []
    if data.get("build_error"):
        detail = logs.excerpt(build_error_text(data["build_error"]), 4000)
        items.append({"key": "diff:build", "kind": "difftest_build", "detail": detail,
                      "candidates": router.build(build_error_text(data["build_error"]), key="diff:build",
                                                 rank_text=detail)})
    for m in data.get("mismatches", []):
        key = f"diff:{m['id']}"
        text = f"{m.get('program', '')} {' '.join(map(str, m.get('args', [])))} {m.get('expected', '')}"
        items.append({"key": key, "kind": "difftest", **m, "candidates": router.rank(text, key=key)})
    # not at the top: tak.testing.diff.corpus imports this file
    from tak.testing.diff import corpus
    return items + corpus.failures(data, router)


# ---------------------------------------------------------------- the old code asked once more (recheck.py)
def _src_hash(o: dict, c: dict) -> str:
    """The source's answer to a case, as the round compares it (its compared fields after `normalize`)."""
    return _sha(view(c, o))


def late_items(ws: Workspace, r: int) -> list[dict]:
    """Cases that gave no answer on the source in round r (flaky, or did not run) but did at `verify harness` (they
    are left out of the round and only counted): asked once like a failure."""
    res = read_json(results_path(ws, r), default={}) or {}
    known = {i for i, x in (read_json(check_path(ws), default={}) or {}).get("cases", {}).items()
             if x.get("state") in ("flaky", "did_not_run")}
    return [{"key": f"diff:{i}", "kind": "difftest", "late": True, "src_h": "late"}
            for i in dict.fromkeys([*res.get("flaky", []), *res.get("source_did_not_run", [])]) if i not in known]


def source_recheck(ws: Workspace, items: list[dict], seen=None) -> dict[str, dict | str | None]:
    """A mismatch's case on the source copy once more: another answer than the one the item was judged against
    (its `src_h`) is unstable; a `late` item (no answer in the round) is run twice, and is unstable when the two runs
    give no answer now (answers.state_of: its state goes back with it). A run that gives nothing to compare is no
    verdict (recheck.NO_ANSWER). {key: None | NO_ANSWER | found}; `seen(key, verdict)` as each is known. It only
    runs the old programs from the copy: the copy's lock, shared (LOCK)."""
    with ws.lock(LOCK, shared=True):
        return _source_recheck(ws, items, seen)


def _source_recheck(ws: Workspace, items: list[dict], seen) -> dict[str, dict | str | None]:
    cfg = config(ws)
    progs = programs(cfg)
    copy = source_copy(ws)
    byid = {c["id"]: c for c in cases(ws)}
    out: dict[str, dict | str | None] = {it["key"]: None for it in items}
    if not copy.exists():
        return out

    def go(env):
        for it in items:
            cid = it["key"][len("diff:"):]
            c = byid.get(cid)
            name = program_of(c or {}, progs)
            if c is None or name not in progs or compare_problems(c, ""):
                continue
            prog = copy / progs[name]["source"]
            a = exec_case(prog, c, env)
            if it.get("late"):
                b = exec_case(prog, c, env)
                if st := answers.state_of(a, b, lambda o, c=c: view(c, o)):
                    out[it["key"]] = {"why": f"it gave no answer on the source ({st}), as in the round",
                                      "old": a, "new": b}
            elif answers.no_run(a):
                out[it["key"]] = NO_ANSWER
            elif it.get("src_h") and _src_hash(a, c) != it["src_h"]:
                exp = it.get("expected") or {}
                out[it["key"]] = {"why": "the source gave another answer when asked again",
                                  "old": {"stdout": str(exp.get("stdout", "")), "exit_code": exp.get("exit_code", ""),
                                          "stderr": ""},
                                  "new": a}
            if seen:
                seen(it["key"], out[it["key"]])
    with_stubs(ws, go)
    return out
