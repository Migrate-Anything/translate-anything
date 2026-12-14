"""Which model and effort each work unit runs on (config key `models`).

  "models": {
    "default":  {"model": "strong", "effort": "high"},
    "agent":    {"scaffolder": {"model": "mid"}, "integrator": {"effort": "medium"}},
    "escalate": {"after_attempts": 1, "model": "strong", "effort": "high"},
    "small_leaf": {"max_tokens": 4000, "model": "mid"},
    "tiers":    {"strong": "gpt-6.2-sol"},
    "external": {"codewiki": {"main_model": "claude-sonnet-5-5", "cluster_model": "claude-sonnet-5-5"}},
    "map":      {"opus": "fai/DeepSeek-V4-Pro", "sonnet": "fai/DeepSeek-V4-Flash", "haiku": "fai/DeepSeek-V4-Flash"},
    "compact_window": 350000,
    "driver":   {"effort": "max"}
  }

A model is a tier (`strong`, `mid`, `cheap`) or any name the run's agent program takes. A tier is named by config
`tiers`, else by the program's card (`[harness.models]` of profiles/harnesses/<name>/harness.toml: Claude Code's are
Opus, Sonnet, Haiku), else not at all: the agent runs on the program's own default model. A name is passed on as
written; the program, not the kit, says whether it has it. The built-in block names tiers only, so it holds for every
program. An effort is one of EFFORTS; the card turns it into the program's word (`[harness.efforts]`).
Most specific wins, field by field: escalate -> small_leaf -> agent -> default -> the driver's model.
Anything set in the workspace config beats the built-in DEFAULT_MODELS (so a `default` set by you wins over the
built-in `agent.scaffolder`). The built-in block names only the agents that do not run on its default.
`escalate`: a unit that already had `after_attempts` tries runs its next try on the stronger model.
`small_leaf`: an implementer unit (implement, or `complete`: the key of the build-fix step) whose source is at most
`max_tokens` (the plan's token estimate) runs on this model. `escalate` still moves its retry up. `"small_leaf": null`
turns it off.
`tiers`: the name of a tier for this run, over the card's (an account without the card's model of a tier).
`external.codewiki`: models for `codewiki generate` (`--main-model/--cluster-model/--fallback-model`);
unset fields keep CodeWiki's own `~/.codewiki/config.json`. Any model name its provider takes.
`map` (Claude Code only): run on other models behind a gateway. tak and its agents still name Claude Code's tiers
(opus, sonnet, haiku; a full claude-<tier>-* id becomes its tier), and each tier is pointed at the mapped model by
the variable the program's card names for it (`[harness.nicknames]`; tak/driver/programs/harness.py `models_env`, printed by
`tak models env`). A program whose card names none gets nothing. Prices of mapped models: config `prices`.
`compact_window` (Claude Code only): the tokens at which Claude Code compacts a conversation (sums up its older part),
set as the variable the card names (`compact_window`) by `tak models env`, for the driver and every agent. Claude
Code knows the window of its own models only: for a model behind a gateway it takes a guess (1,000,000 tokens in
2.1.330), and a session that never compacts dies when the gateway refuses a request. Set it well under the gateway's
limit: a server may count more tokens than Claude Code does (about 14% more, once measured on DeepSeek). At least
MIN_COMPACT_WINDOW.
`driver`: the effort of the headless driver the run scripts start (`claude -p --effort`); unset, `default.effort`
(yours, else the built-in one). Without it the driver took the effortLevel of the machine's settings.json, so one
command ran at two levels on two machines. Its model stays the scripts' --model flag.
"""

from __future__ import annotations

import re
import shlex

from tak.core.util import merge

