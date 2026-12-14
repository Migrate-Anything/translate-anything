"""The agent program (the "harness": Claude Code, Codex, ...) that runs one agent as a process of its own: the one
place that reads its card and starts it.

A card, profiles/harnesses/<name>/harness.toml, says how the program is called: its name, the arguments that start
one agent with no person at the keyboard, how the task reaches it, what to set in its environment, how to ask the
model one short question. What is particular to a program is in its card; this module names no program and no flag.
Only `program` and `args` are needed: such a card starts an agent, and how it ended is read from its exit code
(tak/driver/programs/plain.py). A program whose output says more (an error's words, the tokens and cost) has a reader, a
module of tak/driver/programs/ the card names, with three functions: `agent_end`, `answered`, `usage`. Two more keys are for
`tak doctor` alone: `login`, the arguments that ask the program whether it is logged in, and `tested`, the program's
version the card was tried with (a machine with an older one is warned: a flag may be missing there). `session` is
for a person: how to talk a review over in an interactive session of the program, which the runner (scripts/translate.sh)
says when it stops at one; `{dir}` is the folder to start it in, `{args}` the run's arguments. `nicknames` names
the short model names the program takes and the variable behind each: with it, what an agent starts runs on the
agent's own model (`own_model`). `toolset_env` gives the agents of one tool set variables of their own, over `env`
(an agent that owns a whole job waits long on one command, another asks its model again within seconds: what is
cheapest for one is not for the other). The run's config reaches the program by variables the card names
(`models_env`):
under `models.map` each mapped short name's variable (`nicknames`) says its model and the variables of `map_unset`
are unset, and `models.compact_window` is set as the variable `compact_window` names. `process` is the name a
session of the program has as a process: tak finds the session that drives a run by it (`driver_process`), and asks
it of one card only, the driver's (`DRIVER`).

The kit names its models by tier (strong, mid, cheap: tak/run/models.py) and its efforts by five words (low ... max).
A card's `models` table gives the program's model for each tier, and its `efforts` table the program's word for each
effort. A tier the card has no model for runs on the program's own default (no `--model`); a card with no `efforts`
takes the kit's words as they are.

The run's config `harness` picks the card: a folder's name of profiles/harnesses/, or the path of a folder that holds a
harness.toml (a program the kit has no card for). The cards are read from the kit, never from the run's copy of the
profiles (as the providers' cards, tak/profiles/cards.py providers_dir): they say how to call a program of this
machine, which changes between a run's start and its resume, and an old run's copy has none.

Not to be confused with the difftest harness (`tak verify harness`, the `harness-builder` role): that one is the
program a run builds to compare the old code with the new.

Not covered: the driver of the Workflow route (scripts/lib.sh starts it, and Claude Code's Workflow tool starts its
agents); a program with no way to run without a person, or one that needs a server running first; an argument that
must hold a `{word}` as written.
"""
from __future__ import annotations

import importlib
import os
import re
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from tak.core.util import KIT_MARK, PLUGIN_ROOT, TakError
from tak.driver.programs import ends
from tak.driver.task import HOLE
from tak.profiles import folder
from tak.run import env as runenv
from tak.run import models
from tak.run.registry import ensure_registered

FILE = "harness.toml"
DEFAULT = "claude-code"
DRIVER = DEFAULT                   # the program a driver of the Workflow route is a session of
HOLES = ("budget", "cwd", "effort", "kit", "model", "prompt", "toolset", "ws")
PROMPTS = ("arg", "stdin")
KEYS = ("program", "version", "login", "tested", "reader", "prompt", "args", "probe", "toolsets", "models", "efforts",
        "env", "toolset_env", "nicknames", "compact_window", "map_unset", "session", "process")
VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")    # a name a shell takes in `export NAME=...` and `unset NAME`
COMM = 15                          # the letters the kernel keeps of a process's name (/proc/<pid>/comm)
SESSION_HOLES = ("args", "dir")        # `session`: the folder to start the session in, the run's arguments
PLAIN = "plain"                    # the reader of a card that names none: the exit code is all it reads
READER_FUNCS = ("agent_end", "answered", "usage")
QUESTION = "Reply with the word ok."
VERSION = re.compile(r"\d+(?:\.\d+)+")    # the version in what a program prints for it: "codex-cli 0.170.0"


