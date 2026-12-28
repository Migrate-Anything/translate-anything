"""The commands of each side of a run: a recipe an agent writes, tak runs.

tak measures the new code by running commands: it builds the target, runs its tests, runs one test again for a fixer,
runs a program of either side (acceptance, probes), installs the source's packages. The commands of each side are one
file, `.tak/recipes/<side>.json` (the top workspace's: the modules of a split repo share it), written by the
recipe-writer agent and checked by running it on a small sample program (tak/phases/analyze/recipecheck.py): a build error
must be seen, a failing test must read as failing. Once it passes it is frozen: tak copies it there from the agent's
draft (`.tak/recipes/draft/`), and no other agent may change it (hooks/guard.py).

The language profiles (lang.toml, target.toml) only draft a recipe (a hint, `draft`): their command fields read as a
recipe, and a target's [sample] (its small program) as the recipe's sample (`sample_of`). `overlay` puts a frozen recipe over the profile's fields (Workspace.profile), so every place that runs a
command reads the recipe, and a field the recipe does not have is empty there (the recipe is the whole answer). With
no frozen recipe the profile's own fields stand (a run made before, a unit test, a recipe unit dropped): the draft.

A reader is how tak reads a command's output. A test reader is the name of one tak has (tak/testing/readers.py,
`tak parse --list`) or
{"cmd": a command}: it gets the runner's stdout on its stdin (TAK_STDERR: a file with the runner's stderr) and prints
the COMMON form of test results:
    {"tests": [{"name", "status": "pass"|"fail"|"skip", "file"?, "path"?, "line"?, "output"?}],
     "build_error"?: "<text>", "lost"?: N}
`path` is how the runner names a test when that is not its file (a test binary, a package): the round's key is
test:<path, else file>$<name>. `lost`: tests that did not end (a suite cut short), not passed and not named.
A build reader is text, {"regex", "levels"?} or {"cmd"} printing [{"file", "line"?, "level"?, "text"}].
A list reader (list_tests) is a name or {"cmd"} printing the common form, each test with its `file` (status `skip`
for a test the runner would skip, else left out), and `"failed_files": {file: why}` for files that did not load.
A reader the kit ships for a tool (profiles/<side>/<lang>/runner/, a target's packages/) is named in a profile as
cmd:<command> (the packages command: its cmd), and a runner or a script in the build, test, list and snippet
commands, with {target_dir} (the target profile's folder) or {kit} (the kit's root): filled when the profile is loaded
(tak/profiles/pairs.py fill_readers), so the recipe drafted from it names the script by its path.
Inside a recipe, `{recipe}` is the folder of its own files (a reader script, a helper). Every place that reads a
recipe's commands reads them through `resolved` (`{recipe}` filled), never the file as it is: the profile overlay, the
check on a sample program, the delivery's builds. The other placeholders of a command are the values tak fills when
it runs it (PLACES: which names each command gets, and how they are filled).
"""
from __future__ import annotations

import dataclasses
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from tak.core.util import read_json, rmtree, run_proc, write_atomic

SIDES = ("source", "target")
CMD = "cmd:"                     # a reader that is a command the recipe gives, in a profile field

# recipe key path -> profile field (Side / Target); readers and list_tests are mapped on their own
TARGET_FIELDS = {("env",): "run_env", ("out_dir",): "out_dir", ("out_dir_env",): "out_dir_env",
                 ("build", "cmd"): "check", ("build", "scope"): "check_scope", ("release", "cmd"): "build",
                 ("test", "build"): "test_build", ("test", "cmd"): "test", ("test", "path"): "test_path",
                 ("test", "env"): "test_env", ("run_one",): "test_filter",
                 ("run_program", "cmd"): "snippet_run", ("run_program", "file"): "snippet_file",
                 ("packages",): "packages", ("fetch", "cmd"): "spike_install", ("fetch", "env"): "spike_env",
                 ("format", "cmd"): "fmt_fix"}
