"""The run's config: every key the kit reads, with its default and why (DEFAULT_CONFIG), and the checks of what
`tak init --set` gives (config_errors, value_error). A workspace reads its config as these defaults with the run's
own `--set` values over them (tak/run/ws.py `Workspace.config`)."""

from __future__ import annotations

import difflib

from tak.core.util import size_bytes
from tak.run.models import DEFAULT_MODELS

ON_LEFT = ("deliver", "stop")   # config testfix.on_left
HINTS = ("on", "off")          # config hints (tak/run/hints.py)
SWARMS = ("workflow", "process")   # config swarm (tak/driver/swarm.py)
GUARD_AFTER = ("restore", "warn", "off")    # config guard_after (tak/driver/frozen.py)

# Settings of the fix rounds tak used to count: one agent owns a fix loop now and says when it is done
# (tak/phases/common/master.py). A `--set` of one says so, instead of "unknown config key".
GONE_CONFIG = {k: "one agent owns a fix loop now and decides when it is done: no rule counts its rounds"
               for k in ("k_test", "plateau_rounds", "testfix.route_batch", "testfix.route_wave")}

# Lines of code of the project (below) -> the size of one piece of it, in tokens of code: what `auto` stands for in
# `leaf_token_budget` (what one unit may be) and in `leaf_min_tokens` (the smallest module of the docs' tree). In
# lines: 2,000, 5,000, 10,000 and, from 500,000 lines up, 20,000, at about 12 tokens a line of code. The steps are a
# person's choice, not a fit.
SIZE_STEPS = ((50_000, 24_000), (200_000, 60_000), (500_000, 120_000))
SIZE_TOP = 240_000
SIZE_UNCOUNTED = 24_000                  # the unit budget of a project whose lines nobody counted


def size_by_lines(lines: int) -> int:
    return next((t for limit, t in SIZE_STEPS if lines < limit), SIZE_TOP)


