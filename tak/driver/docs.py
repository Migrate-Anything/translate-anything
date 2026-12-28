"""CodeWiki runs for the source and the target repo.

`codewiki generate` has no repo-path argument: it documents the cwd. We always
pass an absolute -o inside .tak so nothing is written into the repos themselves.
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import threading
import time
from pathlib import Path

from tak.core.paths import under_any
from tak.core.util import TakError, find_tool, now, rmtree
from tak.driver import journal
from tak.driver.programs import ends
from tak.run import trust
from tak.run.models import external
from tak.run.ws import Workspace
from tak.source import analyze


def find_codewiki(cfg: dict) -> str | None:
    """The CodeWiki a run with this config calls: config `codewiki_bin`, else the installed one (TAK_CODEWIKI, PATH)."""
    return cfg.get("codewiki_bin") or find_tool("codewiki", "TAK_CODEWIKI")


def codewiki_bin(ws: Workspace) -> str:
    b = find_codewiki(ws.config)
    if not b:
        raise TakError("codewiki not found: install it, or set TAK_CODEWIKI / config.codewiki_bin")
    return b


def codewiki_exts(b: str) -> set[str] | None:
    """The file extensions the installed CodeWiki reads, asked from its own Python (the interpreter of the
    `codewiki` script, run from / so no CodeWiki checkout in the cwd shadows the installed one); None when
    that cannot be told (not a Python script, another CodeWiki layout)."""
    try:
        first = Path(b).read_text(errors="replace").splitlines()[0]
    except (OSError, IndexError):
        return None
    if not first.startswith("#!") or "python" not in first:
        return None
    code = ("import json; from codewiki.cli.utils.repo_validator import SUPPORTED_EXTENSIONS as S; "
            "print(json.dumps(sorted(S)))")
    r = _ask([*shlex.split(first[2:]), "-I", "-c", code], 60)
    if r is None or r.returncode != 0:
        return None
    try:
        return set(json.loads(r.stdout))
    except ValueError:
        return None


def _ask(argv: list[str], timeout: float) -> subprocess.CompletedProcess | None:
    """A CodeWiki command run for its answer; None when it cannot run (no such program, no time left). It runs in
    `/`: the answer is the installed CodeWiki's, never that of a checkout or a config file in the folder tak was
    started in (`generate` alone runs in the repo, which it documents)."""
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd="/", check=False)
    except (OSError, subprocess.SubprocessError):
        return None


def codewiki_version(b: str) -> str | None:
    """`codewiki --version`'s last word ("CodeWiki CLI, version 2.0.0"), for the run log; None if it cannot tell."""
    r = _ask([b, "--version"], 120)
    if r is None:
        return None
    words = r.stdout.split()
    return words[-1] if r.returncode == 0 and words else None


def cannot_read(b: str, exts: list[str]) -> str:
    """Why the installed CodeWiki cannot document a source with these extensions ("" when it can, or when
    that cannot be told)."""
    known = codewiki_exts(b)
    if known is None or not exts or set(exts) & known:     # no endings (a language with no profile): cannot tell
        return ""
    return (f"the installed CodeWiki ({b}) reads none of {exts}: install a CodeWiki that supports the language "
            "(README › Install), or point TAK_CODEWIKI / config codewiki_bin at one. Never patch CodeWiki's files.")


_CONFIG: dict[str, dict | None] = {}


def codewiki_config(b: str) -> dict | None:
    """The config CodeWiki `b` itself reads (`codewiki config show --json`: provider, models, the file's path), with
    no key; None when it cannot tell (no config yet, a CodeWiki without the command). Asked of the program, not read
    from ~/.codewiki: a `codewiki_bin` wrapper may read its config elsewhere."""
    if b not in _CONFIG:
        d = None
        r = _ask([b, "config", "show", "--json"], 60)
        if r is not None and r.returncode == 0 and "{" in r.stdout:
            try:
                d = json.loads(r.stdout[r.stdout.index("{"):])
            except ValueError:
                d = None
        _CONFIG[b] = ({k: v for k, v in d.items() if "key" not in k or k == "api_key_storage"}
                      if isinstance(d, dict) else None)
    return _CONFIG[b]