@dataclass(frozen=True)
class Card:
    name: str
    path: Path                                               # the card's file
    program: str
    args: tuple                                              # each: an argument, or a tuple of them (a group)
    prompt: str = "arg"
    version: tuple = ()
    login: tuple = ()                                        # arguments that end with 0 when the program is logged in
    tested: str | None = None                                # the program's version the card was tried with
    probe: tuple = ()
    reader: str = PLAIN
    toolsets: dict = field(default_factory=dict)
    models: dict = field(default_factory=dict)               # the kit's tier -> the program's model
    efforts: dict = field(default_factory=dict)              # the kit's effort -> the program's
    env: dict = field(default_factory=dict)
    toolset_env: dict = field(default_factory=dict)          # a tool set of the kit -> its agents' own variables
    nicknames: dict = field(default_factory=dict)            # a short model name -> the variable that says its model
    compact_window: str | None = None                        # the variable that says when it compacts a conversation
    map_unset: tuple = ()                                    # variables unset while config `models.map` is set
    session: str | None = None                               # how a person talks a review over in a session of it
    process: str | None = None                               # the name a session of it has as a process


class Command(NamedTuple):
    argv: list[str]
    stdin: str | None                                        # the task, when the card sends it that way
    env: dict | None = None                                  # variables of this agent alone (`own_env`)


def cards_dir() -> Path:
    """The kit's own folder of cards, also while a command reads a run's copy of the profiles."""
    return folder.kit_profiles_dir() / "harnesses"


def names() -> list[str]:
    d = cards_dir()
    return sorted(p.name for p in d.iterdir() if (p / FILE).is_file() and not p.name.startswith("_")) \
        if d.is_dir() else []


def is_path(value: str) -> bool:
    """Config `harness` names a folder that holds a card, not a card of the kit."""
    return "/" in value


def norm(value) -> str:
    """Config `harness` as a run keeps it: a path made absolute (the run's commands start in other folders)."""
    if not isinstance(value, str) or not value.strip():
        raise TakError(f"harness is the name of a folder of profiles/harnesses/ (the kit has: {', '.join(names())}) or "
                       f"the path of a folder that holds a {FILE}, not {value!r}")
    return str(Path(value).expanduser().resolve()) if is_path(value) else value


def holes(part) -> list[str]:
    return [h for s in ([part] if isinstance(part, str) else part) for h in HOLE.findall(s)]


def _is_part(p) -> bool:
    """An argument, or a group of them."""
    return isinstance(p, str) or (isinstance(p, list) and bool(p) and all(isinstance(x, str) for x in p))


def _all_holes(parts, groups: bool = True) -> list[str]:
    """The holes of an array of arguments being checked (parts of a wrong shape have none); `groups` False: only
    those outside a group, which every agent's command has."""
    return [h for p in parts if _is_part(p) and (groups or isinstance(p, str)) for h in holes(p)]


def _args_problems(key: str, parts, prompt: str) -> list[str]:
    if not isinstance(parts, list) or not parts:
        return [f"`{key}` is a non-empty array of arguments"]
    bad = []
    for i, p in enumerate(parts):
        if not _is_part(p):
            bad.append(f"`{key}`[{i}] is an argument (a string) or a group of them (an array of strings, left out "
                       "when one of its holes has no value)")
            continue
        bad += [f"`{key}`[{i}]: unknown hole {{{h}}} (known: {', '.join('{' + x + '}' for x in HOLES)})"
                for h in holes(p) if h not in HOLES]
        if isinstance(p, list) and not holes(p):
            bad.append(f"`{key}`[{i}]: a group with no hole is never left out; write its arguments without brackets")
    if prompt == "arg" and "prompt" not in _all_holes(parts, groups=False):
        bad.append(f"prompt = \"arg\" needs a {{prompt}} in `{key}`, outside a group")
    if prompt == "stdin" and "prompt" in _all_holes(parts):
        bad.append(f"prompt = \"stdin\": `{key}` takes no {{prompt}}")
    return bad


