"""What the differential test never reaches: public functions no run calls, and programs the old code never fails
on.

The format of "reach" in .tak/difftest/config.json and what the measures count is SCHEMA below (`tak schema reach`):
the text for the agent that writes it. For who changes this code:
- A plan `api` row is tak/units/plan.py; a row's function is found by the symbols table
  (tak/testing/target/symbols.py) or by the name the report gives.
- What a measure finds is said once to the agent that builds the measure, when it hands in
  (tak/phases/measure/measure.py `measured`).
- Language-free: tak runs the agent's commands and reads `file, line, hits` or `file, name, hits`; which tool and how
  it prints is the profile's hint (`coverage`, the language profiles). Covers: a public function the plan maps that
  no case and no corpus run calls (one of two entry points of a source function, a validator, a lookup by name); a
  program whose error side no input reaches. Does not cover: a function that is called but with values that never
  show its fault; a public name the plan's `api` table does not have; a target with no coverage tool (the reason is
  in REPORT); which kind of error each side prints (nothing reads that); a method the report names without its type,
  where two types of one file have it (both count as reached).
"""

from __future__ import annotations

import re
from fnmatch import fnmatch
from pathlib import Path

from tak.boundary import design
from tak.core import evidence, logs
from tak.core.paths import under_module
from tak.core.util import now, one_line, read_json, rmtree, run, write_json
from tak.run import recipe
from tak.run.ws import Workspace
from tak.source import moduletree
from tak.testing.diff import corpus, difftest
from tak.testing.target import symbols
from tak.units import plan

# The format, as the agent that writes these files reads it: `tak schema <name>` prints this text (tak/testing/schemas.py).
# It names no file and no function of the kit. It is one of the words an agent reads: a change to it is measured
# first (the step run again 5 times, before and after). Notes for who changes the code are in the module docstring.
SCHEMA = r"""What the differential test never reaches: public functions no run calls, and programs the old code never fails
on.

Why: difftest compares the old code with the new on many inputs, through the programs of the harness (a CLI,
an api_dump driver). It compares only what those programs call, and only the answers the old code gives to those
inputs.

Two measures, once the harness passed (and again each time it changed), in one job (`tak verify tests
difftest.reach`), written to .tak/difftest/reach.json:
  reach   a library's harness says how to build its programs with the target's coverage tool (config.json):
            "reach": {"build": "<in target/: build the programs with coverage, to the same paths as target_build>",
                      "env": {"GOCOVERDIR": "{reach_dir}"},          # {reach_dir}: an empty folder tak makes
                      "report": "<in target/: print what ran>",
                      "reader": {"regex": "<named groups: file, line, end_line?, hits, or file, name, hits>"}
                                | {"cmd": "<reads the report on stdin, prints [{file, line, end_line?, hits}] or
                                            [{file, name, hits}] as JSON>"}},
            "not_called": {"<target name of a plan api row>": "<why no driver can call it>"}
          or "reach_none_reason": "<why the target's runs cannot be measured>". tak builds them so, runs every case
          and every recorded corpus run on the target only (no comparing), reads the report, and puts each plan `api`
          row against it: a row whose function (the target's own list of its items, or the name the report
          gives) has a line that ran is reached; one in a file the report lists with no line run is
          not reached; one the report does not list, or that is no function (a type, a constant), is not measured.
          Then the normal target_build again. A report where no line ran at all is a broken command, never "all
          reached". A target that does not build with target_build is not measured (no finding: not the harness's).
  errors  how many runs make the old code fail (an exit code that is a number other than 0), per program: the
          corpus's recorded runs (`ran`, `fails` of expected.json) and the hand-written cases (the same keys of
          source_check.json),
          counted when `tak verify harness` records them (no run of its own). A program with 0 has its error side never
          compared, unless its program in config.json says why in "no_errors_reason".
  files   the files the old code wrote in a case's folder that no case or corpus entry compares (`expect_files`),
          per program (`wrote` of expected.json and source_check.json, counted when `tak verify harness` runs them;
          no run of its own), unless the program's "files_not_compared": {"<glob>": "<why>"} answers them.
  direct  of each source function the plan maps to several target entries (a text and a bytes form: rows whose
          source is one name, a planner's note after it left out), the entries no driver's target code names. A run through another entry is not a caller.
What any of them finds is said once, when the measure is handed in (`tak verify master tests`); what is still
found at the last check is a warning line (`tests.entry_unreached`, a broken coverage
command too; `tests.error_side_unseen`; `tests.files_unread`) and REPORT.
"""

