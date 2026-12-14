#!/usr/bin/env python3
"""PreToolUse guard for TranslateAnything workspaces.

Only acts on paths that belong to a registered migration (~/.tak/workspaces.json) whose workspace is still on the
disk, so it is inert in unrelated sessions. Denies:
  - any write into a migration's SOURCE repo, while tak holds it locked (tak/run/srclock.py: a done run, or
    `tak source unlock`, gives it back);
  - writes to tak-owned state (.tak/state.json, receipts, attempts, interrupts, dispatch records, source_docs/, tests results,
    library gaps);
  - tak-owned dependency files (inventory, recorded probe output, lock, DEPS.md, specs, vendor, ...),
    and all of .tak/deps/ once the dependency phase is over (decisions are frozen);
  - tak-owned acceptance files (recorded source output, stubs, results, judge verdicts, mined repos, skips);
  - tak-owned materials files (inventory, copied list, rewrite groups);
  - tak-owned analysis files (facts, TREE.md, ANALYSIS.md, modules), and all of .tak/analyze/ after the analyze phase;
  - any read or write of .tak/secrets.env (keys for live acceptance cases), by any tool;
  - in a migration session (its cwd is inside a registered workspace, or a headless driver run: TAK_DRIVER_RUN),
    file-tool writes outside the registered workspaces, their tool folders (config env.prefix, env.work_dir), temp
    dirs and Claude's own config dirs: the kit, a venv, site-packages, CodeWiki. A broken tool is reported, never
    patched; a missing one is installed by an env-installer in a --yolo run (tak/run/env.py), else reported.
Mechanical enforcement of the rules the prompts already state. No shell command is read to guess what it will do
(the one rule on a command is that it does not name the file of the keys): a hook sees a command's words before it
runs, and what it does is decided when it runs (a `cd` that fails, a variable, a script, a program). What a command
must not change is held where it is: tak locks the source's files (tak/run/srclock.py) and stops if it changes, the
target repo's git history is read-only while agents work (tak/core/git.py `lock`: git itself refuses, a repo of an
agent's own is not touched), and the frozen files are put back after the agents (tak/driver/frozen.py).

Any harness whose hook gives a tool call in this shape runs it: Claude Code (the plugin's hooks/claude-code.json,
which .claude-plugin/plugin.json names) and Codex (its card, profiles/harnesses/codex/harness.toml). A call is read by
its shape (`judge`): a `command` is a shell command, or a patch whose files are writes; a `file_path` is a file read
or written. The rules are also functions
(`write_denied`, `command_denied`, `frozen`) that tak/driver/frozen.py asks after the agents, for every harness: the
files the freeze rules (FREEZE) hold are put back when an agent changed them anyway, by a shell command this hook
does not read or on a harness with no hook. Each denial is a line of the workspace's .tak/guard/denied.jsonl.
"""

import json
import os
import re
import sys
from pathlib import Path

REGISTRY = Path(os.environ.get("TAK_REGISTRY", Path.home() / ".tak" / "workspaces.json"))
SECRETS = re.compile(r"(^|[/\s'\"=])\.?(tak/)?secrets\.env\b")
DEPS_OPEN_PHASES = ("", "analyze", "docs", "deps")      # after these, .tak/deps/ is frozen


def owned():
    """tak/core/owned.py: which files under .tak/ only tak writes (one list with tak's stray check), loaded by its path
    (this hook runs outside the tak package). Not loaded: every write under a live workspace's .tak/ is denied, since
    a hook that fails lets the tool call through."""
    global _OWNED
    if _OWNED is None:
        try:
            import importlib.util
            f = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parent.parent) / "tak/core/owned.py"
            spec = importlib.util.spec_from_file_location("tak_owned", f)
            _OWNED = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(_OWNED)
        except Exception as e:  # noqa: BLE001
            deny(f"the kit's list of tak's own files (tak/core/owned.py) did not load ({e}); no write under .tak/ "
                 "is allowed until it does.", "owned")
    return _OWNED


_OWNED = None


class Denied(SystemExit):
    """A rule said no: why (`reason`, the words the agent reads), which rule (`rule`, one of RULES) and in which
    workspace (`ws`, None when no workspace is named). A SystemExit with code 0, so a caller that does not catch it ends
    the hook as before; `main` prints it in the words a harness reads, tak/driver/frozen.py asks the rules through
    `write_denied` and `command_denied`."""

    def __init__(self, reason: str, rule: str = "", ws: Path | None = None):
        super().__init__(0)
        self.reason, self.rule, self.ws = reason, rule, ws


