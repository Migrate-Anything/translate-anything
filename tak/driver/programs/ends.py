"""How an agent, a driver run or CodeWiki ended on the model's API: the one place that reads the providers' cards.

An error is sorted by its words and its HTTP status (`kind`), whoever printed it. The words are not here: they are the
providers' cards, profiles/providers/<name>/provider.toml (tak/profiles/cards.py provider_rules), and config
`api_errors` adds some for one run. Each provider and gateway defines its own error patterns. The pattern that tells a failed call to the API and its status
is a card's too (`api_error`): Claude Code says "API Error: 530 ...", another harness says it its own way.

"""

from __future__ import annotations

import os
import re
import time

from tak.core.util import one_line
from tak.driver import journal
from tak.driver.programs import claude_code
from tak.profiles.cards import provider_rules, providers_dir
from tak.run.ws import Workspace

# Why a driver run ended that is no fault of the units it cut: a limit that resets, the API down, the API refusing the
# key or the model (the runner stops for the person to fix it), an error of the API no card places. Their cut units
# count no interruption (tak/driver/dispatch.py close). One agent's own error never counts as one of these: an agent
# that did not return is an interruption whatever it said.
OUTSIDE = ("session_limit", "gateway_down", "gateway_config", "api_error")

_RULES: dict[str, dict] = {}


def rules(ws: Workspace | None = None) -> dict[str, list]:
    """The words, codes and patterns of the providers' cards, with the run's config `api_errors` (read once per set);
    `api_error` compiled."""
    extra = (ws.config.get("api_errors") or None) if ws else None
    key = f"{providers_dir()}|{sorted((extra or {}).items())}"
    if key not in _RULES:
        r = provider_rules(extra)
        r["api_error"] = [re.compile(p) for p in r["api_error"]]
        _RULES[key] = r
    return _RULES[key]


def api_status(text: str, ws: Workspace | None = None) -> tuple[bool, int | None]:
    """(is it a failed call to the model's API, its HTTP status if the words give one), by the cards' `api_error`
    patterns (the status is a pattern's first group)."""
    for p in rules(ws)["api_error"]:
        if m := p.search(text or ""):
            st = m.group(1) if m.groups() else None
            return True, int(st) if st and st.isdigit() else None
    return False, None


def _has(low: str, words: list) -> bool:
    return any(w in low for w in words)


def kind(text: str, status: int | None = None, ws: Workspace | None = None, api: bool = False) -> str | None:
    """How an error sorts, by the cards: "own_fault" (the agent's own doing: a reply over the output cap),
    "context_overflow" (the conversation outgrew the model's window), "session_limit" (a 429, or a limit said in
    words: it resets with time), "gateway_down" (a 5xx, no answer at all, or the page of something on the way: a
    firewall's "403 Attention Required! | Cloudflare"), "bad_request" (another 400), "refused" (a refused status, or a
    refusal in words: a wrong key or model), "other" (a failed call no card places: a 418); None when it is no failed call to the API.
    `status`: the HTTP status given apart (a stream-json result's api_error_status, CodeWiki's "Error code: NNN");
    `api`: the caller knows it is a failed call."""
    low, r = (text or "").lower(), rules(ws)
    if _has(low, r["own_fault"]):
        return "own_fault"
    is_api, st = api_status(text, ws)
    status = status or st
    api = api or is_api or bool(status)
    if api and _has(low, r["context"]):
        return "context_overflow"
    # a refusal said in words alone, with no status: Codex names a model the account lacks so
    if _has(low, r["refused"]):
        return "refused"
    # before 400: a gateway answers a spent quota with one ("400 ... usage quota")
    if status == 429 or _has(low, r["limit"]):
        return "session_limit"
    if not api:
        return None
    # Treat transient proxy or firewall pages as retryable regardless of their HTTP status.
    if status is None or status >= 500 or _has(low, r["down"]):
        return "gateway_down"
    if status == 400:
        return "bad_request"
    return "refused" if status in r["refused_status"] else "other"


# The reader of a DRIVER: how a driver run and the agents of its workflow ended (`run_end`, `agents`, `live_agents`),
# what its log and transcripts tell the run log (`driver_run`, `session`), what its program reads from the
# environment (`next_warning`, `doctor_hints`). A driver is a session of Claude Code whatever program the run's own
# agents are (only its Workflow tool starts agents from a script), so this is not picked by the run's config
# `harness`; it is the reader of the card tak/driver/programs/harness.py `DRIVER` names, and the one place of the kit that
# names the module. An agent started as a process of its own is read by the reader its card names
# (tak/driver/programs/harness.py `reader`: `agent_end`, `answered`).
def runtime():
    return claude_code


# What the runner says when a driver run's end was the API, but nothing waits or stops on it: the next driver run
# starts a new session, and if two make no progress the runner stops with this
_NOTES = {
    "context_overflow": "the last one ended on the model's API: the conversation outgrew the model's context window "
                        "({detail}); {context_note}",
    "bad_request": "the last one ended on the model's API turning the request down, HTTP 400 ({detail}): check the "
                   "gateway and model settings",
    "api_error": "the last one ended on an error from the model's API that no provider card places ({detail}): add "
                 "its words to profiles/providers/<name>/provider.toml",
}
# how a sorted error of a driver run's end names the run's end (`why`); the others are no end of the API's
_WHY = {"session_limit": "session_limit", "gateway_down": "gateway_down", "refused": "gateway_config",
        "context_overflow": "context_overflow", "bad_request": "bad_request", "other": "api_error"}