PHASE = "tests"
UNIT = "difftest.reach"
PLACE = "{reach_dir}"
REACH, DIRECT = "@reach", "@direct"           # the findings' keys that are no program (a program is any other key)
FILES = "@files:"             # + a program: the files its old code wrote that nothing compares
NAMES_SHOWN = 40              # names a brief or a dispatch line lists


def path(ws: Workspace) -> Path:
    return difftest.dt_dir(ws) / "reach.json"


def data_dir(ws: Workspace) -> Path:
    return difftest.dt_dir(ws) / "reach" / "data"


def active(ws: Workspace) -> bool:
    return difftest.active(ws)


def api_rows(ws: Workspace) -> list[dict]:
    """Return unique (target name, file) API rows from the plan, or [] when no plan exists.
    Exclude boundary-layer files and files outside the target language: those are not native library entry points."""
    try:
        rows = plan.api_entries(ws, moduletree.tree(ws))
    except Exception:  # noqa: BLE001                   # no plan (a run made before, a unit test)
        return []
    layer = _layer_files(ws)
    # a layer file's own folder, in a target whose module file keeps its parts there (the profile's module_dir:
    # Rust's src/bin/bridge.rs and src/bin/bridge/; PHP -> Rust, 94 rows of the bridge's dispatch.rs, one per PHP
    # name, next to the library's own). In any other target that folder is a package of its own.
    module_dir = bool(getattr(ws.profile.target, "module_dir", False))
    exts = tuple(getattr(ws.profile.target, "exts", None) or ())      # none known: every file is the target's
    seen, out = set(), []
    for r in rows:
        f = str(r["file"])
        k = (str(r["target"]), f)
        if k in seen or any(under_module(f, b, module_dir) for b in layer) or (exts and not f.endswith(exts)):
            continue
        seen.add(k)
        out.append(r)
    return out


def _layer_files(ws: Workspace) -> set[str]:
    try:
        return set(design.layer_files(ws))
    except Exception:  # noqa: BLE001                   # no boundary answer to read
        return set()


def wanted(ws: Workspace) -> bool:
    """The reach measure is asked of a library (the same rule as its api_dump driver) whose plan maps public names."""
    return corpus._is_library(ws) and bool(api_rows(ws))