# The rules, by the name a denial carries. FREEZE: the files no one writes at a step (a finished answer), not tak's
# own records (`owned`) nor the source (`source`): a check after the agents can put them back.
# In a fix loop nothing more is frozen: its one agent owns the measure's cases, commands and test files as it owns
# the code (tak/phases/common/master.py); the answers of the measure and tak's records are `owned` in every phase.
RULES = ("secrets", "source", "owned", "analyze", "deps", "deliver", "outside")
FREEZE = frozenset({"analyze", "deps", "deliver"})


def deny(reason: str, rule: str = "", ws: Path | None = None) -> None:
    raise Denied(reason, rule, ws)


def say(d: Denied) -> None:
    """The denial in the words Claude Code and Codex both read (a PreToolUse hook's `deny`, with its reason)."""
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                             "permissionDecision": "deny",
                                             "permissionDecisionReason": f"[translate-anything] {d.reason}"}}))


def load_registry() -> dict:
    """Return registered migrations whose workspace still exists on disk."""
    try:
        reg = json.loads(REGISTRY.read_text())
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(reg, dict):
        return {}
    return {w: s for w, s in reg.items() if (Path(w) / ".tak" / "state.json").is_file()}


def source_locked(ws: Path) -> bool:
    """tak still holds the source read-only (tak/run/srclock.py): a run that is done, or that the user unlocked with
    `tak source unlock`, gives it back. No lock file: locked unless the run is done (a run from before the lock, or
    one between its `tak init` and the lock); a lock file not read: locked."""
    try:
        return bool(json.loads((ws / ".tak" / "source_lock.json").read_text()).get("locked", True))
    except FileNotFoundError:
        try:
            return json.loads((ws / ".tak" / "state.json").read_text()).get("phase") != "done"
        except Exception:  # noqa: BLE001
            return True
    except Exception:  # noqa: BLE001
        return True


def under(p: Path, base: Path) -> bool:
    try:
        p.relative_to(base)
        return True
    except ValueError:
        return False


def at_work(ws: Path) -> tuple[dict, str]:
    """(the state of the workspace at work, its module id): the current module's while a repo split into modules is
    in phase `modules` (its records are under .tak/modules/<id>/, tak/run/ws.py ModuleWorkspace), else the top's
    ("")."""
    try:
        st = json.loads((ws / ".tak" / "state.json").read_text())
        if st.get("phase") == "modules" and st.get("module"):
            return json.loads((ws / ".tak" / "modules" / st["module"] / "state.json").read_text()), str(st["module"])
        return st, ""
    except Exception:  # noqa: BLE001
        return {}, ""


def phase_of(ws: Path) -> str:
    """The phase the work is in: the current module's, while a repo split into modules is in phase `modules`."""
    return at_work(ws)[0].get("phase", "")


def check_read(path: Path, reg: dict) -> None:
    for ws_s in reg:
        if path == Path(ws_s) / ".tak" / "secrets.env":
            deny(".tak/secrets.env holds keys for live acceptance cases; it is never read or printed. "
                 "tak passes each case the keys it needs.", "secrets", Path(ws_s))


def check_path(path: Path, reg: dict) -> None:
    check_read(path, reg)
    for ws_s, src_s in reg.items():
        ws, src = Path(ws_s), Path(src_s)
        if under(path, src) and source_locked(ws):
            deny(f"{path} is inside the migration SOURCE repo {src}, which is read-only while the migration in {ws} "
                 f"runs (to give it back: tak source unlock --ws {ws}).", "source", ws)
        tak = ws / ".tak"
        if under(path, tak):
            rel = str(path.relative_to(tak))
            if rel.startswith("modules/") and rel.count("/") >= 2:
                rel = rel.split("/", 2)[2]          # a module's records: the same rules as the top's
            if owned().protected(rel):
                deny(f".tak/{rel} is owned by tak; use tak commands instead of editing it.", "owned", ws)
            # a split repo's module that failed is split again by an agent whose answer is an analysis file
            # (tak/source/analyze/split.py answer_path), in phase resplit: open for it
            if rel.startswith("analyze/") and phase_of(ws) not in ("", "analyze") \
                    and not (rel.startswith("analyze/split/") and phase_of(ws) == "resplit"):
                deny("the source analysis is frozen after the analyze phase (roles and test strategies are binding).",
                     "analyze", ws)
            if rel.startswith("deps/") and phase_of(ws) not in DEPS_OPEN_PHASES:
                deny("dependency decisions are frozen after the deps phase (.tak/deps/DEPS.md is binding).", "deps", ws)
        tgt = ws / "target"
        if under(path, tgt) and phase_of(ws) == "deliver":
            deny("the target is final during the delivery: change only the delivered repo (<out>/delivered/). A bug "
                 "in the target's code is not the delivery's to fix.", "deliver", ws)


