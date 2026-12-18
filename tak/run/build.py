"""Serialised builds with diagnostics filtered to the caller's files.

Many agents edit one shared target tree concurrently. `tak build` takes a global
lock (so cargo & friends don't fight over their own locks / target dir) and
reports errors *in the caller's owned files* separately from errors elsewhere,
so an agent is never blocked by a sibling's half-written file.

An error is a unit's when a reader of the tool's format (a reader script beside the target's profile, the profile's
`diag_regex` with its levels from `diag_levels`) puts it in a file of that unit. The text reader (blocks with the word "error") only drafts: in a
check that exits 0 it reads nothing, and its errors are in no unit's scope. A failed build none of whose errors such a
reader puts in a unit's file (only errors with no file, as a linker's; only files no unit owns; only the text reader's;
none read) is `unplaced`: it does not fail every unit, the whole-build check that holds it waits for the one
agent that owns the whole build (tak/testing/target/buildplace.py).
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from tak.core import logs
from tak.run.recipe import CMD, run_reader
from tak.run.ws import Workspace

NO_BUILD = ("no build command: the target's recipe has none (tak/run/recipe.py), so nothing was built and no "
            "build error can be seen")
TEXT_LOC = re.compile(r"(?P<file>[\w./\\-]+\.[A-Za-z0-9]+):(?P<line>\d+)")


def canon(f: str) -> str:
    """Canonical relative path: no leading './', OS-normalised."""
    return str(Path(f.removeprefix("./")))


def _norm(ws: Workspace, f: str) -> str:
    p = Path(f)
    if p.is_absolute():
        try:
            return str(p.resolve().relative_to(ws.target.resolve()))
        except ValueError:
            return str(p)
    return canon(f)


def parse_text(ws: Workspace, output: str) -> list[dict]:
    """Blocks that hold the word "error". A guess, not a reader of the tool's format: a warning that says "error"
    counts too, and the first file:line in a block need not be where the error is. So each one is `by: text`: it
    names no unit's file (scope_ok), and a failed build read only this way is unplaced (build()); a check that
    exits 0 has no error from it (parse_diagnostics)."""
    diags = []
    for block in re.split(r"\n(?=\S)", output):
        if not re.search(r"(?i)\berror\b", block):
            continue
        m = TEXT_LOC.search(block)
        diags.append({"level": "error", "file": _norm(ws, m.group("file")) if m else "",
                      "line": int(m.group("line")) if m else None, "text": block[:4000], "by": "text"})
    return diags


DIAG_LEVELS = {"error": ["error"], "warning": ["warning"]}


def level_of(raw: str | None, levels: dict | None = None) -> str:
    """A diagnostic's level as the profile's `diag_levels` names them: "error", "warning", or "note" for any other
    word the tool prints (tsc's `message`), which counts as neither. No level group in the regex: every line is an
    error (Go prints none)."""
    if raw is None or raw == "":
        return "error"
    lv = {**DIAG_LEVELS, **(levels or {})}
    w = raw.strip().lower()
    for k in ("error", "warning"):
        if w in {x.lower() for x in lv.get(k) or []}:
            return k
    return "note"


def parse_regex(ws: Workspace, pattern: str, output: str, levels: dict | None = None) -> list[dict]:
    """One diagnostic per line the profile's `diag_regex` matches (groups: file, line, text; level optional,
    default error; its words are the profile's `diag_levels`), with the indented lines right after it (Go:
    `pkg/x.go:4:41: undefined: foo`, vet's `vet: pkg/x.go:...`). The same message twice (a build and a vet both
    report it) is kept once."""
    rx = re.compile(pattern)
    diags, seen, cur = [], set(), None
    for line in output.splitlines():
        m = rx.match(line)
        if m:
            g = m.groupdict()
            lvl = level_of(g.get("level"), levels)
            key = (g["file"], g.get("line"), g.get("text"))
            if key in seen:
                cur = None
                continue
            seen.add(key)
            cur = {"level": lvl, "file": _norm(ws, g["file"]), "line": int(g["line"]) if g.get("line") else None,
                   "text": line}
            diags.append(cur)
        elif cur is not None and line[:1] in (" ", "\t") and len(cur["text"]) < 4000:
            cur["text"] += "\n" + line
        else:
            cur = None
    for d in diags:
        d["text"] = d["text"][:4000]
    return diags


def parse_by_command(ws: Workspace, cmd: str, stdout: str, stderr: str) -> list[dict]:
    """The recipe's own build reader (tak/run/recipe.py): it prints [{file, line?, level?, text}]. A reader that
    fails reads nothing (the text reader then looks at a failed build)."""
    got, _ = run_reader(cmd, stdout, stderr, cwd=ws.target)
    diags = []
    for d in got if isinstance(got, list) else []:
        if isinstance(d, dict) and str(d.get("text") or "").strip():
            lvl = str(d.get("level") or "error").lower()
            diags.append({"level": lvl if lvl in ("error", "warning") else "note",
                          "file": _norm(ws, str(d.get("file") or "")) if d.get("file") else "",
                          "line": int(d["line"]) if str(d.get("line") or "").isdigit() else None,
                          "text": str(d["text"])[:4000]})
    return diags



# the build readers tak has, by name (tak/testing/readers.py); a recipe's own is {"cmd"}
BUILD_READERS = {"regex": parse_regex, "text": parse_text}


def read_errors(ws: Workspace, prof, stdout: str, stderr: str) -> list[dict]:
    """What a reader of the tool's format (the profile's `diag_regex`, its reader script) finds in an output, the
    text reader never: [] where the profile has only that one. For an output that is not the build check's (a test
    command that could not build its tests): the exit code of such a command says nothing of where."""
    if prof.diagnostics == "regex":
        return parse_regex(ws, prof.diag_regex, stdout + "\n" + stderr, getattr(prof, "diag_levels", None))
    if prof.diagnostics.startswith(CMD):
        return parse_by_command(ws, prof.diagnostics[len(CMD):], stdout, stderr)
    return []


def parse_diagnostics(ws: Workspace, prof, stdout: str, stderr: str, returncode: int) -> list[dict]:
    """The check's output read by the target profile's `diagnostics`: regex (`diag_regex`), cmd:<a reader script>
    or text.
    When a structured reader finds no error in a failed check (the tool died before compiling), the text reader
    looks at it too. A check that exits 0 has no error from the text reader: the exit code is the fact."""
    if prof.diagnostics != "regex" and not prof.diagnostics.startswith(CMD):
        return parse_text(ws, stdout + "\n" + stderr) if returncode != 0 else []
    diags = read_errors(ws, prof, stdout, stderr)
    if returncode != 0 and not any(d["level"] == "error" for d in diags):
        diags += parse_text(ws, stdout + "\n" + stderr)
    return diags


def problem_text(res: dict, what: str = "build errors") -> str:
    """What a check says about a build that did not pass: why it did not finish, or its errors."""
    return f"the build did not finish: {res['fatal']}" if res.get("fatal") else what


def owner_of(owner: dict[str, str], f: str) -> set[str]:
    """The units whose file an error's path is: the file itself, or its tail (`frontend/lexer.rs` of
    src/frontend/lexer.rs); a path outside the target (a toolchain's, a package's) is no unit's."""
    while f.startswith(("./", "../")):
        f = f.split("/", 1)[1]
    if not f or f.startswith("/"):
        return set()
    if f in owner:
        return {owner[f]}
    return {u for o, u in owner.items() if o.endswith("/" + f)}