# ---------------------------------------------------------------- the config (verify harness)
def config_problems(ws: Workspace, cfg: dict) -> list[str]:
    """The shape of `reach`, `not_called` and `no_errors_reason` (protocol: tak runs and reads them)."""
    out = []
    for name, p in difftest.programs(cfg).items():
        if isinstance(p, dict) and "no_errors_reason" in p and not (isinstance(p["no_errors_reason"], str)
                                                                     and p["no_errors_reason"].strip()):
            out.append(f"program `{name}`: \"no_errors_reason\" is a text: why no input can make the old code fail")
        nc = p.get("files_not_compared") if isinstance(p, dict) else None
        if nc is not None and not (isinstance(nc, dict) and all(isinstance(k, str) and k.strip() and isinstance(v, str)
                                                                and v.strip() for k, v in nc.items())):
            out.append(f"program `{name}`: \"files_not_compared\" is {{\"<glob of a path in the case's folder>\": "
                       "\"<why what the old code writes there is not behaviour>\"}")
    if not wanted(ws):
        return out
    r, why = cfg.get("reach"), str(cfg.get("reach_none_reason") or "").strip()
    if r is None:
        if not why:
            out.append(
                "this is a library: say how to measure which public functions the runs reach, in \"reach\": "
                '{"build": "<in target/: build the programs with the coverage tool, to the same paths as '
                'target_build>", "env": {"<VAR>": "{reach_dir}"}, "report": "<in target/: print what ran>", '
                '"reader": {"regex": "<named groups file, line, end_line?, hits (or file, name, hits)>"} or '
                '{"cmd": "<prints [{file, line, end_line?, hits}] as JSON>"}} (the format: `tak schema reach`; '
                "tak runs every case and corpus run with it, then names each plan api row no "
                "run reached); or why it cannot be done in \"reach_none_reason\"")
        return out + _not_called_problems(ws, cfg)
    if not isinstance(r, dict):
        return out + ["\"reach\" is {\"build\", \"env\"?, \"report\", \"reader\"}"]
    for k in ("build", "report"):
        if not (isinstance(r.get(k), str) and r[k].strip()):
            out.append(f"reach.{k}: a command (run in target/)")
    if "env" in r and not (isinstance(r["env"], dict) and all(isinstance(v, str) for v in r["env"].values())):
        out.append("reach.env: {\"<VAR>\": \"<text>\"} ({reach_dir} is filled with an empty folder)")
    rd = r.get("reader")
    if isinstance(rd, dict) and isinstance(rd.get("regex"), str):
        try:
            gs = set(re.compile(rd["regex"]).groupindex)
        except re.error as e:
            out.append(f"reach.reader.regex does not compile: {e}")
        else:
            if not ({"file", "hits"} <= gs and ({"line"} & gs or {"name"} & gs)):
                out.append(f"reach.reader.regex needs the named groups file, hits and line (or name); it has {sorted(gs)}")
    elif not (isinstance(rd, dict) and isinstance(rd.get("cmd"), str) and rd["cmd"].strip()):
        out.append("reach.reader: {\"regex\": \"...\"} or {\"cmd\": \"...\"}")
    return out + _not_called_problems(ws, cfg)


def _not_called_problems(ws: Workspace, cfg: dict) -> list[str]:
    nc = cfg.get("not_called")
    if nc is None:
        return []
    if not isinstance(nc, dict) or not all(isinstance(v, str) and v.strip() for v in nc.values()):
        return ["\"not_called\" is {\"<target name of a plan api row>\": \"<why no driver can call it>\"}"]
    names = {str(r["target"]) for r in api_rows(ws)}
    return [f"not_called `{k}` is not the target name of a plan api row" for k in nc if k not in names]


# ---------------------------------------------------------------- reading a coverage report
def read_report(reader: dict, text: str, cwd: Path) -> tuple[list[dict] | None, str]:
    """[{file, line?, end_line?, name?, hits}] from a report, or (None, why)."""
    if isinstance(reader.get("regex"), str):
        rows = [m.groupdict() for m in re.finditer(reader["regex"], text, re.MULTILINE)]
    else:
        rows, why = recipe.run_reader(reader["cmd"], text, cwd=cwd)
        if rows is None:
            return None, why
        if not isinstance(rows, list):
            return None, f"the reader printed {type(rows).__name__}, not a list of {{file, line, hits}}"
    out = []
    for g in rows:
        if not isinstance(g, dict) or not g.get("file"):
            continue
        try:
            hits = int(float(g.get("hits") or 0))
            line = int(g["line"]) if g.get("line") not in (None, "") else None
            end = int(g["end_line"]) if g.get("end_line") not in (None, "") else line
        except (TypeError, ValueError):
            continue
        if line is None and not g.get("name"):
            continue
        out.append({"file": str(g["file"]), "line": line, "end_line": end, "name": str(g.get("name") or ""),
                    "hits": hits})
    return out, ""


def _match_file(ws: Workspace, f: str, wanted_files: set[str]) -> str | None:
    """The target file (as the plan names it) a report's path is: the same, or the longest that ends it (a Go report
    names a file by its import path, a Rust one by an absolute path)."""
    f = f.replace("\\", "/")
    try:
        if Path(f).is_absolute():
            f = str(Path(f).resolve().relative_to(ws.target.resolve()))
    except ValueError:
        pass
    f = f.removeprefix("./")
    if f in wanted_files:
        return f
    best = None
    for w in wanted_files:
        if f.endswith("/" + w) and (best is None or len(w) > len(best)):
            best = w
    return best


