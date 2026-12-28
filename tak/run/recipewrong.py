"""`tak recipe wrong`: a unit says a command of the frozen target recipe is wrong or missing for its work, and the
recipe-writer opens the recipe again.

A unit reports missing or incorrect commands in the frozen recipe with evidence: the log of a run of the recipe's command (`cmd:<log id>`, a log tak
saved: a spike's fetch and build, a test round), or a command it ran itself (`--run`: tak runs it in the target
repo and keeps its log). tak checks the protocol only (a key of the recipe's shape, a reason, evidence that is
there); what is right is for the recipe-writer to say, and the sample check to measure.

.tak/recipes/wrong.json    {"batches": n, "reports": [{"id", "side", "key", "why", "evidence", "unit", "at",
                            "batch", "status": open | fixed | kept (the writer found the recipe right) |
                            unanswered (out of tries)}]}
.tak/recipes/history.json  {"changes": [{"at", "side", "batch", "reports", "keys": {key: [old, new]}}]}

A report is taken when it cites a key or a piece of evidence no report cited before: the same report again is
refused (the recipe-writer answered it, or is at work on it). Each batch of open reports is one recipe-writer unit,
`recipe.<side>.<n>`, with tries of its own (max_attempts): each report taken opens at most one batch. The writer
starts from the frozen recipe; `tak verify recipe` runs the whole sample check again (a new `fetch` must not break
`build`), and a pass freezes it over the old one, with a line of history. Out of tries the old recipe stands, a
line of the warnings book says so, and the units that reported go on without it. A unit that reported is waiting
on another agent: its return is not a try (dispatch.waiting).

The agent that owns the writing of the code (tak/phases/measure/lead.py) reports nothing: it changes the recipe itself,
through the same check, and its team tells it (tak/phases/measure/brief_lead.py). History keeps its changes with no batch.

Not covered: the source side (the answers recorded from the old code were run with its commands: changing them
needs those answers recorded again first); a change that passes the sample but hides a fault on the whole repo
(REPORT lists every change and its reason); the units that passed before a change are not measured again (the
later checks run the new commands, and the final test round of the delivered build is the judge).
"""
from __future__ import annotations

import json
import subprocess

from tak.core import evidence as ev
from tak.core import logs, util
from tak.core.util import TakError, now, read_json, write_atomic, write_json
from tak.run import dispatched, recipe

SIDES = ("target",)        # the source side is not opened again (see above)
MIN_WHY = 20


def wrong_path(ws):
    return recipe.recipes_dir(ws) / "wrong.json"


def history_path(ws):
    return recipe.recipes_dir(ws) / "history.json"


def _load(ws) -> dict:
    d = read_json(wrong_path(ws), default={}) or {}
    return {"batches": int(d.get("batches") or 0), "reports": list(d.get("reports") or [])}


def keys(side: str) -> list[str]:
    """The keys a report may name: each command or fact of the recipe's shape, and every key above it
    (`fetch`, `fetch.cmd`), and `tools`."""
    fields = recipe.TARGET_FIELDS if side == "target" else recipe.SOURCE_FIELDS
    paths = [*fields, *recipe.PLACES[side], ("exts",), ("tools",)]
    out = set()
    for p in paths:
        p = tuple(k for k in p if k != "*")
        out |= {".".join(p[:i]) for i in range(1, len(p) + 1)}
    return sorted(out)


def _known_unit(ws, unit: str) -> bool:
    """A unit tak sent out in this run (any phase, the top workspace or a module's)."""
    for w in ws.both():
        if any(unit in (r.get("units") or []) for r in dispatched.all_dispatches(w)):
            return True
    return False


def _run_evidence(ws, unit: str, cmd: str) -> str:
    """`--run`: tak runs the unit's command in the target repo (the recipe's env) and keeps its log; the log's id is
    the evidence (an agent's own shell leaves none tak can trust)."""

    try:
        r = util.run(cmd, cwd=ws.target, shell=True, timeout=1800, env=ws.profile.target.run_env or None)
        out, err, code = r.stdout, r.stderr, r.returncode
    except (subprocess.SubprocessError, OSError) as e:
        out, err, code = "", str(e), "error"
    rec = logs.save(ws, "recipe", f"recipe:wrong:{unit}", cmd=cmd, exit=code, stdout=out, stderr=err, unit=unit)
    if not rec.get("id"):
        raise TakError(f"the log of `{cmd[:200]}` could not be kept ({rec.get('skipped')}): cite a log tak saved")
    return f"cmd:{rec['id']}"