_KEY_NUM = re.compile(r"\d+")


def _key(ws: Workspace, parts: list[str]) -> str:
    """The same failure gets the same key in the next build: the target's own path and numbers (counts, columns,
    times) are left out."""
    root = str(ws.target.resolve())
    lines = sorted({_KEY_NUM.sub("N", p.replace(root, "").strip()) for p in parts if p.strip()})
    return "build:" + hashlib.sha256("\n".join(lines[:40]).encode("utf-8", "replace")).hexdigest()[:12]


# What a unit reads when its own files are clean and the whole build fails. The end of the sentence changed with the
# rule, no error behind it: it named the failure-router, which is gone.
UNPLACED_NOTE = ("the build fails and no error it reads is in a file of a unit ({why}): read the whole output with "
                 "`{show}`. If your change caused it, fix it now; if not, tak gives it to one agent that owns the "
                 "whole build")
UNPLACED_WHY = {"no_file": "the errors name no file", "no_unit_file": "the errors are in files no unit owns",
                "text_reader": "only the text reader found errors, a guess by the word \"error\"",
                "none_read": "the profile's reader found no error in it"}


def unplaced_of(ws: Workspace, errors: list[dict], returncode: int, output: str,
                owner: dict[str, str] | None) -> dict | None:
    """A failed build none of whose errors a reader of the tool's format (cargo's JSON, the profile's diag_regex)
    puts in a file of a unit: no unit's scope holds it, so it goes to the agent that owns the whole build
    (tak/testing/target/buildplace.py) instead of past every unit. A build with an error in a unit's file is not unplaced: that error is fixed first
    (cargo's summary `aborting due to 2 previous errors` names no file and goes with it)."""
    if returncode == 0:
        return None
    sure = [d for d in errors if d.get("by") != "text"]
    if any(d["file"] and (owner_of(owner, d["file"]) if owner is not None else True) for d in sure):
        return None
    why = ("none_read" if not errors else "text_reader" if not sure else
           "no_unit_file" if any(d["file"] for d in sure) else "no_file")
    texts = [d["text"] for d in (sure or errors)]
    if not texts:
        tail = [x for x in output.splitlines() if x.strip()][-30:]
        key = _key(ws, tail)
    else:
        key = _key(ws, [t.splitlines()[0] if t.strip() else t for t in texts])
    show = logs.ref(ws, key)                # the build's log is saved under this key too (build())
    return {"key": key, "why": why, "errors": [t[:1500] for t in texts[:5]],
            "note": UNPLACED_NOTE.format(why=UNPLACED_WHY[why], show=show)}


def file_errors(res: dict, per_file: int = 3) -> dict[str, list[str]]:
    """A build's errors by the file they are in, read by a reader of the tool's format (the text reader's are guesses,
    left out); an error in no file (a summary such as `aborting due to 2 previous errors`, a linker's) is left out."""
    out: dict[str, list[str]] = {}
    for e in res.get("error_index") or []:
        if e.get("file") and e.get("by") != "text":
            out.setdefault(e["file"], [])
            if len(out[e["file"]]) < per_file:
                out[e["file"]].append(e["text"])
    return out


def scope_view(res: dict, files: list[str]) -> dict:
    """Re-slice one whole-workspace build result for a unit's files."""
    fs = {canon(f) for f in files}
    mine = [e["text"] for e in res.get("error_index", []) if e["file"] in fs and e.get("by") != "text"]
    out = {"ok": res["ok"], "cmd": res["cmd"], "errors_in_scope": mine[:30],
           "errors_elsewhere": res.get("errors_total", 0) - len(mine),
           "scope_ok": not mine and not res.get("fatal")}
    if res.get("unplaced"):
        out["unplaced"] = res["unplaced"]
    return out