def place(ws: Workspace, rows: list[dict], report: list[dict]) -> dict:
    """Each api row as reached, unreached or not measured, from the report's lines or names."""
    files = {str(r["file"]) for r in rows}
    lines: dict[str, list[tuple[int, int, int]]] = {}
    names: dict[str, dict[str, int]] = {}
    listed: set[str] = set()
    for e in report:
        f = _match_file(ws, e["file"], files)
        if f is None:
            continue
        listed.add(f)
        if e["name"]:
            n = symbols.split(e["name"])[1]
            names.setdefault(f, {})[n] = max(names.get(f, {}).get(n, 0), e["hits"])
        if e["line"] is not None:
            lines.setdefault(f, []).append((e["line"], e["end_line"] or e["line"], e["hits"]))
    defs = symbols.Defs(ws)
    reached, unreached, unmeasured = [], [], []
    for r in rows:
        f, t = str(r["file"]), str(r["target"])
        if f not in listed:
            unmeasured.append({"target": t, "why": "the report does not list its file"})
            continue
        name = symbols.split(t)[1]
        if f in names and name in names[f]:
            (reached if names[f][name] > 0 else unreached).append(r)
            continue
        its = defs.items(f, t, kind="fn") if f in lines else None
        if not its:
            unmeasured.append({"target": t, "why": "no function of that name in the symbols table" if its is not None
                               else "the report gives no line of its file" if f not in lines
                               else "the symbols table does not hold its file"})
            continue
        hit = any(h > 0 and a <= it["end_line"] and b >= it["line"] for it in its for a, b, h in lines[f])
        (reached if hit else unreached).append(r)
    return {"reached": reached, "unreached": unreached, "not_measured": unmeasured}


# ---------------------------------------------------------------- the measure
def _fill(v, d: str):
    return v.replace(PLACE, d) if isinstance(v, str) else v


def _sh(ws: Workspace, cmd: str, env: dict | None = None, key: str = "reach") -> tuple[bool, str]:
    with ws.lock("build"):
        r = run(cmd, cwd=ws.target, shell=True, timeout=3600, env=env)
    if r.returncode == 0:
        return True, r.stdout
    rec = logs.save(ws, "difftest", key, cmd=cmd, exit=r.returncode, stdout=r.stdout, stderr=r.stderr)
    return False, f"`{cmd}` failed (exit {r.returncode}): {logs.excerpt(r.stdout + r.stderr, 1500, rec, ws)}"


# Read coverage reports every CHUNK runs, accumulate hits, then remove per-process files.
# An entry is reached if any chunk reaches it, bounding storage without changing coverage results.
# 1000 is not calibrated: it bounds the files on disk (one per process under V8: 19,008 runs left 16,694 files, 2.8 GB).
CHUNK = 1000


def _run_all(ws: Workspace, cfg: dict, env: dict, flush=None) -> tuple[int, int]:
    """Every hand-written case and every recorded corpus run, on the target only: (how many ran, how many recorded
    runs were not started: the corpus's time budget ran out first). `flush` is called after about every CHUNK runs
    and once at the end."""
    progs = difftest.programs(cfg)
    n, cut = 0, 0
    left = set(difftest.left_out(ws)) | {i for (i, _), w in difftest.weak_checked(ws, cfg).items() if w}   # weak too
    for c in difftest.cases(ws):
        name = difftest.program_of(c, progs)
        if name in progs and c["id"] not in left:
            difftest.exec_case(ws.target / progs[name]["target"], c, env)
            n += 1
    rec = corpus.recorded(ws, cfg)
    if rec:
        byid = {e["id"]: e for e in corpus.entries(cfg)}
        weak = rec.get("weak") or {}
        todo = [r for r in rec.get("runs") or [] if r["e"] in byid and r["e"] not in weak]

        def one(r):
            e = byid[r["e"]]
            case = corpus.run_case(ws, e, r)[1]
            difftest.exec_case(ws.target / progs[difftest.program_of(e, progs)]["target"], case, env, corpus.MAX_OUTPUT)
            return 1
        since = [n]

        def sink(batch):
            since[0] += len(batch)
            if flush and since[0] >= CHUNK:
                flush()
                since[0] = 0
        done, cut = corpus._pool(one, todo, corpus.budget(cfg)["seconds"], sink=sink, ws=ws)
        n += len(done)
    if flush:
        flush()
    return n, cut