def _reader_problems(name) -> list[str]:
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        return [f"`reader` is the name of a module of tak/driver/programs/, not {name!r}"]
    try:
        mod = importlib.import_module(f"tak.driver.programs.{name}")
    except ImportError:
        return [f"reader `{name}`: there is no tak/driver/programs/{name}.py"]
    lacks = [f for f in READER_FUNCS if not callable(getattr(mod, f, None))]
    return [f"reader `{name}`: tak/driver/programs/{name}.py has no {', '.join(lacks)}"] if lacks else []


def _name_ok(v) -> bool:
    return isinstance(v, str) and bool(v.strip()) and not any(c.isspace() for c in v)


def _var_ok(v) -> bool:
    """The name of a variable: it is written into a line a shell evals (`models_env`, `start`)."""
    return isinstance(v, str) and bool(VARIABLE.fullmatch(v))


def _models_problems(names, efforts) -> list[str]:
    bad = []
    if not (isinstance(names, dict) and all(_name_ok(x) for x in names.values())):
        bad.append("`models` is a table of tier = \"the program's model\" (a name with no spaces)")
    else:
        bad += [f"models: unknown tier `{k}` (known: {', '.join(models.TIERS)})" for k in names if k not in models.TIERS]
    if not (isinstance(efforts, dict) and all(_name_ok(x) for x in efforts.values())):
        bad.append("`efforts` is a table of the kit's effort = \"the program's\" (a word with no spaces)")
    elif efforts and sorted(efforts) != sorted(models.EFFORTS):
        # a level left out would reach the program as the kit's word, which it may not take: the card says each
        bad.append(f"efforts: name each of the kit's efforts ({', '.join(models.EFFORTS)}), the nearest the program has "
                   f"for one it lacks; " + ", ".join([*(f"`{k}` is not one" for k in efforts if k not in models.EFFORTS),
                                                      *(f"`{k}` is missing" for k in models.EFFORTS if k not in efforts)]))
    return bad