def end_name(kind: str) -> str:
    """How a sorted error (`kind`) names the end of what it cut, a driver run or the agents of a job: one name on
    both routes ("refused" is "gateway_config": a setting to fix)."""
    return _WHY.get(kind, kind)


def run_end(ws: Workspace | None, log, rc: int = 0, watched: str = "exited") -> dict:
    """How a driver run ended, read once from its log: {why, status, detail, reset_at, wait, stop, note, said}.
    `why`: stuck (the watchdog killed it: `watched`), else the API's end (session_limit, gateway_down, gateway_config,
    context_overflow, bad_request, api_error), else bg_ceiling, crash (exit `rc` not 0) or exited. `wait`: what the
    runner waits for ("session_limit", until `reset_at` when known; "gateway_down"), a limit even when the run was
    stuck. `stop`: why the runner stops now (the API refuses the key or the model). `note`: what to say if the runner
    stops later for no progress."""
    f = runtime().run_end(log)
    k, detail, status = None, (f["error"] or "")[:300], f["status"]
    if f["error"]:
        k = kind(f["error"], status, ws, api=f["retrying"])
        if f["retrying"] and k not in ("session_limit", "gateway_down"):
            k = None                       # asked again on a status that is no outage: the run was cut, no more
    why = _WHY.get(k)
    if watched == "stuck":
        why = "stuck"
    elif not why:
        why = "bg_ceiling" if f["bg_ceiling"] else "crash" if rc else "exited"
    wait = "session_limit" if k == "session_limit" else "gateway_down" if why == "gateway_down" else None
    out = {"why": why, "status": status, "detail": detail, "reset_at": f["reset_at"] if wait == "session_limit" else 0,
           "wait": wait, "said": f["said"]}
    if why == "gateway_config":
        out["stop"] = (f"the model's API refuses the requests ({detail}): a wrong key, model or gateway setting; fix "
                       "it, then run this again")
    if why in _NOTES:
        out["note"] = _NOTES[why].format(detail=detail, context_note=runtime().CONTEXT_NOTE)
    return out


def env_int(name: str, default: int) -> int:
    """The waits' settings (GATEWAY_STEP, GATEWAY_STEP_MAX, GATEWAY_WAIT_MAX: seconds), from the environment."""
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _hm(s: float) -> str:
    s = int(s)
    return f"{s // 3600} h {s % 3600 // 60} min"


def wait_out(ws: Workspace, incident: dict | None, again, *, label: str, say, sleep=None, clock=None) -> dict:
    """Wait for a recoverable model API outage, shared by the runner and CodeWiki.
    `incident` holds why, detail, reset_at, and retry_after; None triggers `again` immediately.
    `again` returns None when service resumes. `say` and the run log receive wait updates.
    Wait until two minutes after a known reset, subject to GATEWAY_WAIT_MAX (default 6 hours).
    For unknown reset times, double GATEWAY_STEP up to GATEWAY_STEP_MAX within that limit.
    Return {ok, waited_s}, plus a textual `stop` reason when the wait is abandoned."""
    sleep, clock = sleep or time.sleep, clock or time.time
    step, waited = env_int("GATEWAY_STEP", 120), 0
    cap, step_max = env_int("GATEWAY_WAIT_MAX", 21600), env_int("GATEWAY_STEP_MAX", 1800)
    if incident is None and (incident := again()) is None:
        return {"ok": True, "waited_s": 0}
    while True:
        why, detail = incident.get("why") or "gateway_down", one_line(str(incident.get("detail") or ""), 200)
        later = (incident["reset_at"] + 120 - clock()) if incident.get("reset_at") else incident.get("retry_after")
        if later is not None and later > 0 and waited + later > cap:
            stop = (f"the model's API answers again in {_hm(later)}, past the wait limit (GATEWAY_WAIT_MAX "
                    f"{cap // 3600} h)")
            say(f"stopped on the model's API ({why}: {detail}); {stop}")
            return {"ok": False, "waited_s": waited, "stop": stop}
        if later is None or later <= 0:
            if waited >= cap:
                stop = f"the model's API has not answered for {_hm(waited)} (GATEWAY_WAIT_MAX {cap // 3600} h)"
                say(f"stopped on the model's API ({why}: {detail}); {stop}")
                return {"ok": False, "waited_s": waited, "stop": stop}
            s, step = step, min(step * 2, step_max)
        else:
            s = int(later)
        say(f"stopped on the model's API ({why}: {detail}); it passes with time: again in {_hm(s)}")
        journal.log_wait(ws, s, f"{label}: {why}" if label else why)
        sleep(s)
        waited += s
        if (incident := again()) is None:
            say(f"waited {_hm(waited)} for the model's API; going on")
            return {"ok": True, "waited_s": waited}
