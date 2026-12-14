"""Tools the machine lacks (the book and the units: tak/run/env.py). In a yolo run an
`env-installer` agent installs them in env.prefix, one unit per group of tools, and tak checks each tool runs
(tak/phases/analyze/envcheck.py). Without yolo the run stops where it did before, with words that name no machine's way of
installing."""

from __future__ import annotations

from collections import defaultdict

from tak.core.util import write_json
from tak.phases.analyze import kinds as K
from tak.phases.analyze import toolneeds
from tak.phases.common.send import _errors, _out, _settle
from tak.run import env, trust


def yolo(ws) -> bool:
    return bool(ws.top.config.get("yolo"))


def hint(tools: list[str]) -> str:
    return (f"install {', '.join(tools)} on PATH (with your package manager, or a release of the tool), check with "
            "`tak doctor --ws <run>`, then go on; or run with --yolo, and an agent installs them in env.prefix")


def _unit_for(ws, group: str, items: list[dict]) -> str:
    """The unit of these missing tools: one of the group not out of tries that already covers them (it goes out
    again), else a new one (its tools written down: the brief and the check read them)."""
    names = {i["tool"] for i in items}
    for uid, u in env.units(ws):
        if u.get("group") == group and names <= {t["tool"] for t in u.get("tools") or []} \
                and not ws.is_done(env.PHASE, uid):
            return uid
    base = uid = env.uid_of(group, sorted(names))
    n = 0
    while ws.is_done(env.PHASE, uid) or ws.is_failed(env.PHASE, uid):    # those tools again, after a passed unit
        n += 1
        uid = f"{base}-{n}"
    write_json(env.unit_path(ws, uid), {"group": group, "tools": items})
    return uid


def _settle_old(ws) -> dict | None:
    """Units sent out before whose agent ended without its verify step: the job that checks them (each tool is
    run), or None."""
    return _settle(ws, env.PHASE, [uid for uid, _ in env.units(ws)], K.ENV,
                   "run the tools an env-installer installed: it returned without its verify step")


def install(ws, groups=env.GROUPS) -> dict | None:
    """yolo: the action that has the missing tools of `groups` installed, a stop once a unit is out of tries (a
    group of env.NOT_STOPPING, a kept suite's runner or an agent's ask: a line of the warnings book, and the run goes
    on), or None (nothing missing)."""
    if act := _settle_old(ws):
        return act
    missing = toolneeds.missing_tools(ws, groups)
    if not missing:
        return None
    by = defaultdict(list)
    for m in missing:
        by[m["group"]].append({"tool": m["tool"], "why": m["why"]})
    ids = {g: _unit_for(ws, g, items) for g, items in by.items()}
    if act := _out(ws, env.PHASE, list(ids.values()), K.ENV,
                   lambda pending: "install the tools this machine lacks ("
                                   + "; ".join(f"{g}: {', '.join(i['tool'] for i in by[g])}" for g in ids
                                               if ids[g] in pending)
                                   + f") into {env.prefix(ws)}, as the user, no sudo (--yolo)"):
        return act
    stops = []
    for g, uid in ids.items():
        errs = [str(e) for e in _errors(ws, env.PHASE, uid)] or ["the agent never ran its check"]
        names = [i["tool"] for i in by[g]]
        if g in env.NOT_STOPPING:
            trust.record(ws, env.PHASE, uid, [f"not installed after every try: {', '.join(names)}", *errs[:3]],
                         next=env.NOT_STOPPING[g], not_run=True, kind="env.tools_not_installed")
        else:
            stops.append(f"{', '.join(names)} ({env.WHY[g]}): {errs[0][:300]}")
    if stops:
        return {"action": "stop", "why": "tools the run needs are not installed after every try of the env-installer: "
                                         + " | ".join(stops),
                "fix": f"install them by hand into {env.prefix(ws)} (put the folders in its env.json) or on PATH, "
                       f"then go on; `tak env show --ws {ws.root}` lists what is missing"}
    return None


def wanted(ws) -> dict | None:
    """Tools agents of a yolo run asked for (.tak/env/wanted/): installed before any other step."""
    if not yolo(ws) or not env.wanted_dir(ws).is_dir():
        return None
    return install(ws, ("wanted",))