# In tiers (TIERS): the agent program's card names each (Claude Code: Opus, Sonnet, Haiku).
DEFAULT_MODELS = {
    "default": {"model": "strong", "effort": "high"},
    # Every other agent runs on `default`: its mistake spreads (a test placed in the wrong module, a package the
    # dep-lister misses, a boundary way, a plan, a wrong "agree", "ok" or "done" of a judge or reviewer). These do a
    # close copy, or work tak runs again itself.
    "agent": {
        "env-installer":      {"model": "mid", "effort": "high"},     # installs a tool; tak runs it again
        "recipe-writer":      {"model": "mid", "effort": "high"},     # commands tak runs again on a sample
        "scaffolder":         {"model": "mid", "effort": "medium"},
        "integrator":         {"model": "mid", "effort": "high"},
        "materials-surveyor": {"model": "mid", "effort": "high"},
        "materials-writer":   {"model": "mid", "effort": "high"},
    },
    "escalate": {"after_attempts": 1, "model": "strong", "effort": "high"},
    # small implement units are short, simple work; a miss costs one cheap try, then `escalate`
    "small_leaf": {"max_tokens": 6000, "model": "mid", "effort": "high"},
}

# (phase, agent) pairs `tak next` can send out
DISPATCHED = [("analyze", "source-analyst"), ("analyze", "module-splitter"), ("analyze", "test-placer"),
              ("analyze", "lang-profiler"), ("analyze", "recipe-writer"),
              ("analyze", "bridge-writer"), ("analyze", "test-judge"), ("gen", "generator-porter"), ("gen", "integrator"), ("deps", "dep-lister"), ("deps", "dep-resolver"), ("deps", "dep-architect"), ("boundary", "boundary-designer"), ("env", "env-installer"), ("plan", "planner"),
              ("decide", "decision-reviewer"), ("decide", "planner"),
              ("scaffold", "scaffolder"), ("scaffold", "integrator"),
              ("implement", "implementer"), ("implement", "integrator"),
              ("complete", "implementer"), ("complete", "integrator"), ("complete", "master-fixer"),
              ("review", "code-reviewer"),
              ("tests", "harness-builder"), ("tests", "measure-master"),
              ("testfix", "master-fixer"),
              ("integrate", "hybrid-builder"), ("integrate", "master-fixer"),
              ("resplit", "module-splitter"),
              ("materials", "materials-surveyor"), ("materials", "materials-writer"), ("materials", "materials-reviewer"),
              ("deliver", "deliverer")]
EFFORTS = ["low", "medium", "high", "xhigh", "max"]
KEYS = {"default", "agent", "escalate", "small_leaf", "tiers", "external", "map", "compact_window", "driver"}
# Claude Code reads a smaller window (the variable its card names as `compact_window`) as this one, with no word
MIN_COMPACT_WINDOW = 100_000
# The tiers the kit's models are named by: an agent program's card (`[harness.models]`) or config `tiers` gives each
# its program's name. Not Claude Code's tiers of `map` (MAP_TIERS).
TIERS = ("strong", "mid", "cheap")
MAP_TIERS = ("opus", "sonnet", "haiku")       # the tiers Claude Code lets an env var point at another model
TIER_RE = re.compile(r"^claude-(opus|sonnet|haiku)-")
SMALL_LEAF_PHASES = ("implement", "complete")
EXTERNAL = {"codewiki": ("main_model", "cluster_model", "fallback_model")}


# An agent's name is its role: the key of `models.agent`, the name in the dispatch records and the reports. The agent
# type the runtime starts (a file of agents/) only gives its tools, so one file serves every role with that tool set;
# what a role does is said by its unit's brief alone.
# `unit-master`: the editor's tools and the one that starts sub agents, for the roles that own a whole job: a fix
# loop (tak/phases/common/fixloop.py), the measure (tak/phases/measure/measure.py). No other role starts agents of its own.
TOOLS = {"unit-editor": "Bash, Read, Write, Edit, Grep, Glob",
         "unit-writer": "Bash, Read, Write, Grep, Glob",
         "unit-reader": "Bash, Read, Grep, Glob",
         "unit-master": "Bash, Read, Write, Edit, Grep, Glob, Agent"}
