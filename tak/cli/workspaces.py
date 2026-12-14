"""A run's workspace is made, opened again, or copied: `tak init` and `tak clone`.

The workspace itself (its layout, state and receipts) is tak/run/ws.py. Making one needs more than that file
knows: the run's copy of the profiles (tak/run/runcopy.py), the delivery contract
(tak/run/delivercontract.py), the run log's line of the kit's version (tak/driver/journal.py), and for a copy the
job and the dispatches the original left running (tak/driver/job.py, dispatch.py).
"""
from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

from tak.core.util import TakError, merge, now, read_json, stamp_at, write_json
from tak.driver import dispatch, job
from tak.driver.journal import log_kit
from tak.driver.watch import last_trace
from tak.profiles import pairs
from tak.run import runcopy
from tak.run.delivercontract import copy_contract, load_contract
from tak.run.registry import register
from tak.run.ws import Workspace

CLONE_SKIP = ("locks", "job.lock")
CLONE_LEAN_SKIP = ("acceptance/mined",)   # downstream repos cloned for acceptance mining: big, only read while mining
TEXT_EXTS = {".json", ".js", ".md", ".env", ".toml", ".txt", ".sh", ".yaml", ".yml"}


def clone_workspace(ws: Workspace, out: Path, phase: str | None = None, lean: bool = True) -> Workspace:
    """A copy of `ws` at `out` that runs on its own: the same source, its own state, target and records.
    For checks on a run that is done (or for a second try from one of its phases) without touching it.
    `lean` leaves out what is only read while it is made (the repos acceptance mining cloned)."""
    out = out.resolve()
    if out.exists() and any(out.iterdir()):
        raise TakError(f"{out} exists and is not empty")
    if out == ws.root or ws.root in out.parents:
        raise TakError("the clone must not be inside the workspace it copies")
    skip = {ws.tak / s for s in CLONE_SKIP + (CLONE_LEAN_SKIP if lean else ())} | {ws.root / ".scratch" / "tmp"}

    def ignore(d, names):
        return [n for n in names if Path(d) / n in skip]
    shutil.copytree(ws.root, out, symlinks=True, ignore=ignore, dirs_exist_ok=True)
    old, new = str(ws.root), str(out)
    for f in (out / ".tak").rglob("*"):
        if f.suffix not in TEXT_EXTS or f.is_symlink() or not f.is_file() or f.stat().st_size > 20_000_000:
            continue
        try:
            text = f.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        if old in text:
            mode = f.stat().st_mode
            f.chmod(mode | stat.S_IWUSR)       # copies of the locked source are read-only
            f.write_text(text.replace(old, new))
            f.chmod(mode)
    c = Workspace(out)
    rec = job.load(c)
    if rec.get("status") == "running":         # the original's runner, not ours
        rec.update(status="interrupted", ended=now())
        job.save(c, rec)
    dispatch.interrupt(c, "cloned")
    c.state.setdefault("notes", []).append({"at": now(), "level": "info", "msg": f"cloned from {ws.root}"})
    c.state["cloned"] = {"from": str(ws.root), "at": now()}     # its cost and time count from here (runlog)
    c.save()
    if phase:
        c.set_phase(phase)
    register(c)
    return c


def _copy_in(ws: Workspace, spec: Path | None, deliver: Path | None) -> None:
    """The run's spec and its delivery contract are copied in, so the run does not depend on a file outside the
    workspace."""
    if spec is not None:
        ws.spec_path.parent.mkdir(parents=True, exist_ok=True)
        ws.spec_path.write_text(spec.read_text())
    if deliver is not None:
        copy_contract(ws, deliver)


def init_workspace(source: Path, source_lang: str, target_lang: str, out: Path, config: dict | None = None,
                   spec: Path | None = None, deliver: Path | None = None) -> Workspace:
    source = source.resolve()
    if not source.is_dir():
        raise TakError(f"source repo not found: {source}")
    if spec is not None and not spec.is_file():
        raise TakError(f"spec file not found: {spec}")
    if deliver is not None:
        load_contract(deliver, source)          # a bad contract stops here, not at the end of the run
    prof = pairs.load_profile(source_lang, target_lang) if pairs.has_profile(source_lang) \
        else pairs.pending_profile(source_lang, target_lang, out / ".tak" / "rules")   # drafted in the run
    ws = Workspace(out)
    if ws.state_path.exists():
        idle_from = None
        if not os.environ.get("TAK_DRIVER_RUN"):        # a runner or a session starts again: since when was it still
            try:
                t = last_trace(ws)
                idle_from = stamp_at(t) if t else None
            except Exception:  # noqa: BLE001  (a half-made workspace: no stop time, the run goes on)
                idle_from = None
        st = read_json(ws.state_path)
        have = ws.langs
        if Path(st["source"]) != source or have != (source_lang, target_lang):
            raise TakError(f"{out} already holds a migration of {st['source']} ({st['pair']})")
        if "hints" in (config or {}) and config["hints"] != (st.get("config") or {}).get("hints", "on"):
            raise TakError("hints is fixed when a run starts (its copy of the profiles is made then): "
                           "start a new workspace to change it")
        if config:      # deep: a run resumed with fewer --set keeps the nested keys set before
            st["config"] = merge(st.get("config", {}), config)
            write_json(ws.state_path, st)
        _copy_in(ws, spec, deliver)
        register(ws)
        log_kit(ws, "resume", idle_from)
        return ws
    if ws.root == source or source in ws.root.parents:
        raise TakError("output directory must not be inside the source repo")
    ws.tak.mkdir(parents=True, exist_ok=True)
    ws.target.mkdir(parents=True, exist_ok=True)
    runcopy.make(ws, strip=(config or {}).get("hints") == "off")   # the run reads its own copy of the kit's profiles
    state = {
        "version": 1,
        "source": str(source),
        "pair": prof.name,
        "source_lang": source_lang,
        "target_lang": target_lang,
        "phase": "analyze",
        "created": now(),
        "config": config or {},
        "testfix": {"round": 0, "history": []},
        "deps": {},
        "history": [{"phase": "analyze", "at": now()}],
    }
    write_json(ws.state_path, state)
    _copy_in(ws, spec, deliver)
    (ws.root / ".gitignore").write_text(".tak/locks/\n.tak/wf/\n.tak/secrets.env\n.scratch/\n")
    register(ws)
    log_kit(ws, "start")
    return ws