def _cover(ws: Workspace, cfg: dict, rows: list[dict]) -> dict:
    r = cfg["reach"]
    d = data_dir(ws)
    if d.exists():
        rmtree(d)
    d.mkdir(parents=True)
    env = {k: _fill(v, str(d)) for k, v in (r.get("env") or {}).items()}
    tb = cfg.get("target_build") or ""
    if tb:
        ok, why = _sh(ws, tb, key="reach:target_build")
        if not ok:
            return {"not_run": f"the target does not build with target_build: {why}"}
    try:
        ok, why = _sh(ws, _fill(r["build"], str(d)), env, "reach:build")
        if not ok:
            return {"broken": f"reach.build: {why}"}
        built = {p for p in d.rglob("*")}               # what the build put there stays for every report
        merged: dict[tuple, dict] = {}
        state = {"broken": None, "text": ""}

        def flush():
            if state["broken"]:
                return
            ok, text = _sh(ws, _fill(r["report"], str(d)), env, "reach:report")
            if not ok:
                state["broken"] = f"reach.report: {text}"
                return
            got, why = read_report(r["reader"], text, ws.target)
            if got is None:
                state["broken"] = f"reach.reader: {why}"
                return
            state["text"] = state["text"] or text
            for e in got:
                m = merged.setdefault((e["file"], e["line"], e["end_line"], e["name"]), {**e, "hits": 0})
                m["hits"] += e["hits"]
            for p in sorted(d.rglob("*"), reverse=True):      # the runs' files, deepest first
                if p not in built:
                    rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink(missing_ok=True)
        ran, cut = difftest.with_stubs(ws, lambda senv: _run_all(ws, cfg, {**senv, **env}, flush))
        # runs the budget left out: a function only they would reach is in `unreached` too (said, not hidden)
        cut_rec = {"runs_not_started": cut} if cut else {}
        if state["broken"]:
            return {"broken": state["broken"], "runs": ran, **cut_rec}
        rep, text = list(merged.values()), state["text"]
        if not any(e["hits"] > 0 for e in rep):
            return {"broken": (f"the report of {ran} runs read as {len(rep)} entries, none of them run (hits > 0): "
                               "the build, the env or the reader does not see the runs; "
                               f"first lines of the report: {text[:400]!r}"), "runs": ran, **cut_rec}
        got = place(ws, rows, rep)
        return {"runs": ran, "entries": len(rep), **cut_rec, **got}
    finally:
        if tb:                                         # the rounds run the normal build
            _sh(ws, tb, key="reach:target_build")


def error_side(ws: Workspace, cfg: dict) -> dict[str, dict]:
    """program -> {runs, fails, answered?}: how often the old code failed on the corpus's recorded runs and on the
    hand-written cases. A program whose count is not known (a recording made before tak counted) is left out."""
    progs = difftest.programs(cfg)
    rec = corpus.recorded(ws, cfg) or {}
    chk = read_json(difftest.check_path(ws), default={}) or {}
    known_c, known_k = "fails" in rec, "fails" in chk
    used_c = {difftest.program_of(e, progs) for e in corpus.entries(cfg)}
    used_k = {difftest.program_of(c, progs) for c in difftest.cases(ws)}
    out = {}
    for name, p in progs.items():
        if not isinstance(p, dict) or (name in used_c and not known_c) or (name in used_k and not known_k) \
                or name not in used_c | used_k:
            continue
        runs = (rec.get("ran") or {}).get(name, 0) + (chk.get("ran") or {}).get(name, 0)
        fails = (rec.get("fails") or {}).get(name, 0) + (chk.get("fails") or {}).get(name, 0)
        out[name] = {"runs": runs, "fails": fails,
                     **({"answered": p["no_errors_reason"].strip()} if str(p.get("no_errors_reason") or "").strip()
                        else {})}
    return out