SUB_AGENT_TOOL = "Agent"       # the tool of a tool set that starts sub agents


def starts_agents(toolset: str | None) -> bool:
    """An agent of this tool set may start agents of its own."""
    return SUB_AGENT_TOOL in [t.strip() for t in TOOLS.get(toolset or "", "").split(",")]


ROLE_TYPE = {
    **dict.fromkeys(("acceptance-builder", "deliverer", "dep-architect", "dep-lister", "dep-resolver",
                     "generator-porter", "harness-builder", "hybrid-builder", "implementer", "integrator",
                     "materials-writer", "planner", "scaffolder"), "unit-editor"),
    **dict.fromkeys(("boundary-designer", "bridge-writer", "code-reviewer", "decision-reviewer",
                     "env-installer", "lang-profiler", "materials-reviewer", "materials-surveyor", "module-splitter",
                     "recipe-writer", "source-analyst"), "unit-writer"),
    **dict.fromkeys(("test-judge", "test-placer"), "unit-reader"),
    "master-fixer": "unit-master",
    "measure-master": "unit-master",
}


def agents() -> list[str]:
    """The role names (the keys of `models.agent`)."""
    return sorted(ROLE_TYPE)


def agent_type(role: str) -> str:
    """The file of agents/ a role runs as: its tool set. A role with none is a mistake of the kit, not of a run. What
    an agent program calls that tool set is its card's to say (`toolsets` of profiles/harnesses/<name>/harness.toml:
    Claude Code names the file `<plugin>:<file>`)."""
    return ROLE_TYPE[role]


def phase_key(phase: str) -> str:
    """Dispatch phase -> config key: the fix loop of a split repo's final check (`wirefix`) shares `testfix`, the
    one of a module's mixed build (`intfix`) shares `integrate`."""
    if phase == "intfix":
        return "integrate"
    if phase == "buildfix":                     # the agent that owns a build no unit's file breaks
        return "complete"                       # (tak/testing/target/buildplace.py) is completing the code
    if phase == "measure":                      # the half of the measure built beside the phases
        return "tests"                          # (tak/phases/measure/measure.py) is the tests phase's work, done early
    return "testfix" if phase == "wirefix" else phase


def pick(spec: dict | None) -> dict:
    return {k: spec[k] for k in ("model", "effort") if isinstance(spec, dict) and spec.get(k)}


def _chain(models: dict, agent: str, small: bool = False) -> dict:
    out = {}
    for spec in (models.get("default"), (models.get("agent") or {}).get(agent),
                 models.get("small_leaf") if small else None):
        out |= pick(spec)
    return out


def small_leaf(models: dict, base: dict | None = None) -> dict:
    """The small-leaf rule in force ({} when off): the user's block wins over the built-in one, field by field."""
    if "small_leaf" in models and not models["small_leaf"]:
        return {}
    return merge((base or {}).get("small_leaf") or {}, models.get("small_leaf") or {})


def is_small(models: dict, phase: str, agent: str, size: int | None, base: dict | None = None) -> bool:
    sl = small_leaf(models, base)
    return (bool(sl) and size is not None and agent == "implementer" and phase_key(phase) in SMALL_LEAF_PHASES
            and size <= int(sl.get("max_tokens") or 0))


def resolve(models: dict, phase: str, agent: str, attempts: int = 0, base: dict | None = None,
            size: int | None = None) -> dict:
    """{"model", "effort"} for one unit; a missing field means "inherit the driver's".
    `models` is the user's block; `base` (the built-in defaults) only fills what it leaves open.
    `size`: the unit's source tokens, for `small_leaf`."""
    small = is_small(models, phase, agent, size, base)
    out = _chain(base or {}, agent, small) | _chain(models, agent, small)
    esc = {} if "escalate" in models and not models["escalate"] else \
        merge((base or {}).get("escalate") or {}, models.get("escalate") or {})
    if esc and attempts >= int(esc.get("after_attempts", 1)):
        out |= pick(esc)
    return out