SOURCE_FIELDS = {("env",): "run_env", ("setup",): "env_setup", ("refresh",): "env_refresh",
                 ("installed",): "installed", ("run_program", "cmd"): "probe_run",
                 ("run_program", "setup_error"): "setup_error"}
FACTS = ("exts", "out_dir", "out_dir_env")    # not commands: a recipe that leaves one out keeps the profile's
# profile fields read with the recipe's readers and list command (fields_of maps them itself)
READER_FIELDS = {"target": ("diagnostics", "diag_regex", "diag_levels", "test_parser", "test_list"),
                 "source": ("test_list",)}
# A profile field that holds a command tak runs has a key of the recipe (TARGET_FIELDS, SOURCE_FIELDS,
# READER_FIELDS: the recipe's command runs, the profile's is its draft), or is here with the reason it needs none
# tests/core/test_command_fields.py reads tak/ for the fields it runs.
NO_RECIPE_KEY = {
    "symbols": "the symbols table (tak/testing/target/symbols.py) is a surer reader of the code's names than the regexes; "
               "when there is none or it fails, the checks read the regexes and REPORT says so: it measures nothing "
               "the run delivers on, and changes no file",
    "dependents": "acceptance mining's search for repos that use the library (a query of a code host, no build): "
                  "when it fails no repo is mined, and a line says so",
    "example_run": "runs the kit's own bridge examples when the kit checks a profile (tak/phases/analyze/examples.py), "
                   "never the run's code",
    "tool_build": "a draft of the generator-porter's own commands (tak/units/gen.py `gen.commands`): the agent's "
                  "answer is what runs",
    "tool_run": "a draft of the generator-porter's own commands (tak/units/gen.py `gen.commands`): the agent's "
                "answer is what runs",
}


def by_agent(ws) -> bool:
    """The run's recipes are the agent's to write (config `rules.recipe`, "agent" when not set), not the profile's."""
    return (ws.top.config.get("rules") or {}).get("recipe", "agent") == "agent"


def recipes_dir(ws) -> Path:
    return ws.top.tak / "recipes"


def path(ws, side: str) -> Path:
    """The frozen recipe of a side."""
    return recipes_dir(ws) / f"{side}.json"


def files_dir(ws, side: str, draft: bool = False) -> Path:
    """The folder of a recipe's own files (reader scripts, its sample program)."""
    return recipes_dir(ws) / ("draft" if draft else "") / side


def draft_path(ws, side: str) -> Path:
    """Where the recipe-writer writes its answer."""
    return recipes_dir(ws) / "draft" / f"{side}.json"


def load(ws, side: str) -> dict | None:
    """The frozen recipe of a side as written (`{recipe}` not filled), or None. A command to run: `resolved`."""
    return _read(path(ws, side))


def tools(ws, side: str) -> list[str] | None:
    """The programs a side's frozen recipe says its commands run (its `tools`: what `tak doctor` lists, what a yolo
    run's installer is asked for, what stops the run when missing), or None: no frozen recipe."""
    rec = load(ws, side)
    if rec is None:
        return None
    return [t.strip() for t in rec.get("tools") or [] if isinstance(t, str) and t.strip()]


def _get(rec: dict, keys: tuple):
    cur = rec
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur


def _put(rec: dict, keys: tuple, value) -> None:
    if value in (None, "", [], {}):
        return
    cur = rec
    for k in keys[:-1]:
        cur = cur.setdefault(k, {})
    cur[keys[-1]] = value


def resolved(ws, side: str, draft: bool = False) -> dict | None:
    """A side's recipe as every command of it is run: `{recipe}` filled with the folder of its own files. The frozen
    one, or (draft) the recipe-writer's answer being checked; None when there is none."""
    rec = load(ws, side) if not draft else _read(draft_path(ws, side))
    return None if rec is None else _fill(rec, str(files_dir(ws, side, draft=draft)))