def unread_files(ws: Workspace, cfg: dict) -> dict[str, dict]:
    """program -> {"unread": {path: runs}, "answered"?: {glob: why}}: the files the old code wrote in a case's folder
    that no case or corpus entry of it compares (`wrote`, counted when `tak verify harness` records the corpus and
    checks the cases: no run of its own), but those its "files_not_compared" answers. A result written to a file is
    behaviour like stdout."""

    rec = corpus.recorded(ws, cfg) or {}
    chk = read_json(difftest.check_path(ws), default={}) or {}
    out = {}
    for name, p in difftest.programs(cfg).items():
        if not isinstance(p, dict):
            continue
        w: dict[str, int] = {}
        for src in (rec.get("wrote") or {}, chk.get("wrote") or {}):
            for f, n in (src.get(name) or {}).items():
                w[f] = w.get(f, 0) + int(n)
        if not w:
            continue
        nc = p.get("files_not_compared") if isinstance(p.get("files_not_compared"), dict) else {}
        hit = {g: why for g, why in nc.items() if any(fnmatch(f, g) for f in w)}
        out[name] = {"unread": {f: n for f, n in sorted(w.items(), key=lambda kv: (-kv[1], kv[0]))
                                if not any(fnmatch(f, g) for g in nc)},
                     **({"answered": hit} if hit else {})}
    return out


def measure(ws: Workspace) -> dict:
    """The job: both measures into reach.json; the receipt holds what goes back to the harness-builder."""
    cfg = difftest.config(ws)
    out: dict = {"at": now(), "errors": error_side(ws, cfg), "files": unread_files(ws, cfg)}
    rows = api_rows(ws)
    nc = cfg.get("not_called") if isinstance(cfg.get("not_called"), dict) else {}
    if wanted(ws):
        if isinstance(cfg.get("reach"), dict) and not config_problems(ws, cfg):
            c = _cover(ws, cfg, rows)
            if "unreached" in c:
                c["answered"] = {str(r["target"]): nc[str(r["target"])] for r in c["unreached"]
                                 if str(r["target"]) in nc}
                c["unreached"] = [r for r in c["unreached"] if str(r["target"]) not in nc]
                c["reached"] = [str(r["target"]) for r in c["reached"]]
                c["unreached"] = [{"target": str(r["target"]), "source": str(r.get("source") or ""),
                                   "file": str(r["file"])} for r in c["unreached"]]
            out["reach"] = {"rows": len(rows), **c}
        elif str(cfg.get("reach_none_reason") or "").strip():
            out["reach"] = {"rows": len(rows), "none_reason": str(cfg["reach_none_reason"]).strip()}
        else:
            out["reach"] = {"rows": len(rows), "not_run": "the harness gives no valid \"reach\""}
    if d := direct(ws, cfg, nc):
        out["direct"] = d
    write_json(path(ws), out)
    return ws.write_receipt(PHASE, UNIT, True, {"errors": [], "findings": _findings(out)})


def _findings(rec: dict) -> dict[str, dict[str, str]]:
    """{key: {what: why}}: what goes back to the harness-builder (REACH: the coverage; DIRECT: entries no driver
    calls itself; a program: its error side)."""
    out: dict[str, dict[str, str]] = {}
    r = rec.get("reach") or {}
    if r.get("broken"):
        out[REACH] = {"the coverage command": r["broken"][:600]}
    elif r.get("unreached"):
        out[REACH] = {f"not reached: {u['target']}": f"plan row `{u['source']}` -> `{u['target']}` ({u['file']}): "
                      "no case and no corpus run calls it" for u in r["unreached"]}
    if nd := (rec.get("direct") or {}).get("not_called"):
        out[DIRECT] = {f"no driver calls: {u['target']}": (
            f"`{u['source']}` is {len(u['entries'])} entries in the target ({', '.join(u['entries'])}); no driver's "
            f"code names `{u['target']}`, so a caller who uses it with the corpus's inputs is never compared (a run "
            "that reaches it through another entry gives it only what that entry passes on)") for u in nd}
    for name, e in (rec.get("errors") or {}).items():
        if not e["fails"] and not e.get("answered"):
            out[name] = {"the old code never fails": (
                f"none of the {e['runs']} runs of program `{name}` makes the old code fail (exit code other than 0), "
                "so what the new code does on an error is never compared: add inputs or options that make it fail "
                "(a wrong option, an unknown name, an input it rejects), and have a driver print the kind of the "
                "error with its message and exit non-zero; or say why none can, in its \"no_errors_reason\"")}
    for name, e in (rec.get("files") or {}).items():
        if e.get("unread"):
            out[FILES + name] = {f"not compared: {f}": (
                f"the old program `{name}` wrote `{f}` in its case's folder in {n} runs, and no case or corpus entry "
                "compares it, so what the new program writes there is never checked: list it in the `expect_files` "
                "of the cases and corpus entries whose runs write it (an output option's file, an input rewritten in "
                "place), or say why it is not behaviour in the program's \"files_not_compared\": {\"<glob>\": "
                "\"<why>\"}") for f, n in list(e["unread"].items())[:NAMES_SHOWN]}
    return out


