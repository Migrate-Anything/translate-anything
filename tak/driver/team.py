"""The team of a lead: agents that one agent of a dispatch, the lead, has tak start and wait for.

A lead (a unit sent with `team`: the agent that owns the writing of the code, tak/phases/measure/lead.py) splits its work and
hands pieces to other agents. An agent program may have a tool for that, but tak then sees none of those agents: no
log, no cost, no stop when one hangs, no wait on a usage limit, and a program without the tool has no team at all. So
the lead asks tak:
- `tak team give <name>`: a piece of work in the lead's own words;
- `tak team list`: who does what;
- `tak team wait`: until an agent it was not told of yet has ended (a stretch at a time: WAIT);
- `tak team stop <name>`.

The command only writes a request (`.tak/work/team/<label>/<n>.json`). The job that started the lead (tak/driver/swarm.py)
reads the requests and starts the agents as units of the same dispatch, so what it does for every agent it does for
these: the log, the tokens, the cap of agents at once, a stop when one stands still, the wait on the API, the sweep of
what one leaves running. A name used again, once its agent has ended, goes on in that agent's session.

The unit of a member is `team.<name>`, then `team.<name>.2`, `.3`: one a piece of work, with its own log and words.

While a whole measure runs no member is started, and none is measured while a member works (`busy`): the measure puts
back every file of the target that changes under it, so what a member wrote meanwhile would be lost.

Not covered: two members that write the same file (the lead splits the work; the last write stands); a member that
gives work itself (refused: one lead).
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from tak.core import proc
from tak.core.util import TakError, epoch, now, read_json, slug, write_json
from tak.driver import dispatch
from tak.driver.programs import harness
from tak.run import dispatched, models
from tak.run.ws import Workspace
from tak.units import workmap

PREFIX = "team."
ROLE = "implementer"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,60}")
# Seconds one `tak team wait` waits: under the shortest limit an agent program sets on one shell command, so a wait
# ends by itself; the lead asks again.
WAIT = 90
LAST_WORDS = 1500       # characters shown of what a member that handed in no result wrote last
MEASURE_STARTS = 30     # seconds a measure just started has to write its pid


def folder(w: Workspace, label: str | None = None) -> Path:
    d = w.tak / "work" / "team"
    return d / slug(label) if label else d


def is_member(uid: str) -> bool:
    return uid.startswith(PREFIX)


def name_of(uid: str) -> str:
    return uid.removeprefix(PREFIX).partition(".")[0]


def member() -> str | None:
    """The unit of the member whose shell runs this command (its mark, tak/driver/procs.py), or None."""
    unit = Path(os.environ.get("TAK_AGENT_LOG") or "").name.removesuffix(".jsonl")
    return unit if is_member(unit) else None


def _book(w: Workspace, label: str) -> dict:
    return (read_json(w.tak / "logs" / "agents" / slug(label) / "swarm.json", default={}) or {}).get("units") or {}


def lead_dispatch(ws: Workspace) -> tuple[Workspace, dict] | None:
    """The open dispatch that has a lead (its record says so: `lead`), and its workspace."""
    return next(((w, r) for w in ws.both() for r in dispatched.open_dispatches(w) if r.get("lead")), None)


def _open(ws: Workspace) -> tuple[Workspace, dict]:
    if got := lead_dispatch(ws):
        return got
    raise TakError("no agent that leads a team is at work in this workspace")


def requests(w: Workspace, label: str) -> list[dict]:
    """The pieces of work given in one dispatch, in order."""
    d = folder(w, label)
    ps = sorted((p for p in d.glob("*.json") if p.stem.isdigit()), key=lambda p: int(p.stem)) if d.is_dir() else []
    return [r for p in ps if isinstance(r := read_json(p, default=None), dict)]


def request_of(w: Workspace, uid: str) -> dict | None:
    """The piece of work of the member `uid`, of any dispatch."""
    d = folder(w)
    for sub in sorted(d.iterdir(), reverse=True) if d.is_dir() else []:
        for p in sub.glob("*.json"):
            if p.stem.isdigit() and (r := read_json(p, default={}) or {}).get("id") == uid:
                return r
    return None


def _all(w: Workspace) -> list[dict]:
    d = folder(w)
    return [{**r, "label": r["label"]} for sub in (sorted(d.iterdir()) if d.is_dir() else []) for r in requests(w, sub.name)]


def state(w: Workspace, r: dict) -> str:
    """waiting | at work | cut (the API stopped it: it starts again by itself) | ended."""
    rec = _book(w, r["label"]).get(r["id"]) or {}
    try:
        is_open = dispatch.load(w, r["label"])["status"] == "running"
    except TakError:
        is_open = False
    if rec.get("end") and not (rec.get("outside") and is_open):
        return "ended"
    if not is_open:
        return "ended"
    return "cut" if rec.get("outside") else "at work" if rec.get("started") else "waiting"


def unfinished(ws: Workspace) -> list[str]:
    """The names of the members that have not ended, of the dispatch at work."""
    got = lead_dispatch(ws)
    return [name_of(r["id"]) for r in requests(got[0], got[1]["label"]) if state(got[0], r) != "ended"] if got else []


def measuring(w: Workspace) -> bool:
    """A whole measure an agent started is running (its record: tak/cli/measurewait.py): its process is alive, or it
    was started a moment ago and has not said its pid."""
    d = w.tak / "measure"
    for p in d.glob("*_*.json") if d.is_dir() else []:
        r = read_json(p, default={}) or {}
        if not isinstance(r, dict) or not r.get("started") or r.get("ended") or "round" not in r:
            continue
        if r.get("pid"):
            if proc.alive(r["pid"]):
                return True
        elif time.time() - epoch(r["started"]) < MEASURE_STARTS:
            return True
    return False


def busy(ws: Workspace) -> str | None:
    """Why a whole measure cannot start now, or None."""
    if uid := member():
        return (f"`{uid}` is an agent of a team: the agent that leads it measures the whole. Build, and run the tests "
                "your piece of work needs")
    if names := unfinished(ws):
        return (f"{len(names)} agents of the team have not ended ({', '.join(names[:8])}): the measure puts back every "
                "file that changes while it runs, so their work would be lost. Wait for them (`tak team wait`), or stop "
                "them (`tak team stop <name>`), then measure")
    return None


# ---------------------------------------------------------------- the lead's commands
def give(ws: Workspace, name: str, text: str, parts: list[str] = (), after: list[str] = ()) -> dict:
    """`tak team give <name>`: a piece of work for an agent of its own."""
    if member():
        raise TakError("an agent of a team gives no work: say in your result what is left, the agent that leads the "
                       "team reads it")
    if not NAME.fullmatch(name):
        raise TakError(f"`{name}` is no name: letters, digits, `-` and `_`, 61 at most")
    if not text.strip():
        raise TakError("say the work on stdin: tak team give <name> <<'EOF' ... EOF")
    w, rec = _open(ws)
    label = rec["label"]
    with w.lock("team"):
        mine = [r for r in _all(w) if name_of(r["id"]) == name]
        if mine and state(w, mine[-1]) != "ended":
            raise TakError(f"`{name}` has not ended (it is {state(w, mine[-1])}): wait for it, stop it, or give the "
                           "work another name")
        known = {name_of(r["id"]): r["id"] for r in requests(w, label)}
        if miss := [a for a in after if a not in known]:
            raise TakError(f"--after names no agent of this session: {', '.join(miss)} (there are: "
                           f"{', '.join(sorted(known)) or 'none'})")
        if parts:
            workmap.taken_by(w, list(parts), name)
        uid = PREFIX + name + (f".{len(mine) + 1}" if mine else "")
        unit = {"id": uid, "kind": "member", "agent": ROLE, "deps": [known[a] for a in after],
                "agent_type": models.agent_type(ROLE), "go_on": True,
                **models.for_unit(w, rec["phase"], uid, ROLE, card=harness.of(w))}
        if mine and (log := (_book(w, mine[-1]["label"]).get(mine[-1]["id"]) or {}).get("log")):
            unit |= {"resume": log, "compact": False}
        n = 1 + max((int(p.stem) for p in folder(w, label).glob("*.json") if p.stem.isdigit()), default=0)
        write_json(folder(w, label) / f"{n}.json", {"id": uid, "label": label, "at": now(), "text": text,
                                                    "parts": list(parts), "unit": unit})
    return {"ok": True, "name": name, "unit": uid, **({"goes_on": mine[-1]["id"]} if "resume" in unit else {}),
            "then": f"tak starts it. `tak team wait --ws {ws.root}` waits until an agent of the team ends"}


def _row(w: Workspace, r: dict) -> dict:
    uid, b = r["id"], _book(w, r["label"]).get(r["id"]) or {}
    st = state(w, r)
    out = {"name": name_of(uid), "unit": uid, "state": st, **({"parts": r["parts"]} if r.get("parts") else {})}
    if b.get("started"):
        end = (b.get("end") or {}).get("lastProgressAt")
        out["minutes"] = round(max(0.0, (end / 1000 if end else time.time()) - b["started"]) / 60, 1)
    if st != "ended":
        return out
    said = dispatch.said(w, _phase(w, r), uid) or {}
    if said:
        out |= {k: said[k] for k in ("summary", "blockers") if said.get(k)}
    else:
        out["said"] = ("nothing: you stopped it; its files are as it left them" if r.get("stopped") else _unsaid(w, b))
    return out


def _unsaid(w: Workspace, b: dict) -> str:
    """What the lead reads of a member that handed in no result. One that stopped by itself is not one that was cut:
    its last words often say what it left, and a lead that takes it for cut gives the same work again."""
    if not b.get("started"):
        return "nothing: it was never started"
    if (b.get("end") or {}).get("end") != "success":
        return "nothing: its session was cut; its files are as it left them"
    last = harness.last_text(harness.of(w), Path(b["log"])) if b.get("log") else ""
    return ("it stopped by itself and handed in no result; its files are as it left them"
            + (f". Its last words: {last[:LAST_WORDS]}" if last else ""))


def _phase(w: Workspace, r: dict) -> str:
    return dispatch.load(w, r["label"])["phase"]


def show(ws: Workspace) -> dict:
    """`tak team list`: every piece of work given in this run, in order, and how it stands."""
    return {"team": [_row(w, r) for w in ws.both() for r in _all(w)]}


def wait(ws: Workspace, secs: float | None = None) -> dict:
    """`tak team wait`: until a member the lead was not told of has ended, `secs` at most."""
    w, rec = _open(ws)
    told_at, t0 = folder(w, rec["label"]) / "told.json", time.monotonic()
    secs = WAIT if secs is None else secs
    while True:
        rs = requests(w, rec["label"])
        told = set(read_json(told_at, default=[]) or [])
        ended = [r for r in rs if state(w, r) == "ended"]
        left = [name_of(r["id"]) for r in rs if r not in ended]
        if new := [r for r in ended if r["id"] not in told]:
            write_json(told_at, sorted(told | {r["id"] for r in new}))
            return {"ended": [_row(w, r) for r in new], "not_ended": left}
        if not left:
            return {"ended": [], "not_ended": [], "note": "every agent of the team has ended and you were told of each "
                                                          "(`tak team list` prints them again)"}
        if time.monotonic() - t0 >= secs:
            return {"ended": [], "not_ended": left, "running": True,
                    "then": "none ended yet: run the same command again to wait on, or do work of your own meanwhile"}
        time.sleep(0.5)


def stop(ws: Workspace, name: str) -> dict:
    """`tak team stop <name>`: the member is stopped (or not started); its files stay as they are."""
    w, rec = _open(ws)
    if member():
        raise TakError("only the agent that leads the team stops an agent of it")
    rs = [r for r in requests(w, rec["label"]) if name_of(r["id"]) == name and state(w, r) != "ended"]
    if not rs:
        raise TakError(f"no agent `{name}` of the team is waiting or at work")
    p = folder(w, rec["label"]) / "stop"
    p.mkdir(parents=True, exist_ok=True)
    for f in folder(w, rec["label"]).glob("*.json"):       # said again when it has ended: it was not cut by itself
        if f.stem.isdigit() and (r := read_json(f, default={}) or {}).get("id") == rs[-1]["id"]:
            write_json(f, {**r, "stopped": now()})
    (p / slug(rs[-1]["id"])).write_text(rs[-1]["id"])
    return {"ok": True, "stopping": rs[-1]["id"]}


def to_stop(w: Workspace, label: str) -> list[str]:
    """The units the lead asked to stop, taken once (the job's)."""
    d = folder(w, label) / "stop"
    out = []
    for p in sorted(d.iterdir()) if d.is_dir() else []:
        out.append(p.read_text().strip())
        p.unlink(missing_ok=True)
    return [u for u in out if u]
