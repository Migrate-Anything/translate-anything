"""The run's own copy of the kit's profiles.

Profiles are rules written by hand for the repos their authors had seen, so for a new repo they are a draft. At
`tak init` the whole `profiles/` tree is copied to `.tak/rules/profiles/` with a list of each file's hash
(`profiles.json`). While a command of that run works, `folder.profiles_dir()` is the copy, so every loader
(languages, targets, bridges, builds, boundaries, grammar cards) reads the copy and the kit's files can change on
disk without changing a run. The provider cards (how the model's API fails) and the cards of agent programs (how
one is started: profiles/harnesses/, tak/driver/programs/harness.py) are the runner's own: they are always read from the kit
(cards.providers_dir, harness.cards_dir). No step of a run writes the copy (with hints off, init strips it once); the
guard hook keeps agents out of it. A run made before this has no copy and reads the kit as before.
"""
from __future__ import annotations

import contextlib
import json
import shutil
from pathlib import Path

import tomllib

from tak.core.syntax import FILE
from tak.core.util import file_sha, read_json, rmtree
from tak.profiles import folder
from tak.run.ws import Workspace

SKIP = ("__pycache__", "target", ".git")


def copy_dir(ws) -> Path:
    return ws.top.tak / "rules" / "profiles"


def manifest_path(ws) -> Path:
    return ws.top.tak / "rules" / "profiles.json"


def _hashes(root: Path) -> dict[str, str]:
    out = {}
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(root)
        if f.is_file() and not any(p in SKIP for p in rel.parts):
            out[rel.as_posix()] = file_sha(f)
    return out


def exists(ws) -> bool:
    return copy_dir(ws).is_dir() and manifest_path(ws).is_file()


def make(ws, strip: bool = False) -> None:
    """Copy the kit's profiles into the run (once: a run that has a copy keeps it). `strip` (config hints=off):
    the copy keeps no hint (`strip_hints`)."""
    if exists(ws):
        return
    dst = copy_dir(ws)
    if dst.exists():
        rmtree(dst)
    shutil.copytree(folder.profiles_dir(), dst, ignore=shutil.ignore_patterns(*SKIP))
    if strip:
        strip_hints(dst)
    manifest_path(ws).write_text(json.dumps({"from": str(folder.profiles_dir()), "files": _hashes(dst)}, indent=1))


HINT_KINDS = ("boundaries", "bridges", "builds", "grammars")      # folders of tag files: all hints
KEEP = ("lang", "exts")                                            # what a language profile keeps with hints off


def strip_hints(root: Path) -> None:
    """The copy of a run with hints off (tak/run/hints.py): each language and target keeps only its name and file
    endings, so the kit still knows which files are code in which language, and a language its parser (the
    [syntax] table and syntax.scm, tak/core/syntax.py: facts the code says, read by a real parser, not a hint);
    every other field, the decisions to ask, RULEBOOK and prompts go, and so do the tag folders. The provider cards
    and the cards of agent programs stay: they say how to call the agents, not how to migrate code."""
    for kind in HINT_KINDS:
        rmtree(root / kind, ignore_errors=True)
    for kind, name, table in (("langs", "lang.toml", "source"), ("targets", "target.toml", "target")):
        for d in sorted(p for p in (root / kind).glob("*") if p.is_dir()):
            f = d / name
            whole = tomllib.loads(f.read_text()) if f.is_file() else {}
            raw, syn = whole.get(table, {}), whole.get("syntax", {})
            scm = (d / FILE).read_text() if (d / FILE).is_file() else ""
            rmtree(d)
            if not raw and not syn:
                continue
            d.mkdir()
            keep = "".join(f"{k} = {json.dumps(raw[k])}\n" for k in KEEP if k in raw)
            text = f"[{table}]\n{keep}" if keep else ""
            if syn:
                text += ("\n" if text else "") + "[syntax]\n" + "".join(f"{k} = {_toml_value(v)}\n" for k, v in syn.items())
            f.write_text(text)
            if scm:
                (d / FILE).write_text(scm)


def _toml_value(v) -> str:
    """A value of a [syntax] table as TOML (strings, lists, inline tables)."""
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{json.dumps(k)} = {_toml_value(x)}" for k, x in v.items()) + " }"
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    return json.dumps(v)


def diff(ws) -> dict[str, list[str]]:
    """What the run's copy has that the kit's files it was copied from did not: changed, added, removed."""
    if not exists(ws):
        return {"changed": [], "added": [], "removed": []}
    was = read_json(manifest_path(ws))["files"]
    now = _hashes(copy_dir(ws))
    return {"changed": sorted(f for f in now if f in was and now[f] != was[f]),
            "added": sorted(f for f in now if f not in was),
            "removed": sorted(f for f in was if f not in now)}


def section(ws) -> list[str]:
    """REPORT.md: where the run's profile differs from the one the kit gave it. Nothing when it does not."""
    d = diff(ws)
    if not any(d.values()):
        return []
    out = ["## Profile that differs from the kit", "",
           ("The run reads its own copy of the kit's profiles (`.tak/rules/profiles/`). These files are not what the "
           "kit gave it at the start: no step of the run writes them, so someone changed them by hand."), ""]
    for kind in ("changed", "added", "removed"):
        out += [f"- {kind}: `{f}`" for f in d[kind]]
    return out + [""]


@contextlib.contextmanager
def active(explicit: str | None = None):
    """While a command of a run works, read the run's copy. Quiet when the directory is no run or has no copy."""
    root = None
    try:
        ws = Workspace.locate(explicit)
        if exists(ws):
            root = copy_dir(ws)
    except Exception:  # noqa: BLE001, S110
        pass
    if root is None:
        yield
        return
    with folder.use(root, kit=folder.profiles_dir()):
        yield