def problems(raw: dict) -> list[str]:
    """Everything wrong with a card's [harness] table, each in one sentence; none: the card can be used."""
    if not isinstance(raw, dict) or not raw:
        return ["it has no [harness] table"]
    bad = [f"unknown keys {sorted(k for k in raw if k not in KEYS)} (known: {', '.join(KEYS)})"] \
        if any(k not in KEYS for k in raw) else []
    if not (isinstance(raw.get("program"), str) and raw["program"].strip()):
        bad.append("`program` is missing (the program's name on PATH)")
    prompt = raw.get("prompt", "arg")
    if prompt not in PROMPTS:
        bad.append(f"`prompt` is one of {', '.join(PROMPTS)}, not {prompt!r}")
    if "args" not in raw:
        bad.append("`args` is missing (the arguments that start one agent, an array)")
    for key in ("args", "probe"):
        if key in raw:
            bad += _args_problems(key, raw[key], prompt)
    for key in ("version", "login"):
        v = raw.get(key, [])
        if not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
            bad.append(f"`{key}` is an array of arguments")
    if "tested" in raw and not (isinstance(raw["tested"], str) and VERSION.search(raw["tested"])):
        bad.append(f"`tested` is the program's version the card was tried with (\"1.2.3\"), not {raw['tested']!r}")
    sets = raw.get("toolsets", {})
    if not (isinstance(sets, dict) and all(isinstance(x, str) and x for x in sets.values())):
        bad.append("`toolsets` is a table of tool set = the value of {toolset}")
    else:
        bad += [f"toolsets: unknown tool set `{k}` (known: {', '.join(sorted(models.TOOLS))})"
                for k in sets if k not in models.TOOLS]
        if sets and isinstance(raw.get("args"), list) and "toolset" not in _all_holes(raw["args"]):
            bad.append("`toolsets` is set but `args` has no {toolset}")
    bad += _models_problems(raw.get("models", {}), raw.get("efforts", {}))
    env = raw.get("env", {})
    if not (isinstance(env, dict) and all(isinstance(x, str) for x in env.values())):
        bad.append("`env` is a table of NAME = \"value\"")
    own = raw.get("toolset_env", {})
    if not (isinstance(own, dict) and all(isinstance(t, dict) and all(_var_ok(k) and isinstance(v, str)
                                                                      for k, v in t.items()) for t in own.values())):
        bad.append("`toolset_env` is a table of tool set = a table of NAME = \"value\"")
    else:
        bad += [f"toolset_env: unknown tool set `{k}` (known: {', '.join(sorted(models.TOOLS))})"
                for k in own if k not in models.TOOLS]
    nick = raw.get("nicknames", {})
    if not (isinstance(nick, dict) and all(_var_ok(x) for x in nick.values())):
        bad.append("`nicknames` is a table of a short model name = \"the variable that says which model it means\"")
    if "compact_window" in raw and not _var_ok(raw["compact_window"]):
        bad.append("`compact_window` is the name of the variable that says at how many tokens the program compacts a "
                   f"conversation, not {raw['compact_window']!r}")
    unset = raw.get("map_unset", [])
    if not (isinstance(unset, list) and all(_var_ok(x) for x in unset)):
        bad.append("`map_unset` is an array of the names of the variables to unset while config `models.map` is set")
    if "reader" in raw:
        bad += _reader_problems(raw["reader"])
    if "session" in raw:
        v = raw["session"]
        if not (isinstance(v, str) and v.strip()):
            bad.append("`session` is a string: how a person talks a review over in a session of the program")
        elif extra := sorted(set(HOLE.findall(v)) - set(SESSION_HOLES)):
            bad.append(f"session: unknown holes {extra} (known: {', '.join(SESSION_HOLES)})")
    if "process" in raw and not (_name_ok(raw["process"]) and len(raw["process"]) <= COMM):
        bad.append(f"`process` is the name the program's process has (what `ps -o comm` prints: one word, at most "
                   f"{COMM} characters), not {raw['process']!r}")
    return bad


def _file(value: str) -> Path:
    return Path(value) / FILE if is_path(value) else cards_dir() / value / FILE


def load(value: str = DEFAULT) -> Card:
    """The card config `harness` names (`norm`). A card that cannot be used is refused, with all that is wrong."""
    f = _file(value)
    if not f.is_file():
        where = f"no {FILE} in {f.parent}" if is_path(value) else f"no card `{value}` in {cards_dir()}"
        raise TakError(f"harness: {where} (the kit has: {', '.join(names()) or 'none'}; a card of your own: the path "
                       f"of a folder that holds a {FILE})")
    raw = folder.read_toml(f).get("harness", {})
    if bad := problems(raw):
        raise TakError(f"harness card {f}: " + "; ".join(bad))

    def parts(key):
        return tuple(p if isinstance(p, str) else tuple(p) for p in raw.get(key, []))
    return Card(name=f.parent.name, path=f, program=raw["program"], args=parts("args"),
                prompt=raw.get("prompt", "arg"), version=tuple(raw.get("version", [])),
                login=tuple(raw.get("login", [])), tested=raw.get("tested"), probe=parts("probe"),
                reader=raw.get("reader", PLAIN), toolsets=dict(raw.get("toolsets", {})),
                models=dict(raw.get("models", {})), efforts=dict(raw.get("efforts", {})), env=dict(raw.get("env", {})),
                toolset_env={k: dict(v) for k, v in raw.get("toolset_env", {}).items()},
                nicknames=dict(raw.get("nicknames", {})), compact_window=raw.get("compact_window"),
                map_unset=tuple(raw.get("map_unset", [])), session=raw.get("session"), process=raw.get("process"))


def of(ws=None) -> Card:
    """The card of a run (its config `harness`); with no run, the kit's default."""
    return load((ws.top.config.get("harness") if ws is not None else None) or DEFAULT)