DEFAULT_CONFIG = {
    "max_attempts": 3,            # tries per unit (agent returned) before it is marked failed
    "max_interrupts": 5,          # interrupted runs per unit before it is marked failed
    "fix_sessions": 1,            # times the agent that owns a fix loop is sent while cases are left that are
                                  # its own to fix by its own form; it is sent again only after a session that
                                  # made some case pass (tak/phases/common/fixloop.py). One session of a big
                                  # loop is long (it measures several rounds) and goes on by itself while its
                                  # check fails; more sessions are a choice of the run
    "api_errors": {},             # words, codes or patterns added to the providers' cards for this run (tak/driver/
                                  # ends.py): {own_fault, context, limit, down: [words], refused_status: [codes],
                                  # api_error: [patterns]}
    "stall_minutes": 30,          # watchdog: a running workflow with no move for this long is stuck (process route:
                                  # an agent whose log and the run's files did not move, stopped alone)
    "max_units_per_workflow": 400,
    "leaf_token_budget": "auto",  # the unit budget, in tokens of source code: a plan leaf bigger than this should
                                  # be split by its planner (also the size from which CodeWiki may cut a module
                                  # of the source's docs into sub-modules:
                                  # tak/driver/docs.py size_flags). `auto`: from the project's lines of code
                                  # (SIZE_STEPS below; tak/run/ws.py unit_budget); or a number. Not calibrated
    "leaf_min_tokens": "auto",    # the smallest module of the source's docs' tree, in tokens of code: CodeWiki
                                  # joins a smaller one to its nearest. `auto`: the same size as the unit budget's
                                  # `auto` (tak/driver/docs.py leaf_min_tokens); a number; 0 = CodeWiki's own (1,000)
    "codewiki_bin": "",
    "forbidden_allowed_in": [],   # globs of target files where the target's forbidden patterns are allowed
                                  # (e.g. ["src/ffi/**"] for a C-ABI layer that needs `unsafe`); a human choice
    "yolo": False,                # take every agent decision (analyze, deps) without the human review stop; a tool
                                  # the run needs and the machine lacks is installed by an agent (tak/run/env.py)
    "env": {                      # where a yolo run's agents install the tools the machine lacks (tak/run/env.py)
        "prefix": "",             # the tools, and their book env.json (empty: <ws>/.tak/env/prefix); runs that share
                                  # one share what is installed there
        "work_dir": "",           # downloads and builds (empty: <ws>/.tak/env/work)
    },
    "hints": "on",                # on | off. off: the run reads none of the kit's hand-written knowledge (profiles keep
                                  # only each language's name and file endings; no boundaries, bridges, builds,
                                  # grammars, RULEBOOK; every draft computed by code is empty): the test of whether
                                  # the agents can do without it (tak/run/hints.py). Fixed when the run starts
    "harness": "claude-code",     # the agent program (not the difftest harness) that runs an agent started as a
                                  # process of its own: a folder's name of profiles/harnesses/, or the path of a
                                  # folder that holds a harness.toml (kept absolute). tak/driver/programs/harness.py
    "swarm": "workflow",          # how a dispatch's agents start: workflow (Claude Code's Workflow tool, run by the
                                  # driver) | process (tak starts each one, a process of the harness, in a job:
                                  # tak/driver/swarm.py). A harness other than claude-code always takes process
    "swarm_agents": 10,           # process route: agents at work at once. The Workflow tool never ran more than 10 in
                                  # the driver logs of 88 old runs (big, multi-language and small repos): the same load
    "guard_after": "restore",     # what tak does with a file no agent may change at a step (the guard's freeze
                                  # rules, hooks/guard.py) that an agent changed all the same: restore (put back, the
                                  # unit that surely did it sent again) | warn (booked only) | off. Checked after the
                                  # agents, for every agent program: tak/driver/frozen.py
    "stop_after": "",             # a phase: the run stops once it has moved past it (a cheap partial run;
                                  # `--set stop_after=` goes on)
    "module_gate_lines": 50000,   # a repo split into modules stops after the first module (in the order) over this
                                  # many lines, for a human to see what it cost before the rest is spent
                                  # (`tak modules approve` goes on; 0: no stop). Not skipped by yolo. Provisional:
                                  # the kit has finished no repo over 5,500 lines yet
    "analyze": {                  # the first phase: roles, test strategies, modules (see tak/source/analyze/)
        "module_budget": 100000,  # code lines per module; a bigger repo is split into modules, top-down: one
                                  # module-splitter round per block over the budget, a folder the smallest piece
        "split_rounds": 6,        # a block this many rounds deep is one module over the budget (no endless loops)
        "max_deferred_names": 100,    # Maximum names carried by deferred links in one round: functions, variables, types, and macros.
                                      # An absolute count keeps the limit independent of the round's total links.
        "surface_cap": 200,       # modules.json: surface names per edge (the full list: .tak/analyze/surfaces/)
        "md_rows": 300,           # ANALYSIS.md: rows per table (the full lists are in the json files)
        "big_file_lines": 20000,  # facts: a code file this big gets its own role entry (generated? data? a copy?)
        "resplit": True,          # a module that fails (units failed after their tries, a mixed build still failing) is
                                  # split again once (or merged with a neighbour), then restarted
        "tree_depth": 4,          # facts: deeper directories are counted in their ancestor
        "tree_lines": 1500,       # TREE.md: at most this many directories (fewer levels on a big repo; agents read
                                  # deeper with `tak analyze tree <dir>`)
        "place_batch": 100,       # Maximum file or folder rows assigned to one test-placer agent (tak/source/analyze/owners.py).
    },
    "rules": {                    # language profiles (see tak/phases/analyze/drafts.py)
        "draft": "auto",          # auto: draft the run's source language when the kit has no profile for it;
                                  # force: draft it even then (to measure drafted against hand-written)
        "recipe": "agent",        # agent: a recipe-writer writes each side's commands, checked on a sample program
                                  # (tak/run/recipe.py); profile: no unit, the profile's own commands stand (tests
                                  # of steps that do not need the unit)
    },
    "tests": {                    # tests: of a repo split into modules (tak/boundary/casemap.py), the judge's sample
        "indirect_sample": 50,    # kept-suite cases a module with no own case runs in its mixed build (a fixed
                                  # sample of the whole suite, by a stable hash of the case id)
        "caller_sample": 50,      # own cases of the modules that call it a module with own cases also runs in
                                  # its mixed build (same hash; they check its code through the old callers)
        "regression_per_module": 200,   # at most this many own cases of each done module it calls, run again in a
                                        # module's mixed build (same hash)
        "jobs": 0,                # kept-suite cases run at the same time (0: one per CPU)
        "case_memory": "auto",    # memory one test case's programs may hold (every engine, old and new code): bytes
                                  # or a size ("2G", "512M"); 0: no cap; auto: half the machine's memory split among
                                  # the cases run at once, at least 4 GiB. Over it the case is stopped, a run that did
                                  # not end (mem_cap), never an answer (tak/core/util.py run_case). TAK_CASE_MEMORY
                                  # beats it
        "list_jobs": 0,           # lists of the target's tests run side by side, when the recipe's list command
                                  # says it can (it names $TAK_SLOT, tak/testing/translated/testmap.py); 0: by the CPUs, 1: never
    },
    "std_only": False,            # the target uses its standard library only: no package from a registry, git or
                                  # a copy (deps strategies without packages, no extra_packages, no boundary packages;
                                  # every manifest and lockfile of the target checked: tak/source/deps.py)
    "models": DEFAULT_MODELS,     # model and effort per agent (see tak/run/models.py)
    "public_api": [],             # globs of the source repo's interface files (headers) whose functions users
                                  # outside the repo call: the target exports every one, even those no test calls
                                  # (tak/boundary/publicapi.py). A delivery contract's `keep` counts too; empty and
                                  # no contract: only the callers in the repo decide what the target exports
    "difftest": {                 # the differential-test harness (tak/testing/diff/difftest.py)
        "min_cases": 30,          # hand-written harness cases the brief asks for (fewer: the config says why)
    },
    "measure": {                  # the agent that builds the measure (tak/phases/measure/measure.py, tak/phases/measure/step_measure.py)
        "early": True,            # true: it is sent once the docs are there, beside the phases that plan and write
                                  # the new code, for the half of the measure the old code alone gives. false: the
                                  # agent that writes the code builds all of it (tak/phases/measure/lead.py)
    },
    "testfix": {                  # the test-fix loop (tak/phases/measure/step_testfix.py, tak/phases/common/fixloop.py)
        "on_left": "deliver",     # failures left once the loop stops: deliver (go on, a [warn] and "delivered with
                                  # N known failures") | stop (the run stops before materials, for a human to look)
    },
    "materials": {                # the non-code files (tak/source/materials.py)
        "group_chars": 120_000,   # the size a rewrite group should stay under, a budget the surveyor is told (about
                                  # 30k tokens of source text for one writer); a bigger group is advice only
    },
    "acceptance": {               # end-user use cases (see tak/testing/acceptance/)
        "kind": "auto",           # auto | app | library | both | off (both: a program users run AND a library
                                  # users call, e.g. a C library with its CLI: feature groups + API cases)
        "mining": False,          # library / both: True = also find downstream repos that use the library
                                  # (source.dependents, e.g. GitHub) and turn them into cases. False (default):
                                  # acc.api.* units write API cases from the source repo itself (its headers, docs,
                                  # examples). Off by default: it often gets no repo case, and may clone
                                  # gigabytes for none; what it finds beyond acc.api is not measured
        "api_batch": 4,           # acc.api.* units: API modules one unit writes cases for, at most
        "judge_threshold": 0.7,   # an llm-judged case passes at this score (0..1): not calibrated
        "cases_per_module": 3,    # library: stop mining a module once it has this many cases (a budget, not
                                  # calibrated)
        "max_repos": 20,          # library: downstream repos turned into cases, at most
        "repos_per_round": 4,     # library: repos picked at a time
        "max_candidates": 60,     # library: repos cloned and scanned, at most (a budget, not calibrated)
        "package": "",            # library: name downstream repos import (default: top package in the source docs)
        "max_repo_mb": 0,         # library: skip downstream repos bigger than this on GitHub (0 = no cap; clones
                                  # are sparse, source and small text files only, inside the workspace)
    },
    "prices": {                   # USD per million tokens (in, out, optional cache_read / cache_write): runs that
                                  # ended without a cost total, and models Claude Code has no price for (models.map)
        "opus": {"in": 5, "out": 25},
        "sonnet": {"in": 3, "out": 15},
        "haiku": {"in": 1, "out": 5},
    },
}