def _read(p: Path) -> dict | None:
    try:
        r = read_json(p) if p.is_file() else None
    except ValueError:
        return None
    return r if isinstance(r, dict) else None


def _fill(value, folder: str):
    if isinstance(value, str):
        return value.replace("{recipe}", folder)
    if isinstance(value, list):
        return [_fill(v, folder) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, folder) for k, v in value.items()}
    return value


# ---------------------------------------------------------------- placeholders: what tak fills in each command
# side -> {a command's key path (`*`: any key or list item): (how tak fills it, the names it fills)}. "format": Python's
# str.format (a brace meant as text is written {{ }}); "replace": each name replaced, other braces stay as they are;
# "plain": nothing filled. `{recipe}` is filled in every value first (`resolved`). The run's code that fills them:
# tak/testing/translated/testcmd.py test_command and filter_arg, testmap.py, sourcelist.py _fill, tak/run/build.py,
# tak/source/deps.py, tak/testing/deliver/commands.py, tak/testing/acceptance/run.py.
# Not a placeholder: `$TAK_SLOT` in `list_tests.cmd` is a variable of the shell. A list command that names it says
# two calls of it may run at once, each writing only under its slot; tak then runs the lists side by side and sets it
# (tak/testing/translated/testmap.py `beside`), and `tak verify recipe` measures the claim on the sample (recipe.list_beside).
PLACES = {
    "target": {
        ("build", "cmd"): ("plain", ()),
        ("build", "scope"): ("format", ("scope",)),
        ("build", "reader", "cmd"): ("plain", ()),
        ("release", "cmd"): ("plain", ()),
        ("test", "build"): ("plain", ()),
        # {target_dir} (the target profile's folder) is filled in the profile's test and list commands when it is
        # loaded (tak/profiles/pairs.py fill_readers), so the draft names the kit's runner by its path, and the
        # recipe-writer is not offered the name. Recipe-writers read it as the build's output folder (in an
        # acceptance case's target_flags it is that folder) and wrote another path in its place. tak still fills it
        # when it runs these commands: a recipe frozen before keeps working.
        ("test", "cmd"): ("replace", ("filter",)),
        ("test", "reader", "cmd"): ("plain", ()),
        ("run_one", "one"): ("format", ("name", "path", "binary", "leaf_re")),
        ("run_one", "join"): ("plain", ()),
        ("run_one", "arg"): ("format", ("expr", "qexpr")),
        ("list_tests", "cmd"): ("replace", ("scope",)),
        ("list_tests", "targets"): ("plain", ()),
        ("list_tests", "reader", "cmd"): ("plain", ()),
        ("run_program", "cmd"): ("format", ("target", "file", "name", "tmp")),
        ("run_program", "file"): ("format", ("id",)),
        ("fetch", "cmd"): ("plain", ()),
        ("fetch", "env", "*"): ("replace", ("deps",)),
        ("format", "cmd"): ("replace", ("files",)),
        ("packages", "cmd"): ("plain", ()),
        ("packages", "reader", "cmd"): ("plain", ()),
        ("packages", "files", "*"): ("plain", ()),
    },
    "source": {
        ("setup",): ("format", ("env", "src", "kit")),
        ("refresh",): ("format", ("env", "src", "kit")),
        ("installed", "*"): ("replace", ("env",)),
        ("run_program", "cmd"): ("format", ("env", "file", "tmp", "flags")),
        ("test", "cmd"): ("replace", ("env", "src", "kit")),
        ("test", "reader", "cmd"): ("plain", ()),
        ("list_tests", "cmd"): ("replace", ("env", "src", "kit", "files")),
        ("list_tests", "setup"): ("replace", ("env", "src", "kit")),
        ("list_tests", "targets"): ("replace", ("env", "src", "kit")),
        ("list_tests", "reader", "cmd"): ("plain", ()),
        ("deliver", "*", "*"): ("replace", ("prefix",)),
    },
}
TAK_NAMES = frozenset({"recipe"} | {n for t in PLACES.values() for _, ns in t.values() for n in ns})
# the names tak fills in every command (`resolved`): one left in a command tak runs is the kit's bug, never the
# writer's (another name left may be the writer's: a name tak does not fill in that command, `unknown_places`)
ALWAYS = ("recipe",)
_PLACE = re.compile(r"(?<![{$])\{([A-Za-z_]\w*)\}(?!\})")       # {name}; not ${VAR} of the shell, not {{name}}