def driver_process() -> str | None:
    """The name a driver's session has as a process: `process` of the card of the program a driver is a session of
    (`DRIVER`). Not the run's card: only that program has drivers, whatever program the run's own agents are. None
    when its card names none or cannot be read (a kit folder with no cards): tak then finds no driver session, and
    every person's session is "manual" (tak/driver/dispatch.py driver_id), so two of them on one run are not told
    apart; a run that sends a workflow reads the card again and stops on what is wrong with it."""
    try:
        return load(DRIVER).process
    except TakError:
        return None


def model_of(card: Card, tier: str) -> str | None:
    """The program's name for one of the kit's tiers (models.TIERS); None when its card has none, and the agent then
    runs on the program's own default model (its `--model` group is left out)."""
    return card.models.get(tier)


def effort_of(card: Card, effort: str | None) -> str | None:
    """The program's word for one of the kit's efforts; a card with no `efforts` table takes the kit's words."""
    return card.efforts.get(effort, effort) if effort else None


def cwd(ws) -> Path:
    """The folder an agent starts in: the run's scratch folder, so a file written to a relative path after a failed
    `cd` lands there (tak/run/scratch.py)."""
    return ws.top.root / ".scratch"


def _fill(card: Card, key: str, values: dict) -> list[str]:
    """`key` of the card (`args`, `probe`) with its holes filled, in ONE pass (a task that holds `{model}` as text is
    not filled again). A group goes when one of its holes has no value; an argument outside a group must have its."""
    def sub(s: str) -> str:
        return HOLE.sub(lambda m: values[m[1]], s)
    out = []
    for p in getattr(card, key):
        lacks = [h for h in holes(p) if values.get(h) is None]
        if isinstance(p, str):
            if lacks:
                raise TakError(f"harness card {card.path}: `{key}` needs {{{lacks[0]}}}, and nothing gives it here "
                               "(put the argument in a group of its own if it may be left out)")
            out.append(sub(p))
        elif not lacks:
            out += [sub(x) for x in p]
    return out


def own_model(card: Card, ws, model: str | None, toolset: str | None) -> dict:
    """The variables that make every agent this agent starts run on the agent's own model: each short model name of
    the card (`nicknames`) pointed at it. The run's models are the user's to set (`tak models`), and a sub agent is
    started by its parent's program, with a model argument tak never sees.

    With every agent of a run on a cheap model, the agent that owned the test-fix loop started one of its sub agents
    with the model `opus`, and that one cost 86% of the loop's money. Tried on Claude Code 2.1.332, an agent on a
    cheap model told to start a sub agent with the model `opus`: with no variable the sub agent ran on Opus; with
    CLAUDE_CODE_SUBAGENT_MODEL set to the agent's model it still ran on Opus (the argument wins); with the
    nickname's own variable pointed at the agent's model it ran on that model (the same for `sonnet` and `fable`).

    None for an agent that starts no agents (its tool set, models.starts_agents: the variables also move the
    program's own small calls, so the others are left as they are), for one on the program's default model (no name
    to point at), and for one whose model is itself a short name that nothing maps: a variable pointed at a short
    name sends that word to the API as the model (HTTP 404, tried). Under a gateway `map` the agent's model is a
    tier, and the name is the model the map gives it."""
    if not (card.nicknames and model and models.starts_agents(toolset)):
        return {}
    own = (models.runs_on(ws, model) if ws is not None else None) or model
    return {} if own in card.nicknames else dict.fromkeys(card.nicknames.values(), own)


def own_env(card: Card, ws, model: str | None, toolset: str | None) -> dict:
    """The variables of one agent alone, set over the card's `env` and the run's (`models_env`): what the card gives
    the agents of its tool set (`toolset_env`), then the names that hold what it starts on its own model
    (`own_model`)."""
    return {**card.toolset_env.get(toolset or "", {}), **own_model(card, ws, model, toolset)}


