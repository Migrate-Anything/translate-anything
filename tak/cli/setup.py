"""Making a run and the run's settings: init, doctor, models, clone, phase, env, rules, hints."""

from __future__ import annotations

import json
from pathlib import Path

from tak.cli import doctor, done, ws_of
from tak.cli.workspaces import clone_workspace, init_workspace
from tak.core import git
from tak.core.util import TakError, emit, merge, read_json
from tak.driver import modeltable
from tak.driver.modeltable import table
from tak.driver.programs import harness
from tak.phases.analyze import drafts, toolneeds
from tak.profiles import pairs
from tak.profiles.pairs import has_profile, parse_pair
from tak.run import delivercontract, env, hints, models, srclock
from tak.run.config import config_errors, value_error
from tak.run.delivercontract import load_contract
from tak.run.ws import PHASES, Workspace
from tak.source.loc import loc
from tak.source.repo import submodules
from tak.testing.target import tfiles


def parse_sets(sets: list[str]) -> dict:
    """`key=json` pairs; a dotted key sets one nested field (`models.agent.planner={"model": "sonnet"}`)."""
    cfg = {}
    for kv in sets:
        k, _, v = kv.partition("=")
        try:
            val = json.loads(v)
        except ValueError:
            val = v
        parts = k.split(".")
        if parts[0] == "prices" and len(parts) > 2:     # a model name may hold dots (prices.gpt-5.2-codex.in=3)
            name, field = (parts[1:-1], parts[-1:]) if parts[-1] in PRICE_FIELDS else (parts[1:], [])
            parts = ["prices", ".".join(name), *field]
        for part in reversed(parts[1:]):
            val = {part: val}
        cfg = merge(cfg, {parts[0]: val})
    return cfg


PRICE_FIELDS = ("in", "out", "cache_read", "cache_write")


def _langs(a, required: bool = True) -> tuple[str, str] | None:
    """--pair c-rust is the shortcut for --source-lang c --target rust."""
    if a.pair:
        if a.source_lang or a.target:
            raise TakError("give --pair, or --source-lang with --target, not both")
        return parse_pair(a.pair)
    if a.source_lang:
        if not a.target:
            raise TakError("which target language? give --target <lang> (a folder of profiles/targets/, or any "
                           "language: one with no profile runs with no hints), or --pair <src>-<target>")
        return a.source_lang, a.target
    if a.target and required:
        raise TakError("which source language? give --source-lang <lang> with --target, or --pair <src>-<target>")
    if required:
        raise TakError("which languages? give --pair <src>-<target> (e.g. c-go) or --source-lang <lang> --target <lang>")
    return None


def cmd_init(a):
    cfg = parse_sets(a.set or [])
    if a.yolo:
        cfg["yolo"] = True
    if errs := config_errors(cfg):
        raise TakError("; ".join(errs))
    if "models" in cfg and (errs := models.validate(merge(models.DEFAULT_MODELS, cfg["models"]))):
        raise TakError("bad models config: " + "; ".join(errs))
    if err := value_error(cfg):
        raise TakError(err)
    if "harness" in cfg:
        cfg["harness"] = harness.norm(cfg["harness"])
    # a card that cannot be used stops here, with all that is wrong, not at the first agent it would start
    harness.load(cfg.get("harness", harness.DEFAULT))
    if errs := env.knob_errors(cfg, Path(a.out)):
        raise TakError("; ".join(errs))
    if cfg.get("stop_after") and cfg["stop_after"].rpartition(":")[2] not in PHASES:
        raise TakError(f"stop_after must be a phase ({', '.join(PHASES)}) or <module>:<phase>, not {cfg['stop_after']!r}")
    src, tgt = _langs(a)
    if a.check:
        return _init_check(a, src, tgt, cfg)
    ws = init_workspace(Path(a.source), src, tgt, Path(a.out), cfg,
                        spec=Path(a.spec).resolve() if a.spec else None,
                        deliver=Path(a.deliver).resolve() if a.deliver else None)
    srclock.ensure(ws)
    if "loc" not in ws.state:
        ws.state["loc"] = {"source": loc(ws, "source")}
        ws.save()
    git.ensure_repo(ws.target)
    gi = ws.target / ".gitignore"
    if not gi.exists() and ws.profile.target.gitignore:     # a start for the agents and for people: a file of the
        gi.write_text("\n".join(ws.profile.target.gitignore) + "\n")     # code from here on; tak reads its own lines
    tfiles.sync(ws)
    out = {"ok": True, "workspace": str(ws.root), "phase": ws.state["phase"]}
    if gone := [s["path"] for s in submodules(ws.source) if not s["checked_out"]]:
        # a warning, never a stop: the run goes on with what is on the disk
        out["warnings"] = [(f"{len(gone)} git submodules of the source are not checked out ({', '.join(gone[:10])}"
                            f"{' ...' if len(gone) > 10 else ''}): their files are not on the disk, so the source may "
                            "not build and the run cannot read what the code uses of them. In the source: "
                            "git submodule update --init --recursive")]
    if line := delivercontract.overridden_line(ws):      # the reading tak took of the contract: said, never a stop
        out.setdefault("warnings", []).append(f"delivery contract: {line}")
    emit(out)