def report(ws, side: str, key: str, why: str, evidence: list[str], unit: str, run_cmd: str = "") -> dict:
    """`tak recipe wrong`: checked (the protocol only), then kept for the recipe-writer of that side."""
    if side not in SIDES:
        raise TakError(f"only the {' and '.join(SIDES)} recipe is opened again (the source's: the answers recorded "
                       "from the old code were run with its commands); say the fault in your result")
    if not recipe.by_agent(ws):
        raise TakError("this run has no recipe-writer (rules.recipe=profile): its commands are the profile's; say "
                       "the fault in your result")
    if recipe.load(ws, side) is None:
        raise TakError(f"the {side} recipe is not frozen yet: its recipe-writer is still at work")
    if key not in keys(side):
        raise TakError(f"--key `{key}` is no key of the {side} recipe: one of {', '.join(keys(side))}")
    if not isinstance(why, str) or len(why.strip()) < MIN_WHY:
        raise TakError("--why: say what the command does wrong or lacks for your work, and what it should do (a "
                       "sentence or more)")
    if not unit or not _known_unit(ws, unit):
        raise TakError(f"--unit `{unit}`: give your own unit, as your brief names it")
    evidence = list(evidence or [])
    if run_cmd.strip():
        evidence.append(_run_evidence(ws, unit, run_cmd.strip()))
    bad = [p for r in evidence if (p := ev.problem(ws, r, ("cmd",)))]
    if not evidence or bad:
        raise TakError("--evidence: cmd:<log id>[:<first>-<last>] of a log tak saved of the recipe's command (a "
                       "failed spike's fetch or build names its log), or --run \"<the command you ran>\""
                       + (f": {'; '.join(bad)}" if bad else ""))
    with ws.top.lock("recipe-wrong"):
        data = _load(ws.top)
        seen_keys = {r["key"] for r in data["reports"] if r["side"] == side}
        seen_ev = {e for r in data["reports"] if r["side"] == side for e in r.get("evidence") or []}
        if key in seen_keys and set(evidence) <= seen_ev:
            old = [r for r in data["reports"] if r["side"] == side and r["key"] == key]
            raise TakError(f"`{key}` was reported already with this evidence (report {old[-1]['id']}, "
                           f"{old[-1]['status']}): a new report cites a new key or a new log; else go on without it "
                           "and say so in your result")
        rec = {"id": len(data["reports"]) + 1, "side": side, "key": key, "why": why.strip()[:2000],
               "evidence": evidence, "unit": unit, "at": now(), "batch": None, "status": "open"}
        data["reports"].append(rec)
        write_json(wrong_path(ws.top), data)
    return {"ok": True, "reported": rec,
            "next": f"end your turn now, saying so: tak sends the {side} recipe-writer, then your unit again (this "
                    "return is not counted as a try)"}


# ---------------------------------------------------------------- the batches
def open_reports(ws, side: str = "target") -> list[dict]:
    return [r for r in _load(ws.top)["reports"] if r["side"] == side and r["status"] == "open"]


def batch_uid(side: str, n: int) -> str:
    return f"recipe.{side}.{n}"


def current_batch(ws, side: str = "target") -> int | None:
    """The batch the open reports are in (one at a time), None when they wait for one, or none is open."""
    return next((r["batch"] for r in open_reports(ws, side) if r["batch"]), None)