# config sections whose keys are free: `models` (checked by models.validate), `prices` (any model name)
OPEN_CONFIG = ("models", "prices")


def _config_keys(d: dict, pre: str = "") -> list[str]:
    out = []
    for k, v in d.items():
        if pre or k not in OPEN_CONFIG:
            out.append(pre + k)
            if isinstance(v, dict):
                out += _config_keys(v, f"{pre}{k}.")
    return out


def config_errors(cfg: dict, base: dict | None = None, pre: str = "") -> list[str]:
    """`--set` keys the kit has no default for: a typo would be a field nobody reads, and the run would keep the
    default without a word. Each comes with the nearest real key."""
    base = DEFAULT_CONFIG if base is None else base
    errs = []
    for k, v in cfg.items():
        key = pre + k
        if not pre and k in OPEN_CONFIG:
            continue
        if key in GONE_CONFIG:
            errs.append(f"config key {key!r} is gone: {GONE_CONFIG[key]}")
        elif k not in base:
            known = _config_keys(DEFAULT_CONFIG)
            near = [x for x in known if x.rpartition(".")[2] == k] or difflib.get_close_matches(key, known, n=3)
            errs.append(f"unknown config key {key!r}" + (f" (did you mean {' or '.join(near)}?)" if near else ""))
        elif isinstance(base[k], dict) and not isinstance(v, dict):
            errs.append(f"config key {key!r} is a section: set one of its fields "
                        f"({', '.join(key + '.' + f for f in base[k])})")
        elif isinstance(v, dict) and not isinstance(base[k], dict):
            errs.append(f"config key {key!r} is a value, not a section")
        elif isinstance(v, dict):
            errs += config_errors(v, base[k], key + ".")
    return errs