def cmd_doctor(a):
    ws = None
    try:
        ws = ws_of(a)
    except TakError:
        pass
    out = doctor.doctor(ws, parse_sets(a.set or []), None if ws else _langs(a, required=False), a.spec, a.deliver,
                        a.probe)
    return done(out)


def _init_check(a, src: str, tgt: str, cfg: dict) -> None:
    """`tak init --check`: the checks of `tak init`, then the models the run will have (its stored config, if any,
    with these --set on top), as `tak models --text` prints them. Writes nothing: a launcher runs it before it goes
    to the background, so a bad --set stops at once and the models shown are the ones the run uses."""
    if not Path(a.source).is_dir():
        raise TakError(f"source repo not found: {a.source}")
    if has_profile(src):
        pairs.load_profile(src, tgt)
    if a.deliver:
        load_contract(Path(a.deliver), Path(a.source).resolve())
    ws = Workspace(Path(a.out))
    st = read_json(ws.state_path, default={})
    if st and (Path(st["source"]) != Path(a.source).resolve() or (st["source_lang"], st["target_lang"]) != (src, tgt)):
        raise TakError(f"{ws.root} already holds a migration of {st['source']} ({st['pair']})")
    ws._state = {**st, "config": merge(st.get("config", {}), cfg)}      # in memory only
    _models_text(table(ws))


def _models_text(rows: list[dict]) -> None:
    for r in rows:
        if r["agent"] == "codewiki":
            last = f"cluster: {r.get('cluster_model') or '?'}, provider: {r.get('provider') or '?'}" + \
                (f", config: {r['config_file']}" if r.get("config_file") else "")
        else:
            last = r.get("effort", "(driver)")
        m = models.shown(r) + (f" -> {r['runs_on']}" if r.get("runs_on") else "")
        print(f"  {r['phase']:10} {r['agent']:24} {m:20} {last}")


def cmd_models(a, ws):
    if a.action == "env":
        # --driver: the lines of a driver's session, which is always the driver's program; else the run's own
        card = harness.of(ws) if a.driver is None else harness.load(harness.DRIVER)
        print("\n".join(harness.models_env(card, ws) + ([] if a.driver is None else models.driver_env(ws, a.driver))))
        return
    rows = modeltable.table(ws)
    if a.text:
        _models_text(rows)
    else:
        emit(rows)


def cmd_phase(a, ws):
    ws.set_phase(a.phase)
    emit({"ok": True, "phase": a.phase})


def cmd_clone(a, ws):
    c = clone_workspace(ws.top, Path(a.out), phase=a.phase, lean=not a.full)
    emit({"ok": True, "workspace": str(c.root), "phase": c.state["phase"], "source": c.state["source"]})


def cmd_env(a, ws):
    """The run's own tools (tak/run/env.py). `sh`: the path of env.sh (written now from the book), for a shell to
    source; `show`: the two folders, the book, what is still missing."""
    if a.action == "sh":
        print(env.write_sh(ws))
        return 0
    emit({"prefix": str(env.prefix(ws)), "work_dir": str(env.work_dir(ws)), "book": str(env.book_path(ws)),
          "sh": str(env.sh_path(ws)), "installed": env.book(ws)["tools"], "missing": toolneeds.missing_tools(ws)})
    return 0


def cmd_hints(a):
    d = hints.gather(a.runs or [str(ws_of(a).top.root)])
    if a.json:
        emit(d)
    else:
        print(hints.gather_markdown(d), end="")


def cmd_rules(a, ws):
    emit(drafts.promote(ws, force=a.force))
