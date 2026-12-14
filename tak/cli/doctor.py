"""`tak doctor`: the tools, the agent program, the profiles and the files a run needs, checked before (or on) a run.

`checks` and `tools` are what a run cannot go without (`ok` is all of them); `warnings` what it can (said, never a
stop); `hints` say how to mend each. `--set` are read as `tak init` takes them, on top of the run's stored config (in
memory only): the runner asks before the run is made, or on a run made with other --set, whether it needs a driver
(the route).
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from tak.core import syntax
from tak.core.util import TakError, merge
from tak.driver import docs, swarm
from tak.driver.programs import ends, harness
from tak.phases.analyze import toolneeds
from tak.profiles import pairs
from tak.run import delivercontract, env
from tak.run.models import validate
from tak.run.ws import Workspace


def doctor(ws: Workspace | None, sets: dict, langs: tuple[str, str] | None, spec: str | None, contract: str | None,
           probe: bool) -> dict:
    """The doctor's answer for the run `ws` (None: no run yet; then `langs`, if given, names the pair)."""
    checks = {}
    cfg = merge(ws.config if ws else {}, sets)
    hints = []
    checks["python>=3.11"] = sys.version_info >= (3, 11)
    checks["git"] = bool(shutil.which("git"))
    # what a run can go without: said, never a stop (a missing tokei, which only counts lines for
    # the run log, kept a run from starting). The docs step goes on without CodeWiki's docs when CodeWiki fails.
    warnings = {"claude CLI (for caw providers)": bool(shutil.which("claude"))}
    # the config the run's CodeWiki says it reads (a `codewiki_bin` wrapper may read one other than ~/.codewiki).
    # Any provider CodeWiki has: a login (claude-code, codex) or an API (openai-compatible, anthropic, ...);
    # whether it answers shows in the docs step's log (`codewiki config validate` asks it beforehand)
    cw_bin = docs.find_codewiki(cfg)
    if (cw_cfg := docs.codewiki_config(cw_bin) if cw_bin else None) is not None:
        prov = cw_cfg.get("provider") or ""
        warnings[f"codewiki provider set (is '{prov}')"] = bool(prov)
    else:
        warnings["codewiki configured (codewiki config show)"] = False
    warnings["tokei (line counts for the run log)"] = bool(shutil.which("tokei"))
    # the agent program of the run's card (tak/driver/programs/harness.py). A warning on the Workflow route: a session of it
    # starts its agents itself and needs no program on PATH. On the process route tak starts every agent with it: a
    # check (tak/driver/swarm.py)
    way = swarm.route_of(cfg)
    try:
        card = harness.load(harness.norm(sets["harness"])) if "harness" in sets else harness.of(ws)
        prog = {"name": card.name, "card": str(card.path), "program": card.program, "route": way,
                "found": bool(shutil.which(card.program)), "version": harness.version(card),
                "logged_in": harness.logged_in(card), "tested": card.tested, "session": card.session}
        (checks if way == swarm.PROCESS else warnings)[f"harness '{card.name}': program '{card.program}'"] = \
            prog["found"]
        # warnings, never a stop: a program that reaches its model by a key or a gateway may say it is not logged in
        # and run all the same; an older version may have every flag the card gives
        if prog["logged_in"] is not None:
            warnings[f"harness '{card.name}': logged in (`{card.program} {' '.join(card.login)}`)"] = prog["logged_in"]
        if (old := harness.older(card, prog["version"])) is not None:
            warnings[f"harness '{card.name}': version at least {card.tested}, the one its card was tried with"] = \
                not old
        if probe and prog["found"]:
            # one short question to the tier `cheap`: a few cents, so only when asked (a run's first agent shows it
            # too, and the model refusing the account stops the run at once)
            cheap = ((cfg.get("models") or {}).get("tiers") or {}).get("cheap") or harness.model_of(card, "cheap")
            prog["answered"] = harness.probe(card, cheap)
            warnings[f"harness '{card.name}': the model answers a short question"] = prog["answered"]
            if not prog["answered"]:
                hints.append(f"`{card.program}` did not answer a short question: run it by hand to see why (login, "
                             "model name, network)")
    except TakError as e:
        prog = {"name": cfg.get("harness") or harness.DEFAULT, "error": str(e)}
        warnings[f"harness '{prog['name']}': its card"] = False
        hints.append(str(e))
    ts_ok, ts_why = syntax.available()
    warnings["tree-sitter (reads the code's imports, names, tests and items)"] = ts_ok
    if not ts_ok:
        hints.append(ts_why)
    if ws:
        errs = validate(cfg["models"])
        checks["models config valid"] = not errs
        hints += [f"models: {e}" for e in errs]
    if langs and not ws and not pairs.has_profile(langs[0]):
        hints.append(f"no profile for {langs[0]}: the run drafts one (its tools are checked then)")
        langs = None
    # the tools the run needs (tak/run/env.py): a yolo run's agents install the missing ones (env.prefix); without
    # yolo the run stops on them
    tools = {}
    if ws or langs:
        prof = ws.profile if ws else pairs.load_profile(*langs)
        for it in toolneeds.needed(ws if ws else env.Bare(prof)):
            tools[f"{it['group']} tool '{it['tool']}'"] = it["found"]
            if not it["found"]:
                hints.append(f"install '{it['tool']}' ({it['why']}), or run with --yolo: an agent installs it in "
                             "env.prefix")
        if cw_bin and (why := docs.cannot_read(cw_bin, prof.source.exts)):
            hints.append(why + " (the run goes on without CodeWiki's docs: the planner splits the code itself)")
    else:
        tools["codewiki"] = bool(cw_bin)
    if spec:
        checks[f"spec file {spec}"] = Path(spec).is_file()
    if contract:
        try:
            delivercontract.load_contract(Path(contract))
            checks[f"delivery contract {contract}"] = True
        except TakError as e:
            checks[f"delivery contract {contract}"] = False
            hints.append(str(e))
    ok = all(checks.values()) and all(tools.values())
    if not warnings["tokei (line counts for the run log)"]:
        hints.append("install tokei (the run log counts lines of code with it)")
    if not tools.get("codewiki", True) or not tools.get("docs tool 'codewiki'", True):
        hints.append("pip install 'git+https://github.com/FSoft-AI4Code/CodeWiki.git' (or set TAK_CODEWIKI)")
    if not any(k.startswith("codewiki provider set") and v for k, v in warnings.items()):
        hints.append("codewiki config set --provider claude-code (or codex, openai-compatible ...) --main-model <m> "
                     "--cluster-model <m>, then `codewiki config validate`")
    if way != swarm.PROCESS:        # a run of the process route has no driver: nothing of its program to say
        hints += ends.runtime().doctor_hints()      # what the driver's own program reads from this environment
    out = {"ok": ok, "checks": checks, "tools": tools, "warnings": warnings, "hints": hints, "harness": prog}
    if ws:
        out["env"] = {"prefix": str(env.prefix(ws)), "work_dir": str(env.work_dir(ws)), "sh": str(env.sh_path(ws))}
    return out