def user_models(ws) -> dict:
    return ws.top.state.get("config", {}).get("models") or {}


def name(ws, model: str | None, card) -> str | None:
    """The name an agent program gets for `model`: a tier (TIERS) becomes config `models.tiers`' name for it, else the
    card's (`card`: the run's agent program, tak/driver/programs/harness.py), else None (the program's own default model). Any
    other name is the program's to take, as written: no list of names to check it against, so a model of a program
    the kit does not know still runs."""
    if model not in TIERS:
        return model
    if mine := (user_models(ws).get("tiers") or {}).get(model):
        return mine
    return card.models.get(model)       # (tak/driver/programs/harness.py model_of)


def named(ws, spec: dict, card) -> dict:
    """`spec` with its model named for the program (`name`, then `tier` under a gateway `map`); no model, and
    `default` True, when the program's own default is meant."""
    if not spec.get("model"):
        return spec
    m = name(ws, spec["model"], card)
    return {**spec, "model": tier(ws, m)} if m else {**{k: v for k, v in spec.items() if k != "model"}, "default": True}


def for_unit(ws, phase: str, uid: str, agent: str, size: int | None = None, *, card) -> dict:
    """The model and effort of a unit that goes out: its own tries of this phase are counted here (`escalate`).
    `card`: the run's agent program (tak/driver/programs/harness.py `of`), read once by a caller that names many units. No
    model: the program's default."""
    out = resolve(user_models(ws), phase, agent, ws.attempts(phase, uid), base=DEFAULT_MODELS, size=size)
    out = named(ws, out, card)
    out.pop("default", None)
    return out


def model_map(ws) -> dict:
    return user_models(ws).get("map") or {}


def compact_window(ws) -> int | None:
    """The tokens at which Claude Code compacts a conversation (config `compact_window`); None: not set."""
    return user_models(ws).get("compact_window") or None


def runs_on(ws, model: str | None) -> str | None:
    """The gateway model a tier (or a claude-<tier>-* id) runs on, by config `map`; None without one."""
    return model_map(ws).get(tier(ws, model or "")) if model else None


def tier(ws, model: str) -> str:
    """With a `map`, a full claude-<tier>-* id becomes its tier, so the gateway gets the mapped model."""
    m = TIER_RE.match(model or "") if model_map(ws) else None
    return m.group(1) if m else model


def driver_effort(ws) -> str:
    """The driver's effort: config `models.driver.effort`, else `models.default.effort` (the user's, else built-in)."""
    m = merge(DEFAULT_MODELS, user_models(ws))
    return (m.get("driver") or {}).get("effort") or (m.get("default") or {}).get("effort") or "high"


def driver_env(ws, driver: str) -> list[str]:
    """Shell lines for a launcher of the driver, after the ones that say the run's models to its program
    (tak/driver/programs/harness.py `models_env`): MODEL (`driver`, the driver's model, as its tier under a map; no line
    for "") and EFFORT (`driver_effort`). The two names are the run scripts' own (scripts/translate.sh)."""
    return ([f"MODEL={shlex.quote(tier(ws, driver))}"] if driver else []) + [f"EFFORT={driver_effort(ws)}"]


def _model_ok(m) -> bool:
    """A tier, or any name an agent program takes (a word with no spaces): the program says whether it has it."""
    return isinstance(m, str) and bool(m.strip()) and not any(c.isspace() for c in m)