def migration_session(cwd: Path, reg: dict) -> bool:
    return bool(os.environ.get("TAK_DRIVER_RUN")) or any(under(cwd, Path(w).resolve()) for w in reg)


def env_roots(reg: dict) -> list[str]:
    """The folders a registered run's tools are installed in and built in (config env.prefix, env.work_dir: tak/core/
    env.py), when the user put them outside the workspace."""
    out = []
    for w in reg:
        try:
            cfg = json.loads((Path(w) / ".tak" / "state.json").read_text()).get("config") or {}
        except (OSError, ValueError):
            continue
        out += [str(v) for v in ((cfg.get("env") or {}).values() if isinstance(cfg.get("env"), dict) else []) if v]
    return out


def writable_roots(reg: dict) -> list[Path]:
    import tempfile
    roots = [*reg, *env_roots(reg), tempfile.gettempdir(), "/tmp", "/var/tmp", os.environ.get("TMPDIR"),
             Path.home() / ".claude", os.environ.get("CLAUDE_CONFIG_DIR")]
    return [Path(r).resolve() for r in roots if r]


def check_outside(path: Path, cwd: Path, reg: dict) -> None:
    if migration_session(cwd, reg) and not any(under(path, r) for r in writable_roots(reg)):
        deny(f"{path} is outside the migration workspace. A migration writes only in its workspace, its tool folders "
             "(env.prefix, env.work_dir) and temp dirs; it never changes the kit, a venv, site-packages or a tool "
             "such as CodeWiki. A tool the run lacks: in a --yolo run, ask for it in .tak/env/wanted/<unit>.json "
             "(the brief says how) and an agent installs it; else stop and report it (the human installs it).",
             "outside", next((Path(w) for w in reg if under(cwd, Path(w).resolve())), None))


def mentions(cmd: str, path: str) -> bool:
    """The command names `path` or something inside it (not a sibling that only starts the same,
    like the workspace `repo-rust` next to the source `repo`)."""
    return re.search(re.escape(path.rstrip("/")) + r"(?=$|[/\s'\";|&)<>])", cmd) is not None


# Exclude tak say heredoc bodies from command checks: they are report text. Check the rest of the command line.
SAY_BODY = re.compile(r"(\btak\s+say\b[^\n;|&]*<<-?\s*(['\"]?)(\w+)\2[^\n]*\n)(.*?)(\n\3[ \t]*(?=\n|$))", re.DOTALL)


def check_bash(cmd: str, cwd: Path, reg: dict) -> None:
    """The one rule on a shell command: it does not name the file of the keys (a command in a workspace, or one that
    names it). The text of what an agent hands in with `tak say` is words, not a command."""
    said = SAY_BODY.sub(lambda m: m[1] + m[5], cmd)
    if not SECRETS.search(said):
        return
    for ws_s in reg:
        ws = Path(ws_s)
        if under(cwd, ws) or mentions(said, ws_s):
            deny(".tak/secrets.env holds keys for live acceptance cases; it is never read or printed. "
                 "tak passes each case the keys it needs.", "secrets", ws)


def write_denied(path: Path, reg: dict, cwd: Path | None = None) -> Denied | None:
    """The rule that denies a write of `path` now (with `cwd`: the rule of writes outside the workspace too), or None."""
    try:
        check_path(path, reg)
        if cwd is not None:
            check_outside(path, cwd, reg)
    except Denied as d:
        return d
    return None


def command_denied(cmd: str, cwd: Path, reg: dict) -> Denied | None:
    """The rule that denies the shell command `cmd`, run in `cwd`, now, or None."""
    try:
        check_bash(cmd, cwd, reg)
    except Denied as d:
        return d
    return None


def frozen(path: Path, reg: dict) -> Denied | None:
    """The freeze rule (FREEZE) that denies a write of `path` now, or None (allowed, or denied by another rule)."""
    d = write_denied(path, reg)
    return d if d is not None and d.rule in FREEZE else None


_MEMO: dict | None = None


