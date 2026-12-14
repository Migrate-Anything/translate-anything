"""Acceptance basics: the case schema's paths and config, whether the repo is an app or a library (kind),
features.json, where the cases are and how they load, the programs the cases run and their builds; the small path
readers every other part uses."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from tak.boundary import design, linkage
from tak.core import logs
from tak.core.util import json_sha, now, read_json, slug, write_json
from tak.profiles import cards
from tak.run import modulesjson, sandbox
from tak.run.ws import Workspace
from tak.source import moduletree
from tak.source.analyze import keptbook
from tak.source.deps import FACADE_ROOT
from tak.source.tree import ROOT
from tak.testing import mixedbook
from tak.testing.diff import difftest
from tak.units.plan import build_units, load_sidecar, unplanned_nodes

FIELDS = ("stdout", "stderr", "exit_code", "files")
MAX_OUT = 20000


def acc_dir(ws: Workspace) -> Path:
    return ws.tak / "acceptance"


def results_path(ws: Workspace, n: int) -> Path:
    return acc_dir(ws) / f"results_{n}.json"


def cfg(ws: Workspace) -> dict:
    return ws.config["acceptance"]


def st(ws: Workspace) -> dict:
    return ws.state.setdefault("acceptance", {})


def module_names(ws: Workspace, tree=None) -> set[str]:
    """The names `covers.modules` may use: the tree's nodes, or a split repo's module ids."""
    if modulesjson.split_top(ws):
        return {m["id"] for m in modulesjson.modules(ws).get("modules", [])}
    return set((tree or moduletree.tree(ws)).nodes)


def _subtree(ws: Workspace, m: str, tree=None) -> list[str]:
    return [m] if modulesjson.split_top(ws) else (tree or moduletree.tree(ws)).subtree(m)


KINDS = ("app", "library", "both")


def detect_kind(ws: Workspace) -> str:
    """app | library | both | off | ask. The config wins; then the verified answer of the `acc.features` agent. Otherwise
    `ask`: the agent judges whether users run the program or call the library (an entry point may be only a test
    program, an example or a fuzzer; a source with none may still be a framework users run)."""
    k = cfg(ws).get("kind", "auto")
    if k != "auto":
        return k
    if ws.is_done("tests", FEATURES):
        return features(ws).get("kind", "app")
    return "ask"


def has_app(kind: str) -> bool:
    """The kind has a program users run: feature groups (acc.<group> units)."""
    return kind in ("app", "both")


def has_api(kind: str) -> bool:
    """The kind has a library users call from their own code: API modules (features.json `modules`)."""
    return kind in ("library", "both")


def mining_on(ws: Workspace) -> bool:
    """Downstream repos are searched for library cases (the profile's source.dependents): only with
    acceptance.mining=true."""
    return bool(cfg(ws).get("mining", False))


def active(ws: Workspace) -> bool:
    """Acceptance cases exist and take part in test rounds."""
    return cfg(ws).get("kind") != "off" and bool(load_cases(ws))


# ---------------------------------------------------------------- features / modules
def features_path(ws: Workspace) -> Path:
    return acc_dir(ws) / "features.json"


def features(ws: Workspace) -> dict:
    """The features agent's answer; {} when there is none, or the file holds no object (its check says the shape)."""
    d = read_json(features_path(ws), default={})
    return d if isinstance(d, dict) else {}


def groups(ws: Workspace) -> dict[str, list[dict]]:
    """The app's feature groups (one acc.<group> unit each); an API feature is an acc.api unit's (api_features)."""
    out: dict[str, list[dict]] = {}
    for f in features(ws).get("features", []):
        if not is_api_feature(f):
            out.setdefault(f.get("group") or f["id"], []).append(f)
    return out


def is_api_feature(f) -> bool:
    return isinstance(f, dict) and f.get("surface") == "api"


def api_features(ws: Workspace) -> list[dict]:
    """Return documented library behaviors from features.json (`surface: api`), each associated with its API module."""
    return [f for f in features(ws).get("features") or [] if is_api_feature(f) and f.get("id")]


def feature_unit(ws: Workspace, f: dict, units: dict[str, list[str]] | None = None) -> str | None:
    """The acc.api unit that writes the cases of an API feature: the one whose modules hold its module (or a module
    below it); None when no acc.api unit runs (the cases come from downstream repos) or none holds it."""
    units = api_units(ws) if units is None else units
    m = str(f.get("module") or "")
    below = set(_subtree(ws, m)) if m in module_names(ws) else {m}
    return next((u for u, aim in units.items() if m in aim or below & set(aim)), None)


def group_uid(group: str) -> str:
    return f"{PREFIX}{slug(group)}"


def modules(ws: Workspace) -> list[str]:
    """The draft of the source modules a library's cases aim at: the modules the plan's units translate (the node of
    each implementation unit with code: a parent that took its children's files is one module, a leaf no unit plans
    is none), else the tree's leaves (no plan yet); without the dependency facades and the
    vendored code the plan skips. The acc.features agent may name any module of the tree (module_names)."""
    if modulesjson.split_top(ws):
        return sorted(module_names(ws))
    tree = moduletree.tree(ws)
    gone = unplanned_nodes(ws, tree)
    try:
        planned = {u.node for u in build_units(ws, tree) if u.kind == "impl" and (u.sources is None or u.sources)}
    except Exception:  # noqa: BLE001 - no plan to read yet: the tree's leaves
        planned = set()
    names = planned or {n.name for n in tree.leaves()}
    return sorted(n for n in names if not n.startswith(FACADE_ROOT + ".") and n != FACADE_ROOT and n not in gone)


PREFIX = "acc."                 # every acceptance unit is `acc.<...>`
FEATURES = "acc.features"       # the agent that lists the features, and says whether users run it or call it
COVERAGE = "acc.coverage"       # the agent that fills the gaps of the coverage table
NEEDS = "acc.needs"             # the agent that says how a person meets each need this machine lacks
API = "acc.api."
REPO = "acc.repo."              # + a downstream repo: the cases mined from it (tak/testing/acceptance/mining.py)
REVIEW = "acc.review."          # + a reviewed unit: the cases of its findings that name an input (tak/testing/target/review.py)


def api_units_path(ws: Workspace) -> Path:
    return acc_dir(ws) / "api_units.json"


def api_units(ws: Workspace) -> dict[str, list[str]]:
    """acc.api.<n> -> the API modules it writes cases for, from the source repo itself (no downstream repo): the
    modules of features.json, siblings of the tree together, at most `api_batch` a unit (a split repo: in id order).
    Kept in api_units.json once made, so a unit's id and aim stay the same while it runs."""
    mods = [str(m) for m in features(ws).get("modules") or modules(ws)]
    have = read_json(api_units_path(ws), default={})
    if have and isinstance(have, dict) and {m for ms in have.values() for m in ms} == set(mods):
        return have
    if (gs := api_groups(features(ws), mods)) is not None:     # the acc.features agent's own batches
        out = {}
        for chunk in gs:
            uid = f"{API}{slug(chunk[0])}"
            while uid in out:
                uid += "_"
            out[uid] = chunk
        write_json(api_units_path(ws), out)
        return out
    n = max(1, int(cfg(ws).get("api_batch", 4)))
    by_parent: dict[str, list[str]] = {}
    if modulesjson.split_top(ws):
        by_parent[""] = sorted(mods)
    else:
        tree = moduletree.tree(ws)
        for m in mods:
            node = tree.nodes.get(m)
            by_parent.setdefault(getattr(node, "parent", None) or "", []).append(m)
    out: dict[str, list[str]] = {}
    for _, ms in sorted(by_parent.items()):
        for i in range(0, len(ms), n):
            chunk = ms[i:i + n]
            uid = f"{API}{slug(chunk[0])}"
            while uid in out:
                uid += "_"
            out[uid] = chunk
    write_json(api_units_path(ws), out)
    return out


def api_groups(data: dict, mods: list[str]) -> list[list[str]] | None:
    """features.json `api_groups` (the acc.features agent: which API modules one unit writes cases for together)
    when it reads: every module once; else None (the draft: siblings of the tree, `api_batch` at most)."""
    gs = data.get("api_groups")
    if not isinstance(gs, list) or not gs or not all(isinstance(g, list) and g for g in gs):
        return None
    flat = [str(m) for g in gs for m in g]
    if sorted(flat) != sorted(set(mods)) or len(flat) != len(set(flat)):
        return None
    return [[str(m) for m in g] for g in gs]


def api_notes_path(ws: Workspace, uid: str) -> Path:
    """An acc.api unit's reasons for modules it wrote no case for: {"<module>": "<why>"}."""
    return acc_dir(ws) / "notes" / f"{slug(uid)}.json"


def api_boundary(ws: Workspace):
    """The boundary whose export layer a snippet in the source language links against unchanged (c-abi: the very
    C program that ran on the old library, built on the target's static library), or None (the snippet's target
    side is written in the target language). Only a repo of one module with an export layer: ROOT's `exports`, or
    the layer files the boundary-designer named (exports is advice: a plan without it still has the layer). A split
    repo's target API is written module by module, the final wire writes its snippets."""
    if modulesjson.split_top(ws) or ws.module:
        return None
    try:
        exports = (load_sidecar(ws, ROOT) or {}).get("exports")
    except Exception:                         # no plan yet  # noqa: BLE001
        return None
    if not exports and not design.layer_files(ws):
        return None
    lang = ws.profile.source.lang
    b = next((b for b in linkage.boundaries() if b.snippet_build and b.snippet_run and lang in b.caller_langs), None)
    return design.card(ws, b.kind) if b and cards.serves(b, ws.langs[1]) else None   # its build words: the answer's first


def backends(ws: Workspace) -> list[dict]:
    bs = features(ws).get("backends")
    return [b for b in bs if isinstance(b, dict) and b.get("id")] if isinstance(bs, list) else []


def is_live(c: dict) -> bool:
    """The case talks to a real outside service: it needs a key or a login, or names a service."""
    n = c.get("needs") or {}
    return bool(n.get("env") or n.get("checks") or c.get("services"))


def backends_without_live_case(ws: Workspace, cs: list[dict] | None = None) -> list[str]:
    cs = load_cases(ws) if cs is None else cs
    live = {b for c in cs if is_live(c) for b in (c.get("covers") or {}).get("backends", [])}
    return [b["id"] for b in backends(ws) if b["id"] not in live]


# ---------------------------------------------------------------- cases
def cases_dir(ws: Workspace) -> Path:
    return acc_dir(ws) / "cases"


def load_cases(ws: Workspace) -> list[dict]:
    d = cases_dir(ws)
    out = []
    for p in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            c = json.loads(p.read_text())
        except ValueError:
            c = {"id": p.stem, "_bad_json": True}
        if isinstance(c, dict):
            c.setdefault("id", p.stem)
            c["_file"] = p.stem
            out.append(c)
    return out


ANSWER_KEYS = ("expect_error", "cannot_run")    # the unit's answers on its recorded runs: no new record


def case_hash(ws: Workspace, c: dict) -> str:
    """What the case asks (its definition and files). Its answers on how it ran on the source (ANSWER_KEYS:
    tak/testing/acceptance/run.py) are left out: an answer is checked against the runs it answers, not run again."""
    h = hashlib.sha256(json.dumps({k: v for k, v in c.items() if not k.startswith("_") and k not in ANSWER_KEYS},
                                  sort_keys=True).encode())
    for rel in [c.get("fixture"), c.get("source_snippet")]:
        if isinstance(rel, str) and (p := acc_dir(ws) / rel).exists():
            for f in sorted([p] if p.is_file() else p.rglob("*")):
                if f.is_file():
                    h.update(str(f.relative_to(acc_dir(ws))).encode() + f.read_bytes())
    return h.hexdigest()[:16]


def programs_path(ws: Workspace) -> Path:
    return acc_dir(ws) / "programs.json"


def read_programs(ws: Workspace) -> dict:
    if modulesjson.split_top(ws):
        return read_json(programs_path(ws), default={})
    return difftest.programs(difftest.config_or_empty(ws))


def built_program(ws: Workspace, prog: dict) -> Path:
    """A split repo's program on the source: in its kept suite's build, or in the acceptance build."""
    if not prog.get("suite"):
        return build_dir(ws) / str(prog.get("path"))
    return keptbook.kdir(ws) / str(prog.get("suite")) / "source" / str(prog.get("path"))


def build_path(ws: Workspace) -> Path:
    return acc_dir(ws) / "build.json"


def build_dir(ws: Workspace) -> Path:
    return acc_dir(ws) / "source"


def own_build(ws: Workspace) -> dict:
    """The acceptance build of a split repo with no kept suite to take the programs from ({} when none)."""
    return read_json(build_path(ws), default={}) if modulesjson.split_top(ws) else {}


def build_source(ws: Workspace) -> str:
    """Build the programs on the source once (again when build.json changed): '' or the error."""
    b = own_build(ws)
    if not b.get("source_build"):
        return ""
    stamp = acc_dir(ws) / "source.built.json"
    key = json_sha(b, 16)
    if read_json(stamp, default={}).get("key") == key and build_dir(ws).exists():
        return ""
    copy = sandbox.copy(ws, build_dir(ws))
    r = sandbox.sh(b["source_build"], copy, sandbox.env(ws, "source"))
    if r["exit_code"] != 0:
        stamp.unlink(missing_ok=True)
        rec = logs.save(ws, "acceptance", "acc:source_build", cmd=b["source_build"], exit=r["exit_code"],
                        stdout=r["stdout"], stderr=r["stderr"])
        return (f"source_build of {build_path(ws)} failed (exit {r['exit_code']}): "
                f"{logs.excerpt(r['stderr'] + r['stdout'], 1500, rec, ws)}")
    write_json(stamp, {"key": key, "at": now()})
    return ""


def source_copy(ws: Workspace) -> Path | None:
    """A split repo's built copy of the source a snippet's flags name as {src}: the acceptance build, else the
    first kept suite's."""
    if own_build(ws):
        return build_dir(ws)
    ss = keptbook.baselined(ws)
    return keptbook.suite_dir(ws, ss[0]) / "source" if ss else None


def programs_problems(ws: Workspace) -> list[str]:
    """A split repo: each program names a kept suite with a baseline and a built file of it."""
    if not modulesjson.split_top(ws):
        return []
    progs, sids = read_programs(ws), [keptbook.sid(s) for s in keptbook.baselined(ws)]
    if not isinstance(progs, dict):
        return [f"{programs_path(ws)} must map a program's name to {{\"suite\", \"path\"}}"]
    probs = []
    if any(isinstance(pr, dict) and not pr.get("suite") for pr in progs.values()):
        if not own_build(ws).get("source_build"):
            probs.append(f"a program with no \"suite\" is built by {build_path(ws)}: write "
                         '{"source_build": "<how the programs build in a fresh copy of the source>"}')
        elif err := build_source(ws):
            probs.append(err)
    for name, pr in progs.items():
        if not isinstance(pr, dict) or not pr.get("path") or (pr.get("suite") and pr["suite"] not in sids):
            probs.append(f"programs.json: `{name}` needs \"path\" (the program's file in the build) and, to take it "
                         f"from a kept suite's build, \"suite\" (one of {sids})")
        elif not probs and not os.access(built_program(ws, pr), os.X_OK):
            probs.append(f"programs.json: `{name}`: {built_program(ws, pr)} is not a program the build made")
    return probs


def _exe(ws: Workspace, prog: dict, side: str, where: Path | None) -> Path:
    """The program a `cli` case runs on one side. A split repo's: the kept suite's build on the source, a mixed
    build's copy (`where`), or the final wire's copy of the suite on the target."""
    if modulesjson.split_top(ws):
        if side == "source":
            return built_program(ws, prog)
        if where is not None:
            return where / prog["path"]
        return (mixedbook.wdir(ws) / "kept" / prog["suite"] if prog.get("suite") else mixedbook.wdir(ws) / "acceptance") \
            / "target" / prog["path"]
    return (difftest.source_copy(ws) / prog["source"]) if side == "source" else ws.target / prog["target"]


def target_snippets_path(ws: Workspace) -> Path:
    return acc_dir(ws) / "target_snippets.json"


def target_snippets(ws: Workspace) -> dict:
    return read_json(target_snippets_path(ws), default={})


def target_snippet(ws: Workspace, c: dict) -> str | None:
    """A snippet case's target side, relative to target/: in the case, or (split repo) in target_snippets.json."""
    return c.get("target_snippet") or target_snippets(ws).get(c["id"])


def expected_path(ws: Workspace, cid: str) -> Path:
    return acc_dir(ws) / "expected" / f"{slug(cid)}.json"


# ---------------------------------------------------------------- library: mining downstream repos
def mined_dir(ws: Workspace) -> Path:
    return acc_dir(ws) / "mined"
