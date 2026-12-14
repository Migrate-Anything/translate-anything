"""The numbers `tak status` gives and a module's own count, pinned on every shape of record (written on the
code before it moved, so the move keeps each number, each key and each 0 that is an int)."""

import json
import sys

import pytest

from tak.cli.report.status import status
from tak.core.util import write_json
from tak.driver import journal
from tak.driver.modulenumbers import module_numbers
from tak.run.ws import ModuleWorkspace


def _patch(monkeypatch, runs=(), old=(), cw=None, mine=(), before=()):
    """The run's driver runs (`old`: the original run's, before a clone), CodeWiki's cost and the process route's
    agents, as status() reads them."""
    mod = sys.modules[status.__module__]
    monkeypatch.setattr(journal, "runs", lambda ws, inherited=False: list(old if inherited else runs))
    monkeypatch.setattr(mod, "codewiki_usd", lambda ws: cw)
    monkeypatch.setattr(mod, "process_split", lambda ws, live=True: (
        [(ws, {}, f"u{i}", a) for i, a in enumerate(mine)], [(ws, {}, f"b{i}", a) for i, a in enumerate(before)]))


COST_KEYS = ("cost_usd", "driver_runs", "process_agents", "cost_unpriced", "cost_usd_before_clone")


def _costs(ws) -> str:
    s = status(ws)
    return json.dumps({k: s[k] for k in COST_KEYS if k in s})


@pytest.mark.parametrize(("parts", "want"), [
    ({}, "{}"),                                                         # nothing measured: no cost, not $0
    ({"cw": 0.0}, "{}"),                                                # CodeWiki at $0 and nothing else
    ({"cw": None, "runs": [{"cost_usd": None}]}, '{"cost_usd": 0, "driver_runs": 1}'),     # an int 0
    ({"runs": [{"cost_usd": 1.25}, {"cost_usd": 0.5}], "cw": 0.25},
     '{"cost_usd": 2.0, "driver_runs": 2}'),
    ({"mine": [{"cost_usd": 0.333}, {"not_measured": True}, {"unpriced": True,
                                                             "models": {"m-x": {"unpriced": True}}}]},
     '{"cost_usd": 0.33, "driver_runs": 0, "process_agents": 3, "cost_unpriced": ["m-x"]}'),
    ({"mine": [{"not_measured": True}]}, "{}"),                         # one agent nobody measured: said nowhere
    ({"mine": [{"unpriced": True}]}, '{"process_agents": 1}'),
    ({"mine": [{"tokens": {"in": 0, "out": 0}}]}, '{"cost_usd": 0.0, "driver_runs": 0, "process_agents": 1}'),
    ({"old": [{"cost_usd": None}]}, '{"cost_usd_before_clone": 0}'),      # a clone: an int 0 too
    ({"before": [{"not_measured": True}]}, '{"cost_usd_before_clone": 0}'),
    ({"old": [{"cost_usd": 1.5}], "before": [{"cost_usd": 0.25}, {"unpriced": True}]},
     '{"cost_usd_before_clone": 1.75}'),
])
def test_the_run_cost_status_gives(ws, monkeypatch, parts, want):
    _patch(monkeypatch, **parts)
    assert _costs(ws) == want


def _agents(m, agents: dict, units=("a",), label="plan-1"):
    write_json(m.tak / "dispatch" / "plan" / f"{label}.json", {"label": label, "phase": "plan", "units": list(units),
                                                               "agents": agents})


NUMBER_KEYS = ("agent_cost_usd", "cost_why", "cost_complete", "not_measured", "units", "retries")


@pytest.mark.parametrize(("agents", "want"), [
    ({}, {"agent_cost_usd": 0.0, "cost_complete": True}),
    ({"a": {"cost_usd": 1.234}}, {"agent_cost_usd": 1.23, "cost_complete": True}),
    ({"a": {}}, {"agent_cost_usd": None, "cost_why": "not priced yet", "cost_complete": False}),
    ({"a": {"tokens": {"in": 0, "out": 0}}},
     {"agent_cost_usd": None, "cost_why": "not priced yet", "cost_complete": False}),
    ({"a": {"unpriced": True}}, {"agent_cost_usd": None, "cost_why": "unpriced", "cost_complete": False}),
    ({"a": {"not_measured": True}},
     {"agent_cost_usd": None, "cost_why": "not measured", "cost_complete": True, "not_measured": 1}),
    ({"a": {"not_measured": True, "cost_usd": 0.5}},
     {"agent_cost_usd": 0.5, "cost_complete": True, "not_measured": 1}),
    ({"a": {"not_measured": True, "unpriced": True}},
     {"agent_cost_usd": None, "cost_why": "not measured", "cost_complete": True, "not_measured": 1}),
    ({"a": {"not_measured": True}, "b": {"unpriced": True}, "c": {}},
     {"agent_cost_usd": None, "cost_why": "unpriced", "cost_complete": False, "not_measured": 1}),
    ({"a": {"cost_usd": 0.25}, "b": {"unpriced": True}},
     {"agent_cost_usd": 0.25, "cost_complete": False}),
    ({"a": {"cost_usd": 0.25}, "b": {}, "c": {"not_measured": True}},
     {"agent_cost_usd": 0.25, "cost_complete": False, "not_measured": 1}),
])
def test_a_modules_own_cost_on_every_shape_of_agent(ws, agents, want):
    m = ModuleWorkspace(ws, "m1")
    _agents(m, agents)
    n = module_numbers(ws, "m1")
    assert {k: n[k] for k in NUMBER_KEYS if k in n} == {**want, "units": 1, "retries": 0}


def test_a_modules_units_and_retries(ws):
    """Units count every dispatch's; a try past the first is a retry; an empty count file is no try."""
    m = ModuleWorkspace(ws, "m1")
    _agents(m, {"a": {"cost_usd": 0.1}}, units=("a", "b"))
    _agents(m, {"c": {"cost_usd": 0.2}}, units=("c",), label="plan-2")
    for unit, n in (("a", "3"), ("b", "1"), ("c", "")):
        p = m.tak / "attempts" / "plan" / unit
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(n)
    n = module_numbers(ws, "m1")
    assert (n["units"], n["retries"], n["agent_cost_usd"]) == (3, 2, 0.3)


def test_the_receipts_status_counts_keep_their_order(ws):
    """A phase's receipts by state, in the order the folder lists them (REPORT.md and `tak status` print that
    order), and every phase with receipts."""
    d = ws.tak / "receipts" / "zz"
    d.mkdir(parents=True)
    shapes = [{"ok": True}, {"ok": False}, {"state": "warned", "ok": True}, {"state": "unreadable"}, {"ok": True},
              {"state": "failed", "ok": False}]
    for i, r in enumerate(shapes):
        write_json(d / f"u{i}.json", r)
    want = {}
    for p in d.glob("*.json"):
        r = json.loads(p.read_text())
        k = r.get("state") if r.get("state") in ("warned", "unreadable") else "ok" if r.get("ok") else "failed_verify"
        want[k] = want.get(k, 0) + 1
    got = status(ws)["receipts"]
    assert list(got["zz"].items()) == list(want.items())
    assert list(got) == sorted(p.name for p in (ws.tak / "receipts").iterdir() if p.is_dir())