def models_env(card: Card, ws) -> list[str]:
    """Shell lines that say the run's config `models` to the card's program, by the variables the card names; a
    program whose card names none gets no line. Under `models.map`, each mapped short name the card has a variable
    for (`nicknames`) is pointed at its model, and the variables of `map_unset` are unset: one model for every sub
    agent would undo the per-agent choice. `models.compact_window` is set as the card's `compact_window` variable;
    without the config key, a value in the environment reaches the program as before. The runner evals the lines
    before a driver (`tak models env`), `start` before each agent."""
    mp = models.model_map(ws)
    out = [f"export {card.nicknames[t]}={shlex.quote(m)}" for t, m in sorted(mp.items()) if t in card.nicknames]
    out += [f"unset {v}" for v in card.map_unset] if mp else []
    if card.compact_window and (cw := models.compact_window(ws)):
        out.append(f"export {card.compact_window}={cw}")
    return out


def command(card: Card, ws=None, *, prompt: str, model: str | None = None, effort: str | None = None,
            toolset: str | None = None, budget: str | None = None, key: str = "args") -> Command:
    """The command that starts one agent with this task. `toolset`: the kit's name of the agent's tool set
    (models.agent_type), turned into the program's by the card; a card with no such table starts every agent the
    same. `model` is the program's name already (models.name); `effort` is the kit's, turned into the program's by
    the card (`effort_of`). `ws`: the run (None for a question that belongs to no run: `probe`)."""
    by_arg = card.prompt == "arg"
    values = {"prompt": prompt if by_arg else None, "model": model, "effort": effort_of(card, effort), "budget": budget,
              "toolset": card.toolsets.get(toolset) if toolset else None, "kit": str(PLUGIN_ROOT),
              "ws": str(ws.top.root) if ws is not None else None, "cwd": str(cwd(ws)) if ws is not None else None}
    return Command([card.program, *_fill(card, key, values)], None if by_arg else prompt,
                   own_env(card, ws, model, toolset))