def _memo(f):
    """`f` answers once per sweep inside `memo()` (tak/driver/frozen.py asks of thousands of paths); outside it, every
    call reads the disk again, as the hook always did."""
    import functools

    @functools.wraps(f)
    def g(*args):
        if _MEMO is None:
            return f(*args)
        k = (f.__name__, *(tuple(sorted(a.items())) if isinstance(a, dict) else a for a in args))
        if k not in _MEMO:
            _MEMO[k] = f(*args)
        return _MEMO[k]
    return g


for _f in ("source_locked", "at_work", "phase_of", "env_roots"):
    globals()[_f] = _memo(globals()[_f])


class memo:
    """`with guard.memo():` the state of every workspace is read once for all the paths asked inside it."""

    def __enter__(self):
        global _MEMO
        self.old, _MEMO = _MEMO, {}
        return self

    def __exit__(self, *exc):
        global _MEMO
        _MEMO = self.old
        return False


# A patch of Codex's edit tool (`apply_patch`, tests/driver/logs/codex-hook-input.json): the files it adds, changes,
# deletes and moves to, absolute or relative to the agent's folder
PATCH_FILE = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.MULTILINE)


def patched(text: str, cwd: Path) -> list[Path]:
    """The files a patch writes, resolved."""
    return [(p if (p := Path(m)).is_absolute() else cwd / p).resolve() for m in PATCH_FILE.findall(text)]


def _shell(cmd) -> str:
    """A command given as its words (`["bash", "-lc", "<command>"]`) or as one string: the string."""
    if isinstance(cmd, list):
        w = [str(x) for x in cmd]
        if len(w) == 3 and w[0].rsplit("/", 1)[-1] in ("bash", "sh", "zsh") and w[1] in ("-c", "-lc"):
            return w[2]
        import shlex
        return shlex.join(w)
    return cmd if isinstance(cmd, str) else ""


def judge(data: dict, reg: dict) -> None:
    """One tool call a harness is about to make (its hook's input; Claude Code's and Codex's have the same shape):
    raises Denied when a rule says no. Told by the input's shape, not by the program: a `command` is a shell command,
    or a patch of an edit tool (its files are judged as writes); a `file_path` is a file a tool reads or writes."""
    tool = data.get("tool_name", "")
    ti = data.get("tool_input", {}) or {}
    cwd = Path(data.get("cwd") or os.getcwd()).resolve()
    if "command" in ti:
        cmd = _shell(ti.get("command"))
        if not cmd.lstrip().startswith("*** Begin Patch"):
            check_bash(cmd, cwd, reg)
        if "*** Begin Patch" in cmd:            # a patch, or a shell command that hands one to a patch tool
            for p in patched(cmd, cwd):
                check_path(p, reg)
                check_outside(p, cwd, reg)
        return
    fp = ti.get("file_path") or ti.get("notebook_path")
    if fp:
        p = Path(fp)
        p = (p if p.is_absolute() else cwd / p).resolve()
        if tool in ("Read", "Grep", "Glob"):
            check_read(p, reg)
        else:
            check_path(p, reg)
            check_outside(p, cwd, reg)
    elif tool == "Grep" and ti.get("path"):
        p = Path(ti["path"])
        check_read((p if p.is_absolute() else cwd / p).resolve(), reg)


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except Exception:  # noqa: BLE001
        return
    reg = load_registry()
    if not reg:
        return
    try:
        judge(data, reg)
    except Denied as d:
        say(d)
        log(d, data, reg)


def log(d: Denied, data: dict, reg: dict) -> None:
    """One line per denial in the workspace's .tak/guard/denied.jsonl (tak/driver/frozen.py counts them for REPORT, and
    leaves out of its check afterwards what the hook already stopped). A line that cannot be written is left out: the
    denial stands."""
    try:
        cwd = Path(data.get("cwd") or os.getcwd()).resolve()
        ws = d.ws or next((Path(w) for w in reg if under(cwd, Path(w).resolve())), None)
        if ws is None:
            return
        ti = data.get("tool_input") or {}
        what = ti.get("command") or ti.get("file_path") or ti.get("notebook_path") or ti.get("path") or ""
        import time
        line = json.dumps({"at": time.time(), "rule": d.rule, "tool": data.get("tool_name", ""),
                           "agent": os.environ.get("TAK_AGENT_LOG", ""), "what": str(what)[:500]})
        f = ws / ".tak" / "guard" / "denied.jsonl"
        f.parent.mkdir(exist_ok=True)
        fd = os.open(f, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, (line + "\n").encode())
        finally:
            os.close(fd)
    except Exception:  # noqa: BLE001, S110
        pass


if __name__ == "__main__":
    main()