CHOICES = (("testfix.on_left", ON_LEFT), ("hints", HINTS), ("swarm", SWARMS), ("guard_after", GUARD_AFTER))


def value_error(cfg: dict) -> str | None:
    """The first `--set` value of `tak init` that is not one the kit takes (a key of CHOICES outside its list,
    `swarm_agents` not a whole number from 1, `leaf_token_budget` neither `auto` nor one), in this order; None when
    there is none. Read after config_errors."""
    for key, opts in CHOICES:
        v = cfg
        for part in key.split("."):
            v = (v or {}).get(part)
        if v is not None and v not in opts:
            return f"{key} must be one of {', '.join(opts)}, not {v!r}"
    if (n := cfg.get("swarm_agents")) is not None and (isinstance(n, bool) or not isinstance(n, int) or n < 1):
        return f"swarm_agents is how many agents work at once, a whole number from 1, not {n!r}"
    if (n := cfg.get("fix_sessions")) is not None and (isinstance(n, bool) or not isinstance(n, int) or n < 1):
        return f"fix_sessions is how many times the agent of a fix loop is sent, a whole number from 1, not {n!r}"
    if (b := cfg.get("leaf_token_budget")) is not None and b != "auto" and (
            isinstance(b, bool) or not isinstance(b, int) or b < 1):
        return f"leaf_token_budget is how many tokens of source one unit may be: auto, or a whole number from 1, not {b!r}"
    if (m := (cfg.get("tests") or {}).get("case_memory")) is not None and m != "auto" and size_bytes(m) is None:
        return f"tests.case_memory is the memory one test case may hold: auto, bytes, or a size like 2G, not {m!r}"
    return None
