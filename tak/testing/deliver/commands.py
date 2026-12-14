"""Whose commands build each delivered build, and the deliverer's answer files: build.json and deliver_notes.json."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tak.core.util import (
    read_json,
)
from tak.run import recipe
from tak.run.delivercontract import _commands, contract_path, ddir
from tak.run.ws import Workspace


def _digest(ws: Workspace) -> str:
    """The contract and the recipe's build commands (a baseline made with others is made again)."""
    extra = json.dumps(recipe_commands(ws), sort_keys=True).encode()
    return hashlib.sha256(contract_path(ws).read_bytes() + extra).hexdigest()[:16]


# ---------------------------------------------------------------- whose commands
def build_path(ws: Workspace) -> Path:
    """The deliverer's commands and checks of each build."""
    return ddir(ws) / "build.json"


def recipe_commands(ws: Workspace) -> dict[str, list[str]]:
    """The source recipe's commands of the builds the contract gives none (`deliver` of recipes/source.json)."""
    d = (recipe.resolved(ws.top, "source") or {}).get("deliver")          # {recipe} filled
    return {str(k): [str(x) for x in v] for k, v in d.items() if isinstance(v, list)} if isinstance(d, dict) else {}


def needs_recipe(c: dict) -> list[str]:
    """The builds the source has whose commands the contract does not give: the recipe-writer gives them."""
    return [b["name"] for b in c["build"] if b["source"] and not b["commands"]]


def answer(ws: Workspace) -> dict[str, dict]:
    """The deliverer's build.json, read: build -> {commands, why, checks} (what is not a list of strings is left out:
    build_shape says so)."""
    d = read_json(build_path(ws), default={}) if build_path(ws).is_file() else {}
    bs = d.get("builds") if isinstance(d, dict) else None
    out = {}
    for k, v in (bs.items() if isinstance(bs, dict) else []):
        if isinstance(v, dict):
            out[str(k)] = {x: v[x] for x in ("commands", "checks") if _commands(v.get(x))}
            out[str(k)]["why"] = str(v.get("why") or "").strip()
    return out


def answer_problems(ws: Workspace, c: dict) -> list[str]:
    """What the check cannot read in build.json, and a build with no command from anyone (deliver.build_shape)."""
    p = build_path(ws)
    probs = []
    if p.is_file():
        d = read_json(p, default={})
        bs = d.get("builds") if isinstance(d, dict) else None
        if not isinstance(bs, dict):
            probs.append(f'{p}: {{"builds": {{"<build>": {{"commands"?: [...], "why"?: "...", "checks"?: [...]}}}}}}')
        else:
            names = {b["name"] for b in c["build"]}
            for k, v in bs.items():
                if k not in names:
                    probs.append(f"{p}: {k!r} is no build of the contract ({sorted(names)})")
                elif not isinstance(v, dict) or any(x in v and not _commands(v[x]) for x in ("commands", "checks")):
                    probs.append(f"{p}: {k}: commands and checks are lists of commands")
    for b in c["build"]:
        if not commands_of(ws, b, "delivered")[0]:
            probs.append(f"build `{b['name']}`: no command builds and installs it (the contract gives none"
                         + (", nor the source's recipe" if b["source"] else "") + f"): write them in {p} as "
                         f'{{"builds": {{"{b["name"]}": {{"commands": ["... {{prefix}}"]}}}}}}')
    return probs


def commands_of(ws: Workspace, b: dict, side: str) -> tuple[list[str], str]:
    """The commands of one build on one side, and whose they are: the contract's (the user's word, always), else the
    source's recipe's (the same commands build the delivered repo: it keeps the repo's way to build), else, on the
    delivered side, the deliverer's (which also stand over the recipe's)."""
    if b["commands"]:
        return list(b["commands"]), "contract"
    rc = recipe_commands(ws).get(b["name"]) if b["source"] else None
    if side == "delivered" and (mine := answer(ws).get(b["name"], {}).get("commands")):
        return mine, "deliverer"
    return (list(rc), "recipe") if rc else ([], "")


def notes_path(ws: Workspace) -> Path:
    """The deliverer's reasons, {"<name>": "<why>"}: a name the delivered library takes that the old one does not."""
    return ws.top.tak / "deliver_notes.json"


def reasons(ws: Workspace) -> dict[str, str]:
    d = read_json(notes_path(ws), default={})
    return {str(k): str(v).strip() for k, v in d.items() if str(v or "").strip()} if isinstance(d, dict) else {}