def version(card: Card, timeout: float = 10) -> str | None:
    """The first line the program prints for the card's `version` arguments (each program says it its own way:
    "2.1.329 (Claude Code)", "codex-cli 0.170.0"); None when the card has none or the program is not there."""
    if not card.version or not shutil.which(card.program):
        return None
    try:
        r = subprocess.run([card.program, *card.version], capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = [x.strip() for x in (r.stdout or r.stderr).splitlines() if x.strip()]
    return lines[0][:200] if r.returncode == 0 and lines else None


def _numbers(text: str | None) -> tuple[int, ...] | None:
    m = VERSION.search(text or "")
    return tuple(int(x) for x in m[0].split(".")) if m else None


def older(card: Card, line: str | None) -> bool | None:
    """The program's version (`line`, what `version` gives) is older than the one the card was tried with (`tested`):
    a flag of the card may be one that version does not have yet. None when either is not known."""
    have, tried = _numbers(line), _numbers(card.tested)
    return None if have is None or tried is None else have < tried


def logged_in(card: Card, timeout: float = 30) -> bool | None:
    """The program says it is logged in (its card's `login` arguments end with 0); None when the card has no such
    arguments or the program is not there. A program that reaches its model by a key or a gateway may say no and still
    run: the caller warns, it does not stop."""
    if not card.login or not shutil.which(card.program):
        return None
    try:
        r = subprocess.run([card.program, *card.login], capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, check=False, env={**os.environ, **card.env})
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


# ---------------------------------------------------------------- one agent, a process of its own
MARK = "TAK_AGENT_LOG"             # in the environment of an agent and of all it starts: its log's path, the mark
                                   # `tak procs sweep --marker` finds what it left by (tak/driver/procs.py)


@dataclass
class Agent:
    """One agent at work: its process, where it writes, when it was started (seconds since the epoch)."""
    proc: subprocess.Popen
    log: Path
    started: float


def reader(card: Card):
    """The module that reads what the card's program writes when an agent ends."""
    return importlib.import_module(f"tak.driver.programs.{card.reader}")


def start(ws, card: Card, cmd: Command, *, log: Path, run_id: str, err: Path | None = None) -> Agent:
    """Start the agent of `cmd` (`command`) for the run `ws`, the same way whatever the program:
    - in the run's scratch folder, with the run's temp dir (not /tmp: on some machines it is RAM shared by every
      user), as a driver is started (scripts/lib.sh);
    - with the kit's `tak` on PATH (`<kit>/bin`), which the task tells it to run: Claude Code puts a plugin's `bin/`
      there itself, another program knows nothing of the kit, and its agent found no `tak`. Before the system's
      folders: it also holds the `pgrep` an agent's wait loop must find (bin/pgrep);
    - with git told not to look for a repo above the workspace's root (GIT_CEILING_DIRECTORIES);
    - with the tools installed for the run on PATH before it (env.sh, written again from the book just before) and
      the run's config `models` said by the card's variables (`models_env`: a model map, the compact window);
    - with the card's own variables, TAK_DRIVER_RUN (`run_id`: tak's commands under it know a run started them)
      and the mark, and without the kit's mark (util.KIT_MARK);
    - with the variables of this agent alone (`cmd.env`, `own_env`), set after the card's and the map's: what the
      card gives the agents of its tool set, and for the agents this agent starts, every short model name means
      the agent's own model, a mapped tier too;
    - in a session of its own, so that stopping it stops all it started and still holds.
    Its output goes to `log`, its errors to `err` (default: `<log>.err`, so that they do not mix with a log of JSON
    lines). The task goes in by an argument (stdin closed) or by stdin, as the card says."""
    ensure_registered(ws)      # an agent of a run missing from the guard's list cannot write in its own workspace
    log = Path(log).resolve()
    err = Path(err) if err else log.with_name(log.name + ".err")
    here = cwd(ws)
    (here / "tmp").mkdir(parents=True, exist_ok=True)
    log.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, **card.env, "TMPDIR": str(here / "tmp"), "TAK_DRIVER_RUN": run_id, MARK: str(log)}
    env["PATH"] = os.pathsep.join([str(PLUGIN_ROOT / "bin"), env.get("PATH", "")])
    # A git started in a folder with no repo of its own climbs the folders above until it finds one. When the
    # workspace lies inside another repo (a person's checkout, a monorepo), an agent's `git commit` in a scratch
    # folder where its `git init` did not run would commit there. git stops climbing at the workspace's root. Not
    # the folder above it: the source repo may lie under that one, and a `git log` from a folder of the source
    # would stop before the source's `.git`. Not held: a git started in the workspace's root itself.
    env["GIT_CEILING_DIRECTORIES"] = os.pathsep.join(
        [str(Path(ws.top.root).resolve()), *([c] if (c := env.get("GIT_CEILING_DIRECTORIES")) else [])])
    # Not the kit's mark: a folder tak removes has every process of the kit's standing in it stopped first
    # (util.stop_inside), and an agent started from a tak command (a job) would carry the mark, it and all its shell
    # starts, so one agent's `rmtree` would stop another agent that stood there. An agent of the Workflow route never
    # has it (its driver has none); tak's own commands get it again from bin/tak.
    env.pop(KIT_MARK, None)
    sh = 'eval "$1"; [[ -f $2 ]] && source "$2"; shift 2; exec "$@"'
    own = [f"export {k}={shlex.quote(v)}" for k, v in sorted((cmd.env or {}).items())]
    argv = ["bash", "-c", sh, "bash", "\n".join([*models_env(card, ws), *own]), str(runenv.write_sh(ws)), *cmd.argv]
    by_stdin = cmd.stdin is not None
    with log.open("w") as out, err.open("w") as errs:
        proc = subprocess.Popen(argv, cwd=here, env=env, start_new_session=True, stdout=out, stderr=errs, text=True,
                                stdin=subprocess.PIPE if by_stdin else subprocess.DEVNULL)
    if by_stdin:
        try:
            proc.stdin.write(cmd.stdin)
            proc.stdin.close()
        except OSError:                # it ended before it read its task: its exit code says so
            pass
    return Agent(proc, log, time.time())