def findings(ws: Workspace) -> dict[str, dict[str, str]]:
    r = ws.receipt(PHASE, UNIT) or {}
    return (r.get("findings") or {}) if r.get("ok") else {}


def warn_unit(key: str) -> str:
    """The unit a finding's warning line is on: the coverage's, the direct calls', or one per program for its error
    side and for the files it writes."""
    if key.startswith(FILES):
        return f"difftest.files.{key[len(FILES):]}"
    return {REACH: UNIT, DIRECT: f"{UNIT}.direct"}.get(key, f"difftest.errors.{key}")



# ---------------------------------------------------------------- briefs and REPORT
def source_name(s: str) -> str:
    """Return a source API name with trailing parenthesized planner notes removed.
    Preserve operator names and type qualifiers so distinct entries remain distinct."""
    return one_line((s or "").split("(", 1)[0]) or (s or "").strip()


def entry_groups(ws: Workspace) -> dict[str, list[str]]:
    """source name -> its target names, where the plan maps one source function to more than one (a text and a
    bytes form): each is an entry point of its own."""
    by: dict[str, list[str]] = {}
    for r in api_rows(ws):
        s = source_name(str(r.get("source") or ""))
        if s and str(r["target"]) not in by.setdefault(s, []):
            by[s].append(str(r["target"]))
    return {s: ts for s, ts in by.items() if len(ts) > 1}


def _driver_text(ws: Workspace, cfg: dict) -> str | None:
    """The code of every driver's target side the harness declares ("driver"); None when it declares none."""
    fs = sorted({f for p in difftest.programs(cfg).values() if isinstance(p, dict)
                 for f in difftest.driver_files(ws, p).get("target") or []})
    if not fs:
        return None
    return "\n".join(f.read_text(errors="replace") for f in fs)


def direct(ws: Workspace, cfg: dict, answered: dict) -> dict:
    """Find target entries mapped from the same source function that no driver names directly.
    Indirect calls through another entry do not cover its input contract. Exclude types and constants."""
    gs, text = entry_groups(ws), _driver_text(ws, cfg)
    if not gs or text is None:
        return {}
    files = {str(r["target"]): str(r["file"]) for r in api_rows(ws)}
    defs = symbols.Defs(ws)
    out = []
    for s, ts in gs.items():
        for t in ts:
            name = symbols.split(t)[1]
            if t in answered or evidence.word(name).search(text):
                continue
            if defs.items(files.get(t, ""), t, kind="fn") == []:          # the table holds the file: not a function
                continue
            out.append({"target": t, "source": s, "entries": ts})
    return {"groups": len(gs), "not_called": out}