def codewiki_models(ws: Workspace | None = None) -> dict:
    """CodeWiki's models and provider, as the CodeWiki the run calls (config `codewiki_bin`, else the installed one)
    says it reads them (`codewiki_config`), with `models.external.codewiki` on top. No answer: no provider (not
    guessed from ~/.codewiki)."""
    b = find_codewiki(ws.config if ws is not None else {})
    d = (codewiki_config(b) if b else None) or {}
    out = {k: d.get(k) for k in ("provider", "main_model", "cluster_model", "config_file") if d.get(k)}
    if ws is not None:
        out |= {k: v for k, v in external(ws, "codewiki").items() if k != "fallback_model"}
    return out


_FLAGS: dict[str, str] = {}
LEAF_FLAG = "--max-token-per-leaf-module"


def _has_flag(b: str, flag: str) -> bool:
    """CodeWiki `b` takes `flag` on `generate`: its `--help` names it (asked once per program)."""
    if b not in _FLAGS:
        r = _ask([b, "generate", "--help"], 60)
        _FLAGS[b] = r.stdout if r is not None else ""
    return flag in _FLAGS[b]


def _warn(log: Path | None, text: str) -> None:
    if log is not None:
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a") as fh:
            fh.write(f"\n# warning: {text}\n")


def model_flags(ws: Workspace, log: Path | None = None) -> list[str]:
    """`--main-model ...` for the models set in `models.external.codewiki`. An older CodeWiki without the
    flags still runs (on its own config); the log says so."""
    set_ = external(ws, "codewiki")
    if not set_:
        return []
    b = codewiki_bin(ws)
    if not _has_flag(b, "--main-model"):
        _warn(log, f"{b} has no --main-model flag; models.external.codewiki ignored, "
                   "CodeWiki uses ~/.codewiki/config.json")
        return []
    out = []
    for k, v in set_.items():
        out += ["--" + k.replace("_", "-"), v]
    return out


def size_flags(ws: Workspace, log: Path | None = None) -> list[str]:
    """`--max-token-per-leaf-module <config leaf_token_budget>` for the docs of the source. CodeWiki first clusters
    the code into modules, then lets the agent that documents a module of several files cut it into sub-modules once
    it holds that many tokens of code. Each leaf of the tree is the planner's draft of one unit, so the size from
    which a module may be cut again is the size tak says one unit may be, not CodeWiki's own number, which is the
    size of a page a person reads (8,000 tokens; the smallest budget is 24,000). With CodeWiki's number a project of
    many small files gets far more leaves than its clustering made modules, and the planner makes a unit of nearly
    every leaf.
    Not covered: the modules the clustering step makes (its own choice, often smaller than the budget); a single
    file is never cut, whatever its size; docs that are already made keep their tree; CodeWiki multiplies the number
    by the depth of the module, so a sub-module is cut again only from twice the budget. An older CodeWiki without
    the flag still runs (on its own number); the log says so."""
    b = codewiki_bin(ws)
    out = []
    if _has_flag(b, LEAF_FLAG):
        out += [LEAF_FLAG, str(ws.unit_budget)]
    else:
        _warn(log, f"{b} has no {LEAF_FLAG} flag; config leaf_token_budget is not passed on, "
                   "CodeWiki cuts modules by its own config")
    least = leaf_min_tokens(ws)
    if least and _has_flag(b, MIN_FLAG):
        out += [MIN_FLAG, str(least)]
    elif least:
        _warn(log, f"{b} has no {MIN_FLAG} flag; config leaf_min_tokens is not passed on, "
                   "CodeWiki keeps the small modules its clustering makes")
    return out


MIN_FLAG = "--min-token-per-module"


def leaf_min_tokens(ws: Workspace) -> int | None:
    """`--min-token-per-module` for the docs of the source (config leaf_min_tokens): the size under which CodeWiki
    joins a module its clustering made to the nearest one (in code, by folder; no model). A leaf of the tree is the
    planner's draft of a unit, and every unit costs about the same whatever its size (each agent reads the run's
    shared files, some hundred thousand characters, before its own code), so a run costs about its number of leaves.
    CodeWiki's own minimum is 1,000 tokens. With it most leaves of a project are far smaller than one unit may be
    right after the clustering, and a project of many small files gets many modules.
    `auto` (the default) picks the minimum from the project's lines of code (Workspace.auto_size), so that a
    project ten times larger does not get ten times the leaves; a number is that many tokens; 0 leaves CodeWiki its
    own. With no lines counted (no line counter on the machine) nothing is passed. The unit budget's `auto` is the
    same size (Workspace.unit_budget): with a budget smaller than the minimum, the size advice of the plan step
    told the planner of every joined leaf to cut it again.
    Not covered: a project under two minimums is one module (the planner cuts it); the count of tokens is CodeWiki's
    (whole files), not the kit's; docs already made keep their tree; a planner still cuts a leaf under the budget
    when it sees fit."""
    v = ws.config["leaf_min_tokens"]
    if v != "auto":
        return int(v) or None
    return ws.auto_size()