def start_batch(ws, side: str = "target") -> str:
    """The batch of the open reports: the one already open (a report taken while it is out waits for the next), else
    a new one of every open report, whose writer starts from the frozen recipe. Returns the batch's unit."""
    with ws.top.lock("recipe-wrong"):
        data = _load(ws.top)
        n = next((r["batch"] for r in data["reports"] if r["side"] == side and r["status"] == "open" and r["batch"]),
                 None)
        if n is not None:
            return batch_uid(side, n)
        data["batches"] += 1
        n = data["batches"]
        for r in data["reports"]:
            if r["side"] == side and r["status"] == "open":
                r["batch"] = n
        frozen = recipe.load(ws, side)
        write_atomic(recipe.draft_path(ws, side), json.dumps(frozen, indent=1, ensure_ascii=False) + "\n")
        write_json(wrong_path(ws.top), data)
    return batch_uid(side, n)


def batch_reports(ws, side: str, n: int) -> list[dict]:
    return [r for r in _load(ws.top)["reports"] if r["side"] == side and r["batch"] == n]


def close_batch(ws, side: str, n: int, status: str) -> list[dict]:
    """The batch's reports are answered (`fixed`: the recipe passed again) or not (`unanswered`)."""
    with ws.top.lock("recipe-wrong"):
        data = _load(ws.top)
        done = []
        for r in data["reports"]:
            if r["side"] == side and r["batch"] == n and r["status"] == "open":
                r["status"] = status
                done.append(r)
        write_json(wrong_path(ws.top), data)
    return done


def waits(ws, uid: str) -> bool:
    """The unit reported the recipe and the report is open: its return waits on the recipe-writer (not a try)."""
    try:
        return any(r["unit"] == uid for r in open_reports(ws))
    except Exception:  # noqa: BLE001 - no recipes folder (a unit test's workspace)
        return False


def note_change(ws, side: str, old: dict | None, new: dict, batch: int | None) -> None:
    """A frozen recipe written over another: which keys changed, for which reports (REPORT prints it)."""
    def flat(d, pre=()):
        out = {}
        for k, v in (d or {}).items():
            if k == "sample":
                continue
            if isinstance(v, dict) and v:
                out |= flat(v, (*pre, k))
            else:
                out[".".join((*pre, k))] = v
        return out
    a, b = flat(old), flat(new)
    changed = {k: [a.get(k), b.get(k)] for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)}
    reps = [r["id"] for r in _load(ws.top)["reports"] if batch and r["side"] == side and r["batch"] == batch]
    with ws.top.lock("recipe-wrong"):
        h = read_json(history_path(ws.top), default={}) or {}
        h.setdefault("changes", []).append({"at": now(), "side": side, "batch": batch, "reports": reps,
                                            "keys": changed})
        write_json(history_path(ws.top), h)


def changed(ws, side: str, n: int) -> bool:
    """The batch's pass changed a key of the recipe (else the writer kept it as it was)."""
    h = (read_json(history_path(ws.top), default={}) or {}).get("changes") or []
    return any(c["side"] == side and c["batch"] == n and c["keys"] for c in h)


def section(ws) -> list[str]:
    """REPORT.md: every change of a frozen recipe, and why (the reports it answered); the reports left unanswered."""
    h = (read_json(history_path(ws.top), default={}) or {}).get("changes") or []
    data = _load(ws.top)
    by = {r["id"]: r for r in data["reports"]}
    left = [r for r in data["reports"] if r["status"] in ("unanswered", "kept")]
    h = [c for c in h if c["keys"]]
    if not h and not left:
        return []
    out = ["", "### Changes to a frozen recipe", "",
           ("A unit reported a command of the recipe wrong or missing (`tak recipe wrong`); the recipe-writer changed "
            "it, or the agent that writes the code did, and the sample check passed again. The units that passed before "
            "a change were not measured again."),
           ""]
    for c in h:
        why = "; ".join(f"{by[i]['unit']} on `{by[i]['key']}`: {by[i]['why'][:200]}" for i in c["reports"] if i in by)
        who = f"batch {c['batch']}" if c["batch"] else "the agent that writes the code"
        out.append(f"- {c['side']} ({who}, {c['at']}): " + ", ".join(f"`{k}`" for k in c["keys"])
                   + (f". Reported: {why}" if why else ""))
    for r in left:
        how = ("the recipe-writer kept the recipe as it was" if r["status"] == "kept" else
               "not answered after every try: the old recipe stood")
        out.append(f"- {how}: {r['unit']} on `{r['key']}`: {r['why'][:200]}")
    return [*out, ""]