def harness_note(ws: Workspace) -> str:
    """The harness-builder's brief: the entry points to feed, and what the last measure found."""
    out = []
    if gs := entry_groups(ws):
        out.append("   The plan maps these source functions to more than one target entry point (e.g. a text and a "
                   "bytes form): each is an entry of its own; call every one of them, and feed the corpus (its byte "
                   "variants too) to each that takes the input:\n")
        out += [f"   - `{s}` -> " + ", ".join(f"`{t}`" for t in ts) + "\n" for s, ts in list(gs.items())[:NAMES_SHOWN]]
    rec = read_json(path(ws), default={}) or {}
    found = findings(ws)
    if found.get(REACH):
        r = rec.get("reach") or {}
        if r.get("broken"):
            out.append(f"   The coverage measure (\"reach\") did not work last time: {r['broken'][:800]}\n")
        else:
            un = r.get("unreached") or []
            out.append(f"   Last measure: {len(un)} public functions of the plan that no case and no corpus run "
                       "reaches; call each from a driver, on both sides, or say in \"not_called\" why no driver can:\n")
            out += [f"   - `{u['target']}` ({u['file']}; source `{u['source']}`)\n" for u in un[:NAMES_SHOWN]]
            if len(un) > NAMES_SHOWN:
                out.append(f"   - ... and {len(un) - NAMES_SHOWN} more (.tak/difftest/reach.json)\n")
    if nd := (rec.get("direct") or {}).get("not_called") if found.get(DIRECT) else None:
        out.append("   Entries of those source functions that no driver calls itself (a run that reaches one through "
                   "another entry does not count); call each from a driver, on both sides, or say why not in "
                   "\"not_called\":\n")
        out += [f"   - `{u['target']}` (source `{u['source']}`)\n" for u in nd[:NAMES_SHOWN]]
    for name, f in found.items():
        if name not in (REACH, DIRECT):
            out += [f"   - program `{name.removeprefix(FILES)}`: {w}\n" for w in f.values()]
    return "".join(out)


def section(ws: Workspace) -> list[str]:
    rec = read_json(path(ws), default={})
    if not rec:
        return []
    out = ["## What the differential test reaches", ""]
    r = rec.get("reach")
    if r:
        if r.get("none_reason"):
            out.append(f"Public functions reached: not measured ({r['none_reason']}).")
        elif r.get("not_run") or r.get("broken"):
            out.append(f"Public functions reached: not measured ({r.get('not_run') or r.get('broken')}).")
        else:
            out.append(f"Of the plan's {r.get('rows', 0)} api rows, {len(r.get('reached') or [])} ran in some case or "
                       f"corpus run ({r.get('runs', 0)} runs), {len(r.get('unreached') or [])} never ran, "
                       f"{len(r.get('not_measured') or [])} were not measured (not a function, or not in the report)"
                       + (f", {len(r['answered'])} answered as not callable" if r.get("answered") else "") + ".")
            if r.get("runs_not_started"):
                out.append(f"- [warn] {r['runs_not_started']} recorded corpus runs were not started: the corpus's "
                           "time budget ran out first, so a function only they call is counted as never reached.")
            for u in (r.get("unreached") or [])[:NAMES_SHOWN]:
                out.append(f"- [warn] never reached: `{u['target']}` ({u['file']})")
            for k, w in (r.get("answered") or {}).items():
                out.append(f"- not callable, by the harness-builder: `{k}`: {w}")
        out.append("")
    d = rec.get("direct") or {}
    if d:
        out.append(f"Source functions with several entries in the target: {d.get('groups', 0)}; entries no driver "
                   f"calls itself: {len(d.get('not_called') or [])}.")
        out += [f"- [warn] no driver calls `{u['target']}` (source `{u['source']}`)" for u in d.get("not_called") or []]
        out.append("")
    es = rec.get("errors") or {}
    if es:
        out += ["Runs where the old code fails, by program (its error side is compared only there):", "",
                "| program | runs | old code fails |", "|---|---|---|"]
        out += [f"| `{n}` | {e['runs']} | {e['fails']}" + (f" (none can: {e['answered']})" if e.get("answered") else "")
                + " |" for n, e in es.items()]
        out.append("")
    fs = {n: e for n, e in (rec.get("files") or {}).items() if e.get("unread") or e.get("answered")}
    if fs:
        out += [("Files the old code wrote in a case's folder that no case compares, by program (what the new code "
                 "writes there is not checked):"), ""]
        for n, e in fs.items():
            out += [f"- [warn] `{n}` wrote `{f}` ({k} runs)" for f, k in list((e.get("unread") or {}).items())[:NAMES_SHOWN]]
            out += [f"- not behaviour, by the harness-builder: `{n}` `{g}`: {why}" for g, why in (e.get("answered") or {}).items()]
        out.append("")
    return out