# Answer unattended CodeWiki prompts with an empty line to accept their defaults.
# Completed documentation is reused; interrupted output can be overwritten on resume.
ANSWERS = "\n" * 8


def _stream(cmd: list[str], cwd: Path, log: Path) -> int:
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a") as fh:
        fh.write(f"\n# {now()} $ (cd {cwd} && {shlex.join(cmd)})\n")
        fh.flush()
        return subprocess.run(cmd, cwd=cwd, stdout=fh, stderr=subprocess.STDOUT, input=ANSWERS, text=True,
                              check=False).returncode


def finished(out: Path) -> bool:
    """CodeWiki finished in `out`. It writes an empty module_tree.json early and overview.md / metadata.json
    last, so a run that was cut short leaves module_tree.json without them."""
    return (out / "module_tree.json").exists() and any((out / f).exists() for f in ("overview.md", "metadata.json"))


def skip(out: Path, why: str) -> None:
    """No CodeWiki docs for this source (CodeWiki reads none of its files): an empty module tree (the repo is ROOT
    alone; the planner splits its code) and an overview that says why, so `finished` holds and the run goes on."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "module_tree.json").write_text("{}\n")
    (out / "overview.md").write_text(f"# No CodeWiki docs\n\ntak did not run CodeWiki on this source: {why}\n")


def go_without(ws: Workspace, why: str) -> None:
    """CodeWiki reads nothing of this source (a repo or one module): no docs (`skip`), a line of the warnings book, and
    the run goes on (a docs tool is a hint of how to cut the code)."""
    skip(ws.source_docs, why)
    trust.record(ws, "docs", "codewiki", [why], next="the run goes on without CodeWiki's docs: the module tree is "
                 "ROOT alone, the planner splits its code", kind="docs.codewiki_failed")


def generate(ws: Workspace, repo: Path, out: Path, update: bool, include: str = "",
             extra: list[str] | None = None) -> dict:
    """Run CodeWiki on `repo` into `out`. Every wait on the model's usage limit goes into the run log as it starts:
    CodeWiki that stops on its API is run again after `ends.wait_out`'s wait, and CodeWiki that sleeps on its own
    (`caw`, the library it calls agent programs through: `_watch_caw`) is read from its log while it runs. Not
    covered: a sleep `caw` does not print, one shorter than `_CAW_POLL`, and a sleep cut short by a kill (its record
    keeps the planned length)."""
    cmd = [codewiki_bin(ws), "generate", "-o", str(out)]
    if include:
        cmd += ["-i", include]
    if update and (out / "metadata.json").exists():
        cmd.append("--update")
    side = "target" if repo == ws.target else "source"
    log = ws.tak / "logs" / f"codewiki_{side}.log"
    cmd += model_flags(ws, log) + (extra or [])
    last: dict = {}
    slept: list[float] = []

    def once() -> dict | None:
        """Run CodeWiki; None when it is done, or failed on something no wait helps, else the outage it stopped on."""
        start = log.stat().st_size if log.exists() else 0
        t0 = time.time()
        stop = threading.Event()
        watch = threading.Thread(target=_watch_caw, args=(ws, log, start, side, stop, slept), daemon=True)
        watch.start()
        try:
            rc = _stream(cmd, repo, log)
        finally:
            stop.set()
            watch.join()
        ok = rc == 0 and finished(out)
        journal.log_codewiki(ws, out, side, t0, ok)       # its tokens and cost, before a later run writes over them
        last.update(rc=rc, ok=ok)
        text = "" if ok else _read_from(log, start)
        why = None if ok else outage(text, ws)
        return {"why": why, "detail": why_text(text), "retry_after": retry_after(text)} if why else None

    def say(text: str) -> None:
        with open(log, "a") as fh:
            fh.write(f"\n# {now()} tak: CodeWiki {text}\n")

    w = ends.wait_out(ws, None, once, label=f"codewiki {side}", say=say)
    waited = w["waited_s"] + sum(slept)
    res = {"ok": last["ok"] and not w.get("stop"), "returncode": last["rc"], "cmd": shlex.join(cmd), "out": str(out),
           "log": str(log), **({"waited_s": waited} if waited else {})}
    if w.get("stop"):
        res["why"] = f"{w['stop']}: tak stops now; run it again after that, or with another docs model (--docs-model)"
    return res


# CodeWiki's errors from the model's API (the openai SDK's words): "Error code: 401 - {'error': {'message': ...}}"
_CW_API_ERROR = re.compile(r"Error code:\s*(\d{3})\s*-\s*(.{0,400})")


def outage(text: str, ws: Workspace | None = None) -> str | None:
    """Why CodeWiki stopped, when it is the model's API and it passes with time: "session_limit" or "gateway_down",
    read from its last API error by the provider cards, as for an agent or a driver run (tak/driver/programs/ends.py kind);
    None for anything else (a refused key, CodeWiki's own error)."""
    ms = _CW_API_ERROR.findall(text or "")
    if not ms:
        return None
    st, msg = ms[-1]
    k = ends.kind(msg, int(st), ws)
    return k if k in ("session_limit", "gateway_down") else None


# CodeWiki on an agent program (claude-code, codex, ...) calls it through the library `caw`, which on a usage limit
# does not stop: it prints this line and sleeps in the process until the limit resets (a run slept for hours in its
# docs job, and tak, which saw no stop, counted the hours as the run's). Only the `[Metadata]` line at the
# start of a line is read: caw's logger says the same in a line the console wraps in two, and reading both would count
# one sleep twice; a tool result that quotes the words in the middle of a line is no sleep.
_CAW_SLEEP = re.compile(rb"^[^\n]{0,16}\[Metadata\][^\n]{0,16}auto_wait=sleeping\s+(\d+)\s*min", re.MULTILINE)
_CAW_POLL = 5.0                                     # seconds between two reads of the log while CodeWiki runs


def caw_sleeps(data: bytes) -> tuple[list[int], int]:
    """The minutes of each sleep of `caw` in the whole lines of `data`, and the bytes those lines take (a line not
    yet ended waits for the next read)."""
    end = data.rfind(b"\n") + 1
    return [int(m) for m in _CAW_SLEEP.findall(data[:end])], end


def _watch_caw(ws: Workspace, log: Path, start: int, side: str, stop: threading.Event, slept: list[float]) -> None:
    """While CodeWiki runs, write each sleep of `caw` into the run log (`waits.jsonl`) when it starts, as a wait on the
    usage limit: a budget that leaves those waits out reads the file while the run goes on. Nothing is read after
    CodeWiki has ended: a sleep first seen then is over (or never began), and a wait written then would take the next
    hours of work off. A record that cannot be written leaves the time counted, as before; the docs job goes on."""
    pos = start
    while not stop.wait(_CAW_POLL):
        try:
            with open(log, "rb") as fh:
                fh.seek(pos)
                mins, used = caw_sleeps(fh.read())
            pos += used
            for m in mins:
                journal.log_wait(ws, m * 60, f"codewiki {side}: session_limit")
                slept.append(m * 60)
        except Exception:                           # noqa: BLE001, S112 (its own thread: nothing above it catches)
            continue


_RETRY_AFTER = re.compile(r"""["']?retry[_-]after["']?\s*[:=]\s*["']?(\d+)""", re.IGNORECASE)


def retry_after(text: str) -> int | None:
    """Seconds until the API answers again, when its last error says so (`retry_after` of the error body)."""
    ms = _RETRY_AFTER.findall(text or "")
    return int(ms[-1]) if ms else None


def why_text(text: str) -> str:
    ms = _CW_API_ERROR.findall(text or "")
    return f"{ms[-1][0]} {ms[-1][1][:160]}" if ms else ""


def _read_from(log: Path, start: int) -> str:
    try:
        with open(log, "rb") as fh:
            fh.seek(start)
            return fh.read().decode(errors="replace")
    except OSError:
        return ""


# The roles CodeWiki reads (tak/source/analyze/base.py ROLES): the code to translate and what it works with, so the
# docs explain what that code calls and how it is used. Not read: `generated` (made again by the target's build),
# `unbuilt` (not migrated), `build` (rewritten or dropped in the materials step; its generators have the gen phase),
# the tests of a suite the analysis drops, and `vendored` (another project's code copied in). Each module of the
# tree becomes a plan node only if it holds code to translate (tak/units/plan.py context_nodes); the others keep
# their doc page.
#
# Why `vendored` is not read. It was, as "copied code the translated code calls". But the analyst gives the role
# for what the code is (another project's), not for who calls it. A project's website may keep JavaScript libraries
# under its docs folder, and they are `vendored` too: they can be most of the files CodeWiki could read and many
# times the code to translate, and CodeWiki spends hours on them before it writes one page. The libraries the code
# does call can be several times the code to translate too. An agent that needs a copied library reads its files in
# the source repo.
DOC_ROLES = {
    "migrate": "the code to translate",
    "target": "code already in the target language that the translated code calls or is called by",
    "boundary": "code that stays in its language and runs next to the translated code",
    "interface": "a generator's input that defines an API the translated code uses",
    "test": "tests the run keeps or translates: how the code is used",
    "material": "README, docs, examples: what the parts of the repo are, which helps split it into modules",
}


def doc_files(ws: Workspace) -> list[str]:
    """The source files CodeWiki reads: those of DOC_ROLES, minus the tests of a dropped suite, minus the `material`
    of another project copied in. In a module of a split repo, only its own code and tests: the roles of the whole
    repo would be read again for every module.

    Another project copied in is read only where the run translates it (`migrate`) or keeps or translates its
    tests (`test`): not its `vendored` code (no role of DOC_ROLES), not its `material`."""
    drop = set(analyze.base.test_files(ws, "drop"))
    roles = ("migrate", "test") if ws.module else tuple(DOC_ROLES)
    res = analyze.base.resolved(ws)
    copied = copied_paths(ws)
    return [f for f in analyze.base.files_with(ws, *roles) if f not in drop
            and not (res[f]["role"] == "material" and under_any(f, copied))]


def copied_paths(ws: Workspace) -> list[str]:
    """The paths the analyst found to be another project's code copied in (roles.json "found", kind `copied`; a
    folder ends with /). Its own finds: there with hints off too."""
    return [x["path"] for x in analyze.base.found(ws) if x["kind"] == analyze.base.COPIED]


def module_view(ws: Workspace, skipped: list[str] | None = None) -> Path:
    """What CodeWiki reads of the source (doc_files): a copy of those files at the same paths as in the source, so
    the docs name the source's paths. A copy, not an include glob: the files of a role need not share a folder.
    Only what is a file on the disk is copied: a listed path that is none (a file git tracks that is gone from the
    disk) is left out and named in `skipped`, never an error that stops the docs."""
    view = ws.tak / "src_view"
    if view.exists():
        rmtree(view)
    for f in doc_files(ws):
        if not (ws.source / f).is_file():
            if skipped is not None:
                skipped.append(f)
            continue
        (view / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ws.source / f, view / f)
    return view


TRANSLATED = ("migrate", "test")       # the code the run translates, and the tests that show how it is used


def view_sizes(ws: Workspace, files: list[str], exts: set[str] | None) -> dict:
    """What CodeWiki is given, counted before it runs: {"files", "bytes", "roles": {role: {"files", "bytes"}},
    "context": the three heaviest folders (two levels deep) of what the run does not translate, each {"dir", "role",
    "bytes"}, "by_ending"}. Only the files CodeWiki reads are counted: those with one of its endings (`exts`,
    codewiki_exts). When they cannot be told (None), every file is counted and "by_ending" is false."""
    res = analyze.base.resolved(ws)
    roles: dict[str, dict] = {}
    dirs: dict[tuple[str, str], int] = {}
    for f in files:
        p = ws.source / f
        if not p.is_file() or (exts is not None and Path(f).suffix not in exts):
            continue
        role, n = res[f]["role"], p.stat().st_size
        r = roles.setdefault(role, {"files": 0, "bytes": 0})
        r["files"] += 1
        r["bytes"] += n
        if role not in TRANSLATED:
            d = "/".join(Path(f).parent.parts[:2])
            key = (d + "/" if d else "./", role)
            dirs[key] = dirs.get(key, 0) + n
    top = sorted(dirs.items(), key=lambda x: (-x[1], x[0]))[:3]
    return {"files": sum(r["files"] for r in roles.values()), "bytes": sum(r["bytes"] for r in roles.values()),
            "roles": dict(sorted(roles.items(), key=lambda x: (-x[1]["bytes"], x[0]))),
            "context": [{"dir": d, "role": role, "bytes": n} for (d, role), n in top], "by_ending": exts is not None}


def _mb(n: int) -> str:
    return f"{n / 1e6:.2f} MB"


def sizes_line(s: dict) -> str:
    """view_sizes in one line of the docs log."""
    return (f"CodeWiki is given {s['files']} files it reads, {_mb(s['bytes'])}"
            + (": " + ", ".join(f"{r} {v['files']} ({_mb(v['bytes'])})" for r, v in s["roles"].items())
               if s["roles"] else "")
            + ("" if s["by_ending"] else " (the endings CodeWiki reads cannot be told: every file is counted)"))


def mostly_context(s: dict) -> str:
    """Why what CodeWiki is given is worth a look ("" when it is not): the files the run does not translate weigh
    more than the code it translates and the tests. Such a repo most often holds copied code nothing translates
    (web libraries, other projects' builds kept as benchmark input). Not said when CodeWiki's endings cannot be
    told: images and data files would be counted as if it read them."""
    code = sum(v["bytes"] for r, v in s["roles"].items() if r in TRANSLATED)
    other = s["bytes"] - code
    if not s["by_ending"] or other <= code:
        return ""
    return (f"CodeWiki is given {_mb(other)} of files the run does not translate, against {_mb(code)} of code to "
            "translate and tests; the heaviest: "
            + ", ".join(f"{x['dir']} ({x['role']}, {_mb(x['bytes'])})" for x in s["context"]))


def _say(log: Path, text: str) -> None:
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a") as fh:
        fh.write(f"\n# {now()} tak: {text}\n")


def docs_source(ws: Workspace) -> dict:
    if finished(ws.source_docs):
        return {"ok": True, "cached": True, "out": str(ws.source_docs)}
    started = now()
    skipped: list[str] = []
    log = ws.tak / "logs" / "codewiki_source.log"
    sizes = None
    if analyze.base.resolved(ws):
        repo = module_view(ws, skipped)
        sizes = view_sizes(ws, doc_files(ws), codewiki_exts(codewiki_bin(ws)))
        _say(log, sizes_line(sizes))
        if not sizes["files"]:
            # the source's language may be one CodeWiki reads and still none of these files is: a module of scripts
            # with no ending. CodeWiki ends with an error on a folder it reads nothing of, on every try
            why = f"none of the {len(doc_files(ws))} files it would be given is one CodeWiki reads"
            go_without(ws, why)
            ws.state["codewiki"] = {"started": started, "finished": now(), "ok": True, "skipped": why, "input": sizes}
            ws.save()
            return {"ok": True, "skipped": why, "out": str(ws.source_docs), "input": sizes}
        if why := mostly_context(sizes):
            trust.record(ws, "docs", "codewiki_input", [why], next="CodeWiki reads them all the same; the roles of "
                         f"{analyze.base.roles_path(ws)} decide what it is given", kind="docs.input_mostly_context")
    else:
        repo = ws.source                                # no analysis (fixtures only): all of it
    if skipped:
        _say(log, f"{len(skipped)} listed paths are no file on the disk, CodeWiki does not "
                  f"read them: {', '.join(skipped[:10])}{' ...' if len(skipped) > 10 else ''}")
    res = generate(ws, repo, ws.source_docs, update=False, include=ws.profile.source.codewiki_include,
                   extra=size_flags(ws, log))
    if skipped:
        res["not_files"] = {"count": len(skipped), "first": skipped[:10]}
    if sizes:
        res["input"] = sizes
    ws.state["codewiki"] = {"model": codewiki_models(ws), "version": codewiki_version(codewiki_bin(ws)),
                            "started": started, "finished": now(), "ok": res["ok"],
                            **({"input": sizes} if sizes else {})}
    ws.save()
    if not res["ok"]:
        raise TakError(f"codewiki failed on source (see {res['log']})" + (f": {res['why']}" if res.get("why") else ""))
    return res
