"""The run's own tools: where an agent installs a tool the machine lacks, and the book
that puts it on every command's PATH.

Two knobs say where (config `env`): `env.prefix`, where tools are installed (default <ws>/.tak/env/prefix), and
`env.work_dir`, where they are downloaded and built (default <ws>/.tak/env/work). The kit has no path of any machine
and no list of "how to install which tool": an `env-installer` agent picks the way (a prebuilt download, a user-level
package manager, a build from source), with no `sudo` and no system package manager, and tak measures that the tool
runs (tak/phases/analyze/envcheck.py).

<env.prefix>/env.json   the book: {"path": [folders put first on PATH], "vars": {name: value},
                        "tools": {name: {"version", "source", "commands", "check", "unit"}}}. It lives in the prefix,
                        so runs that share a prefix share what was installed there.
<ws>/.tak/env/env.sh    written from the book: `export PATH=...`, `export NAME=...` (a fixed place in the workspace:
                        the scripts source it before each driver run, an agent before a build or test command).
<ws>/.tak/env/wanted/<unit>.json   any agent of a yolo run that needs a tool the machine lacks: {"tools": [{"tool",
                        "why"}]}; `tak next` has it installed, then the unit goes out again.
<ws>/.tak/env/units/<uid>.json     an install unit: {"group", "tools": [{"tool", "why"}]}.
<ws>/.tak/env/answers/<uid>.json   its answer: {"tools": [{"tool", "commands", "source", "version", "path", "vars",
                        "check"}]}.

tak applies the book to its own process (`apply`, when a command opens the workspace), so every command it runs, every
`shutil.which` and every child process sees the tools, with no `env=` at each call.

Not covered: a machine with no network; a tool that needs system rights (a driver, a newer glibc); that an agent
wrote only into the two folders (the brief says so, a `sudo` and a PATH folder elsewhere are refused, REPORT lists
the commands); a shell the user opened before must source env.sh itself.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import shlex
import shutil
from contextlib import contextmanager
from pathlib import Path

from tak.core.util import read_json, write_atomic, write_json
from tak.run import recipe

PHASE = "env"                     # the dispatch phase of install units (receipts under .tak/receipts/env/)
GROUPS = ("source", "gen", "docs", "target", "kept", "hint", "wanted")
# what each group's tools are for (the brief and a stop say it)
WHY = {
    "source": "the source side's tools, as its recipe names them (the old code's runs: probes, difftest, acceptance)",
    "gen": "code generators the old build runs on files the analysis migrates",
    "docs": "CodeWiki, which writes the source's docs and module tree",
    "target": "the target side's tools, as its recipe names them (build, tests)",
    "kept": "runners of test suites kept as they are",
    "hint": "the tools a language profile suggests, before the run's recipes say which ones their commands run",
    "wanted": "tools an agent of this run asked for",
}
# out of tries, these groups are a line of the warnings book and the run goes on (what the run does without them): a
# kept suite's runner, as before; a profile's hint (the recipe-writer may build another way, and asks for what its
# own commands need); an agent's ask (its unit goes on without the tool, and fails its own tries if it truly needs
# it; a kept suite that asked does not run). The others stop: no step can measure the work without them.
NOT_STOPPING = {
    "kept": "the suites that need them do not run",
    "hint": "the recipe-writer tries its commands without them and asks for what they need (.tak/env/wanted); the "
            "tools its frozen recipe names are the ones that stop the run when missing",
    "wanted": "the units that asked for them go on without them (a kept suite among them does not run)",
}


# ---------------------------------------------------------------- where
def _knob(ws, key: str) -> str:
    return str(((ws.top.config.get("env") or {}).get(key)) or "")


def env_dir(ws) -> Path:
    return ws.top.tak / "env"


def prefix(ws) -> Path:
    return Path(_knob(ws, "prefix") or env_dir(ws) / "prefix")


def work_dir(ws) -> Path:
    return Path(_knob(ws, "work_dir") or env_dir(ws) / "work")


def book_path(ws) -> Path:
    return prefix(ws) / "env.json"


def sh_path(ws) -> Path:
    return env_dir(ws) / "env.sh"


def wanted_dir(ws) -> Path:
    return env_dir(ws) / "wanted"


def unit_path(ws, uid: str) -> Path:
    return env_dir(ws) / "units" / f"{uid}.json"


def answer_path(ws, uid: str) -> Path:
    return env_dir(ws) / "answers" / f"{uid}.json"


def knob_errors(cfg: dict, out: Path) -> list[str]:
    """`tak init`: each knob is an absolute path, not inside the target repo (what is installed there would be
    delivered)."""
    errs = []
    target = (out / "target").resolve()
    for k, v in ((cfg.get("env") or {}) if isinstance(cfg.get("env"), dict) else {}).items():
        if not v:
            continue
        p = Path(str(v))
        if not p.is_absolute():
            errs.append(f"env.{k} must be an absolute path, not {v!r}")
        elif p.resolve() == target or target in p.resolve().parents:
            errs.append(f"env.{k} ({v}) is inside the target repo {target}: what is installed there would be delivered")
    return errs


# ---------------------------------------------------------------- the book
def book(ws) -> dict:
    b = read_json(book_path(ws), default={}) or {}
    return {"path": [str(p) for p in b.get("path") or []], "vars": dict(b.get("vars") or {}),
            "tools": dict(b.get("tools") or {})}


def environ(b: dict, base: dict | None = None) -> dict:
    """`base` (default: this process's environment) with the book on it: its folders first on PATH (once each), its
    variables set."""
    out = dict(os.environ if base is None else base)
    have = out.get("PATH", "").split(os.pathsep) if out.get("PATH") else []
    add = [p for p in b.get("path") or [] if p not in have]
    out["PATH"] = os.pathsep.join([*add, *have])
    out.update({str(k): str(v) for k, v in (b.get("vars") or {}).items()})
    return out


def apply(ws) -> None:
    """Put the book on this process's environment (every command tak runs from here on sees the tools)."""
    try:
        b = book(ws)
    except Exception:  # noqa: BLE001 - a book that cannot be read is no tool
        return
    if b["path"] or b["vars"]:
        os.environ.update(environ(b))


def write_sh(ws) -> Path:
    b = book(ws)
    lines = ["# written by tak from " + str(book_path(ws)) + ": the tools installed for this run",
             *(f"export PATH={shlex.quote(p)}:\"$PATH\"" for p in reversed(b["path"])),
             *(f"export {k}={shlex.quote(str(v))}" for k, v in sorted(b["vars"].items()))]
    p = sh_path(ws)
    # put in place whole: every agent started as a process of its own writes it again just before a shell sources
    # it (tak/driver/programs/harness.py), many at once, and a shell must never read a half-written one
    write_atomic(p, "\n".join(lines) + "\n")
    return p


@contextmanager
def _locked(ws):
    p = prefix(ws)
    p.mkdir(parents=True, exist_ok=True)
    with open(p / ".env.lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def add(ws, uid: str, tools: list[dict]) -> None:
    """A passed install unit's answer goes into the book (locked: units of two groups pass at once), then env.sh and
    this process."""
    with _locked(ws):
        b = book(ws)
        for t in tools:
            for p in t.get("path") or []:
                if str(p) not in b["path"]:
                    b["path"].append(str(p))
            b["vars"].update({str(k): str(v) for k, v in (t.get("vars") or {}).items()})
            b["tools"][t["tool"]] = {"version": str(t.get("version") or ""), "source": str(t.get("source") or ""),
                                     "commands": [str(c) for c in t.get("commands") or []],
                                     "check": str(t.get("check") or ""), "unit": uid}
        write_json(book_path(ws), b)
    write_sh(ws)
    apply(ws)


# ---------------------------------------------------------------- what is missing
def found(tool: str, env: dict | None = None) -> bool:
    """The tool is on PATH (this process's, or `env`'s); a path is a file that runs."""
    if os.sep in tool:
        return os.access(tool, os.X_OK)
    return shutil.which(tool, path=(env or os.environ).get("PATH")) is not None


def absent(ws, tools) -> list[str]:
    """Those of `tools` that are not on this machine: neither on PATH (the run's book applied) nor in the run's
    book (installed for the run and passed their check: a library or a package has no command on PATH). The one
    answer for every step that asks whether a tool is there. `ws` None (no run): PATH alone."""
    booked = _booked(ws)
    return [t for t in tools or [] if not (found(t) or t in booked)]


def run_tools(ws, side: str) -> list[str] | None:
    """The tools a side's commands run, as the run's own word, or None while there is none yet. Someone names
    them; tak never reads a command's words for a program (a word of a shell script is as likely a variable or a
    loop as a program: `f` and `$(readlink -f $(command` were once sent to an installer). The word is:
    - the frozen recipe's `tools`: the recipe-writer ran its commands on a sample with them;
    - the profile's `tools`, when the profile's commands are the run's: `rules.recipe=profile`, or the recipe unit
      was out of tries and the profile's draft stood (no recipe: `[]`, nothing to run);
    - None before that (and for `tak doctor --pair`, no run at all): the profile's `tools` are a hint (group
      `hint`), which the recipe-writer may not use."""
    if getattr(ws, "tak", None) is None:
        return None
    s = ws.profile.side(side)
    if not recipe.by_agent(ws):
        return list(s.tools)
    if (own := recipe.tools(ws, side)) is not None:
        return own
    how = ((ws.top.receipt("analyze", f"recipe.{side}") or {}).get("settled") or {}).get("how")
    return list(s.tools) if how == "draft" else [] if how == "dropped" else None


def wanted(ws) -> list[dict]:
    """What agents asked for (.tak/env/wanted/<unit>.json)."""
    out = []
    for p in sorted(wanted_dir(ws).rglob("*.json")):
        try:
            d = read_json(p, default={}) or {}
        except ValueError:            # half-written: read at the next `tak next`
            continue
        for t in (d.get("tools") if isinstance(d, dict) else d) or []:
            name = t.get("tool") if isinstance(t, dict) else t
            if isinstance(name, str) and name.strip():
                out.append({"tool": name.strip(), "why": f"asked by {p.stem}: "
                            + str(t.get("why") if isinstance(t, dict) else "")[:200]})
    return out


def asks_open(ws, uid: str) -> bool:
    """A yolo run's unit asked for tools (.tak/env/wanted/<uid>.json) that are not installed yet, and the installer
    is not out of tries: the unit waits on it (dispatch.waiting: its return is not a try). Once the tools are there,
    or the installer gave up, its next return counts again."""
    try:
        if not ws.top.config.get("yolo"):
            return False
        files = list(wanted_dir(ws).rglob(f"{uid}.json"))
    except Exception:  # noqa: BLE001 - no run (a unit test's workspace)
        return False
    if not files:
        return False
    gone = set(absent(ws, sorted({it["tool"] for it in wanted(ws) if it["why"].startswith(f"asked by {uid}:")})))
    if not gone:
        return False
    given_up = any(u.get("group") == "wanted" and gone & {t["tool"] for t in u.get("tools") or []}
                   and ws.is_failed(PHASE, i) for i, u in units(ws))
    return not given_up


def _booked(ws) -> set[str]:
    """The tools of the book: installed for this run and passed their check (a library or a package is found by
    its own check, not on PATH)."""
    try:
        return set(book(ws)["tools"])
    except Exception:  # noqa: BLE001 - no run yet (`tak doctor --pair`): no book
        return set()


class Bare:
    """What `needed` reads of a run, before there is one (`tak doctor --pair`): the pair's profiles, no config."""

    def __init__(self, prof):
        self.profile = prof
        self.top = self
        self.config: dict = {}


# ---------------------------------------------------------------- units
def uid_of(group: str, tools: list[str]) -> str:
    h = hashlib.sha256("\n".join(sorted(tools)).encode()).hexdigest()[:6]
    return f"env.{group}.{h}"


def unit(ws, uid: str) -> dict:
    return read_json(unit_path(ws, uid), default={}) or {}


def units(ws) -> list[tuple[str, dict]]:
    return [(p.stem, u) for p in sorted((env_dir(ws) / "units").glob("*.json"))
            if (u := read_json(p, default={}))]


def section(ws) -> list[str]:
    """REPORT.md: where tools were installed, and each one."""
    b = book(ws)
    if not b["tools"]:
        return []
    out = ["## Environment", "",
           (f"Tools installed for this run (in `{prefix(ws)}`, work folder `{work_dir(ws)}`; "
            f"`source {sh_path(ws)}` puts them on a shell's PATH):"), "",
           "| Tool | Version | From | Installed by | Commands |", "|---|---|---|---|---|"]
    for name, t in sorted(b["tools"].items()):
        cmds = "; ".join(f"`{c[:120]}`" for c in t.get("commands") or [])[:600]
        out.append(f"| `{name}` | {t.get('version') or '?'} | {t.get('source') or '?'} | {t.get('unit') or '?'} | "
                   f"{cmds} |")
    return [*out, ""]