def validate(models) -> list[str]:
    if not isinstance(models, dict):
        return ["models must be an object"]
    errs = [f"unknown models key '{k}' (use {sorted(KEYS)})" for k in models if k not in KEYS]
    names = set(agents())

    def spec(where, s, extra=()):
        if not isinstance(s, dict):
            errs.append(f"{where} must be an object like {{\"model\": ..., \"effort\": ...}}")
            return
        for k, v in s.items():
            if k == "model" and not _model_ok(v):
                errs.append(f"{where}: model {v!r} is not a name (a tier {list(TIERS)}, or the name of a model the "
                            "agent program takes, with no spaces)")
            elif k == "effort" and v not in EFFORTS:
                errs.append(f"{where}: unknown effort '{v}' (use {EFFORTS})")
            elif k not in ("model", "effort", *extra):
                errs.append(f"{where}: unknown field '{k}'")

    if "default" in models:
        spec("models.default", models["default"])
    if "driver" in models:
        spec("models.driver", models["driver"])
        if isinstance(models["driver"], dict) and "model" in models["driver"]:
            errs.append("models.driver: only `effort`; the driver's model is the run script's --model flag")
    for a, s in (models.get("agent") or {}).items():
        if a not in names:
            errs.append(f"models.agent: unknown agent '{a}' (an agent name, the same in every phase: {sorted(names)})")
        spec(f"models.agent.{a}", s)
    if sl := models.get("small_leaf"):
        spec("models.small_leaf", sl, extra=("max_tokens",))
        if isinstance(sl, dict) and not (isinstance(sl.get("max_tokens", 0), int) and sl.get("max_tokens", 0) >= 0):
            errs.append("models.small_leaf.max_tokens must be an integer >= 0")
    if esc := models.get("escalate"):
        spec("models.escalate", esc, extra=("after_attempts",))
        if isinstance(esc, dict) and not (isinstance(esc.get("after_attempts", 1), int) and esc.get("after_attempts", 1) >= 1):
            errs.append("models.escalate.after_attempts must be an integer >= 1")
    for key, names, example in (("tiers", TIERS, "strong"), ("map", MAP_TIERS, "opus")):
        got = models.get(key, {})
        if not isinstance(got, dict):
            errs.append(f"models.{key} must be an object like {{\"{example}\": \"<model>\"}} with tiers {list(names)}")
            got = {}
        for t, m in got.items():
            if t not in names:
                errs.append(f"models.{key}: unknown tier '{t}' (use {list(names)})")
            elif not _model_ok(m):
                errs.append(f"models.{key}.{t} must be a model name (no spaces)")
    cw = models.get("compact_window")
    if cw is not None and not (isinstance(cw, int) and not isinstance(cw, bool) and cw >= MIN_COMPACT_WINDOW):
        errs.append(f"models.compact_window must be a number of tokens >= {MIN_COMPACT_WINDOW} (Claude Code reads a "
                    f"smaller one as {MIN_COMPACT_WINDOW} and does not say so)")
    ext = models.get("external", {})
    if not isinstance(ext, dict):
        errs.append("models.external must be an object like {\"codewiki\": {\"main_model\": ...}}")
        ext = {}
    for tool, s in ext.items():
        if tool not in EXTERNAL:
            errs.append(f"models.external: unknown tool '{tool}' (use {sorted(EXTERNAL)})")
        elif not isinstance(s, dict):
            errs.append(f"models.external.{tool} must be an object")
        else:
            for k, v in s.items():
                if k not in EXTERNAL[tool]:
                    errs.append(f"models.external.{tool}: unknown field '{k}' (use {list(EXTERNAL[tool])})")
                elif not (isinstance(v, str) and v.strip()):
                    errs.append(f"models.external.{tool}.{k} must be a model name")
    return errs


def external(ws, tool: str) -> dict:
    """The models the user set for an outside tool (e.g. CodeWiki); empty fields are left out."""
    s = ((user_models(ws).get("external") or {}).get(tool)) or {}
    return {k: v for k, v in s.items() if k in EXTERNAL.get(tool, ()) and v}


def shown(row: dict) -> str:
    """The model of a row of `table`, as the reports print it."""
    return row.get("model") or ("(the program's default)" if row.get("default") else "(driver)")