def place_of(side: str, keys: tuple) -> tuple | None:
    """(how, names) of the command at `keys` in a side's recipe (PLACES), or None: not a command."""
    for pat, how in PLACES[side].items():
        if len(pat) == len(keys) and all(p in ("*", str(k)) for p, k in zip(pat, keys)):
            return how
    return None


def _strings(value, keys: tuple = ()):
    if isinstance(value, str):
        yield keys, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, (*keys, k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _strings(v, (*keys, i))


def unknown_places(side: str, rec: dict) -> list[str]:
    """The placeholders of a recipe's commands that tak does not fill where they are. In a "format" command every
    unknown {name} fails when it is filled; in the others only a name tak fills in some other command is flagged
    (the writer meant tak's; any other brace is the command's own text, an awk program say)."""
    out = []
    for keys, v in _strings(rec):
        how = place_of(side, keys)
        if how is None:
            continue
        style, names = how
        for n in dict.fromkeys(_PLACE.findall(v)):
            if n == "recipe" or n in names or (style != "format" and n not in TAK_NAMES):
                continue
            where = ".".join(map(str, keys))
            gets = ", ".join("{" + x + "}" for x in ("recipe", *names))
            out.append(f"`{where}` has {{{n}}}, which tak does not fill there (it fills {gets}"
                       + ("; a brace meant as text is written {{ }}" if style == "format" else "") + ")")
    return out


def unfilled(cmd: str) -> list[str]:
    """The names tak fills in every command (ALWAYS) still in a command it is about to run: the kit did not fill
    them."""
    return [n for n in dict.fromkeys(_PLACE.findall(cmd)) if n in ALWAYS]


def places_text(side: str) -> str:
    """The placeholders of each command of a side, for the recipe-writer's brief (from PLACES)."""
    how = {"format": " (filled as Python's str.format: write a brace meant as text as {{ }})",
           "replace": "", "plain": ""}
    lines = []
    for keys, (style, names) in PLACES[side].items():
        if keys[-1] == "cmd" and len(keys) == 3:            # a reader's command: {recipe} only
            continue
        lines.append(f"- `{'.'.join(keys)}`: " + " ".join("{" + n + "}" for n in ("recipe", *names)) + how[style])
    return "\n".join(lines)


# ---------------------------------------------------------------- readers: a recipe's word <-> a profile field
def reader_field(reader) -> str:
    """A test or list reader as a profile field: its name, or CMD + the command."""
    if isinstance(reader, dict) and isinstance(reader.get("cmd"), str):
        return CMD + reader["cmd"]
    return reader if isinstance(reader, str) else ""


def reader_word(field: str):
    """A profile's reader field as a recipe's reader."""
    return {"cmd": field[len(CMD):]} if field.startswith(CMD) else field


def _build_reader_fields(reader) -> dict:
    if isinstance(reader, dict) and isinstance(reader.get("regex"), str):
        return {"diagnostics": "regex", "diag_regex": reader["regex"], "diag_levels": reader.get("levels") or {}}
    if isinstance(reader, dict) and isinstance(reader.get("cmd"), str):
        return {"diagnostics": CMD + reader["cmd"]}
    return {"diagnostics": reader if isinstance(reader, str) and reader else "text"}


def _build_reader_word(t):
    if t.diagnostics == "regex":
        return {"regex": t.diag_regex, **({"levels": t.diag_levels} if t.diag_levels else {})}
    return reader_word(t.diagnostics)


def _list_fields(lt) -> dict:
    if not isinstance(lt, dict) or not lt.get("cmd"):
        return {}
    out = {k: v for k, v in lt.items() if k in ("cmd", "targets", "setup", "only") and v}
    out["parser"] = reader_field(lt.get("reader"))
    return out


def _list_word(tl: dict) -> dict:
    if not tl or not tl.get("cmd"):
        return {}
    out = {k: v for k, v in tl.items() if k in ("cmd", "targets", "setup", "only") and v}
    out["reader"] = reader_word(tl.get("parser") or "")
    return out


# ---------------------------------------------------------------- the profile's draft
# the keys of a profile's [sample] that are the recipe's `sample` (tak/phases/analyze/recipecheck.py reads them), and `files`:
# the whole program, written in the sample folder; the others are read only by `tak verify target`
SAMPLE_KEYS = {"bad": ("file", "text"), "tests": ("name", "status"), "program": ("file", "prints", "files"),
               "package": ("file", "text", "name")}


def sample_of(sample: dict) -> dict:
    """A target profile's [sample] as a recipe's `sample` (new dicts: the profile's own are the loader's cache)."""
    out: dict = {}
    for k, keep in SAMPLE_KEYS.items():
        v = sample.get(k)
        if isinstance(v, dict):
            out[k] = {x: v[x] for x in keep if x in v}
        elif isinstance(v, list):
            out[k] = [{x: e[x] for x in keep if x in e} for e in v if isinstance(e, dict)]
    if isinstance(sample.get("files"), dict):
        out["files"] = dict(sample["files"])
    return out


def draft_of(side: str, prof) -> dict:
    """A side's profile (Side or Target) read as a recipe: the commands tak ran before recipes, field by field."""
    fields = TARGET_FIELDS if side == "target" else SOURCE_FIELDS
    rec: dict = {}
    if prof.exts:
        rec["exts"] = list(prof.exts)
    if prof.tools:
        rec["tools"] = list(prof.tools)
    for keys, f in fields.items():
        _put(rec, keys, getattr(prof, f, None))
    if side == "target":
        if prof.check:
            rec.setdefault("build", {})["reader"] = _build_reader_word(prof)
        if prof.test:
            rec.setdefault("test", {})["reader"] = reader_word(prof.test_parser or "")
        if pk := package_draft(prof):
            rec["packages"] = pk
        if s := sample_of(prof.sample or {}):
            rec["sample"] = s
    if lt := _list_word(prof.test_list or {}):
        rec["list_tests"] = lt
    return rec


def draft(ws, side: str) -> dict:
    """The recipe the kit's profile drafts for this run (empty with hints off: the profile keeps no command)."""
    p = ws.profile_hints
    return draft_of(side, p.side(side))


def fields_of(side: str, rec: dict, base) -> dict:
    """The profile fields a recipe sets over `base` (a Side or Target): every command field, from the recipe or
    empty; a fact (file endings, the build's folder) only when the recipe says it."""
    fields = TARGET_FIELDS if side == "target" else SOURCE_FIELDS
    defaults = {f.name: f.default if f.default is not dataclasses.MISSING else f.default_factory()
                for f in dataclasses.fields(base)
                if f.default is not dataclasses.MISSING or f.default_factory is not dataclasses.MISSING}
    out: dict = {}
    for keys, f in fields.items():
        v = _get(rec, keys)
        if f in FACTS:
            if v not in (None, "", []):
                out[f] = v
        else:
            out[f] = v if v is not None else defaults[f]
    if isinstance(rec.get("exts"), list) and rec["exts"]:
        out["exts"] = [str(e) for e in rec["exts"]]
    out["test_list"] = _list_fields(rec.get("list_tests"))
    if side == "target":
        out.update({"diag_regex": "", "diag_levels": {}})
        out.update(_build_reader_fields(_get(rec, ("build", "reader"))))
        out["test_parser"] = reader_field(_get(rec, ("test", "reader")))
    return out


def overlay(ws, prof):
    """The profile with each side's frozen recipe over its command fields (Workspace.profile)."""
    for side in SIDES:
        rec = resolved(ws, side)
        if rec is None:
            continue
        if side == "target":
            prof.target = dataclasses.replace(prof.target, **fields_of(side, rec, prof.target))
        else:
            prof.source = dataclasses.replace(prof.source, **fields_of(side, rec, prof.source))
            if prof.own is not None:
                prof.own = dataclasses.replace(prof.own, **fields_of(side, rec, prof.own))
    return prof


def package_draft(t) -> dict:
    """The profile's draft of the `packages` command: its `[target.packages]`."""
    return dict(t.packages) if isinstance(t.packages, dict) and t.packages else {}


def freeze(ws, side: str) -> dict:
    """The recipe-writer's answer (checked) becomes the run's recipe: the draft file and its folder are copied. The
    caller then notes the measures the target's commands leave out (tak/phases/analyze/recipecheck.py `_freeze`)."""
    rec = read_json(draft_path(ws, side))
    src, dst = files_dir(ws, side, draft=True), files_dir(ws, side)
    new, old = (dst.with_name(f".{side}.{x}") for x in ("new", "old"))      # copied beside it, then put in its place: a
    for p in (new, old):                                                   # build or a test may be reading the old one
        if p.exists():
            rmtree(p)
    if src.is_dir():
        shutil.copytree(src, new, symlinks=True, ignore=shutil.ignore_patterns("sample", "sample.*"))
    if dst.exists():
        dst.rename(old)
    if new.exists():
        new.rename(dst)
    if old.exists():
        rmtree(old)
    write_atomic(path(ws, side), json.dumps(rec, indent=1, ensure_ascii=False) + "\n")
    return rec


# ---------------------------------------------------------------- running a reader the recipe gives
def run_reader(cmd: str, stdout: str, stderr: str = "", cwd: Path | str | None = None, timeout: int = 600,
               env: dict | None = None):
    """(what the reader printed, read as JSON, or None; why not). The runner's stdout on its stdin, its stderr in
    the file TAK_STDERR names; `env` over the process's (the side's own: a reader that asks the tool too, as
    `cargo metadata` or `go list`, finds it where the runner did)."""
    with tempfile.NamedTemporaryFile("w", suffix=".stderr", delete=False) as fh:
        fh.write(stderr)
        err = fh.name
    try:
        r = run_proc(cmd, cwd=cwd, shell=True, input=stdout, timeout=timeout,
                     env={**os.environ, **(env or {}), "TAK_STDERR": err})
    except (subprocess.SubprocessError, OSError) as e:
        return None, f"the reader `{cmd}` did not run: {e}"
    finally:
        Path(err).unlink(missing_ok=True)
    if r.returncode != 0:
        return None, f"the reader `{cmd}` failed (exit {r.returncode}): {(r.stderr or r.stdout)[-1500:]}"
    try:
        return json.loads(r.stdout), ""
    except ValueError as e:
        return None, f"the reader `{cmd}` printed no JSON ({e}): {r.stdout[:500]!r}"


def from_common(obj) -> dict:
    """The common form of test results as tak's results: {total, passed, failed, ignored, ignored_names,
    pass_rate, tests: [{name, path, status, stdout, line?}], build_error?}. A test skipped is ignored (not passed)."""
    tests, skipped = [], []
    for t in (obj.get("tests") if isinstance(obj, dict) else None) or []:
        if not isinstance(t, dict) or not str(t.get("name") or "").strip():
            continue
        name = str(t["name"])
        st = str(t.get("status") or "").lower()
        if st == "skip":
            skipped.append(name)
            continue
        tests.append({"name": name, "path": str(t.get("path") or t.get("file") or ""),
                      "status": "pass" if st == "pass" else "fail",
                      "stdout": str(t.get("output") or ""), **({"line": t["line"]} if t.get("line") else {})})
    passed = sum(t["status"] == "pass" for t in tests)
    lost = obj.get("lost") if isinstance(obj, dict) else 0
    total = len(tests) + (lost if isinstance(lost, int) and lost > 0 else 0)
    data = {"total": total, "passed": passed, "failed": len(tests) - passed, "ignored": len(skipped),
            "ignored_names": skipped, "pass_rate": round(passed / total, 4) if total else 0.0, "tests": tests}
    if isinstance(obj, dict) and obj.get("build_error"):
        data["build_error"] = str(obj["build_error"])
    return data


def list_common(obj) -> dict:
    """The common form of a list reader as tak reads it: {"tests": [{name, file, path, line, ignored}],
    "failed_files": {file: why}, "build_error": "<text>" | ""}."""
    tests = []
    for t in (obj.get("tests") if isinstance(obj, dict) else None) or []:
        if not isinstance(t, dict) or not str(t.get("name") or "").strip():
            continue
        f = str(t.get("file") or "")
        try:
            line = int(t.get("line") or 0)
        except (TypeError, ValueError):
            line = 0
        tests.append({"name": str(t["name"]), "file": f, "path": str(t.get("path") or f), "line": line,
                      "ignored": str(t.get("status") or "").lower() == "skip"})
    ff = obj.get("failed_files") if isinstance(obj, dict) else None
    return {"tests": tests, "failed_files": {str(k): str(v) for k, v in ff.items()} if isinstance(ff, dict) else {},
            "build_error": str(obj.get("build_error") or "") if isinstance(obj, dict) else ""}


def to_common(data: dict) -> dict:
    """tak's results in the common form (`tak parse`)."""
    out = [{"name": t["name"], "status": t["status"], **({"file": t["path"]} if t.get("path") else {}),
            **({"output": t["stdout"]} if t.get("stdout") else {})} for t in data.get("tests") or []]
    out += [{"name": n, "status": "skip"} for n in data.get("ignored_names") or []]
    return {"tests": out, **({"build_error": data["build_error"]} if data.get("build_error") else {})}


def section(ws) -> list[str]:
    """REPORT.md: where each side's commands came from, and the commands the run measured with."""
    out = []
    for side in SIDES:
        rec = load(ws, side)
        rc = ws.receipt("analyze", f"recipe.{side}") or {}
        if rec is not None:
            how = ("written by the recipe-writer and passed its check on a sample program" if rc.get("ok") and
                   not rc.get("settled") else "written by the recipe-writer, taken with its check still failing "
                   "(see How far to trust)")
        elif rc:
            how = "none: the kit's profile stood as the recipe (its draft)"
        else:
            continue
        p = ws.profile.side(side)
        pk = p.packages if side == "target" and isinstance(p.packages, dict) else {}
        cmds = ({"build": p.check, "test": p.test, "test reader": p.test_parser or "none",
                 "run_program": p.snippet_run,
                 "packages": ((pk.get("cmd") or "") + (f" (reader {pk.get('reader') or 'json'})" if pk else "")).strip()
                 or "none: which packages the code uses is not measured"} if side == "target" else
                {"setup": p.env_setup, "run_program": p.probe_run})
        out += [f"- {side}: {how}"] + [f"  - {k}: `{v}`" for k, v in cmds.items() if v]
    # not at the top: tak.run.recipewrong imports this file
    from tak.run import recipewrong
    return ["", "## Commands the run measured with", "",
            "Each side's recipe (`.tak/recipes/<side>.json`): the commands every measure ran.", "", *out, "",
            *recipewrong.section(ws)] if out else []