def end(card: Card, agent: Agent, timed_out: bool = False) -> dict:
    """How an agent ended, in the shape the dispatch records are closed from (tak/driver/dispatch.py: `state` "done"
    with no `error` is an agent that ended by itself; `startedAt`, `lastProgressAt` in milliseconds), with what the
    card's reader adds (`end`, the program's word for it; `status`, an HTTP status; `cost`, `turns`, `ms` when it
    says them; `usage`, its tokens and cost, and `calls`, how its calls went, from the functions below). The two times are the starter's, not the
    program's: when `start` ran, and when the log last grew, so a card with one command line has them too.
    `timed_out`: the caller stopped waiting for it."""
    rc = agent.proc.poll()
    e = reader(card).agent_end(agent.log, rc)
    e = {**e, "usage": usage(card, agent.log), "calls": calls(card, agent.log)}
    word = "timeout" if timed_out else e.get("end") or "no result"
    try:
        moved = agent.log.stat().st_mtime
    except OSError:
        moved = agent.started
    return {"error": None, "status": None, **e, "end": word, "state": "done" if word == "success" else "failed",
            "startedAt": int(agent.started * 1000), "lastProgressAt": int(max(agent.started, moved) * 1000)}


def usage(card: Card, log: Path) -> dict | None:
    """The tokens and cost of an agent from what it printed to `log` (the shape of tak/driver/programs/usage.py), by the card's
    reader; None when it cannot tell. A log it cannot read gives None too: the run log then says the agent was not
    measured, and the dispatch still closes."""
    try:
        return _from_log(card, log, "usage")
    except Exception:  # noqa: BLE001 - a reader that cannot be loaded: no number is better than a job that fails
        return None


def _from_log(card: Card, log: Path, name: str):
    """The card's reader's function `name` on `log`; None when the reader has none or it fails on the log."""
    f = getattr(reader(card), name, None)
    if f is None:
        return None
    try:
        return f(Path(log))
    except Exception:  # noqa: BLE001 - any log a program wrote; no number is better than a job that fails on one
        return None


def calls(card: Card, log: Path) -> dict | None:
    """How an agent's calls to the model went, from what it printed to `log` (the shape of tak/driver/programs/usage.py
    `calls`: the models that answered, the tools called and failed, the context compactions), by the card's reader
    when it has a function `calls`. None when the reader has none or cannot read the log: the run log then says "not
    measured", never 0."""
    return _from_log(card, log, "calls")


def actions(card: Card, log: Path) -> dict | None:
    """What an agent did, from what it printed to `log`: {"commands": [...], "writes": [paths]}, by the card's reader
    when it has a function `actions` (tak/driver/frozen.py tells by it which agent changed a file no agent may change);
    None when the reader has none or cannot read the log: the check then goes by the units' times alone."""
    got = _from_log(card, log, "actions")
    return got if isinstance(got, dict) else None


def wait_answer(ws, card: Card, model: str | None, incident: dict, *, label: str, say, sleep=None,
                still: dict | None = None) -> dict:
    """Wait out the model's API (tak/driver/programs/ends.py wait_out), asking the model through the card's program (`probe`)
    after each sleep. `incident`: why it waits (why, detail, reset_at); `still`: what a question with no answer
    says (default: the incident), with no reset time."""
    still = incident if still is None else still
    return ends.wait_out(ws, incident, lambda: None if probe(card, model) else {**still, "reset_at": 0}, label=label,
                         say=say, sleep=sleep)


def probe(card: Card, model: str | None = None, timeout: float = 300) -> bool:
    """One short question to the model through the card's program (its `probe` arguments): True when it answers. A
    card with none cannot ask: True, and the next agent shows whether the API is back."""
    if not card.probe:
        return True
    cmd = command(card, prompt=QUESTION, model=model, key="probe")
    how = {"input": cmd.stdin} if cmd.stdin is not None else {"stdin": subprocess.DEVNULL}
    try:
        r = subprocess.run(cmd.argv, capture_output=True, text=True, timeout=timeout, check=False,
                           env={**os.environ, **card.env}, **how)
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(reader(card).answered(r.stdout, r.returncode))
