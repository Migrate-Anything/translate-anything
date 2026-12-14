"""Secrets for live acceptance cases: `.tak/secrets.env` (KEY=VALUE lines, `#` comments).

Filled by a human, never committed, never printed. Agents may not read it (hooks/guard.py).
tak passes a case only the keys it lists in `needs.env` (and the human's value for any setting in the case's
own `env`; a case with `services` gets every setting here); a service whose env var is set here is recorded from that URL instead of the case's `upstream`.
`redact` replaces every secret
value in what tak writes (results, recorded outputs, stubs, judge files, REPORT.md).
"""

from __future__ import annotations

import os

from tak.run.ws import Workspace

MIN_LEN = 4          # shorter values are not redacted (they would mangle normal text)


def path(ws: Workspace):
    return ws.top.tak / "secrets.env"


def load(ws: Workspace) -> dict[str, str]:
    p = path(ws)
    out: dict[str, str] = {}
    if not p.exists():
        return out
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip().removeprefix("export ").strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        out[k] = v
    return out


def lookup(ws: Workspace, name: str) -> str | None:
    """A needed env var: the process environment first, then secrets.env."""
    return os.environ.get(name) or load(ws).get(name) or None


def env_for(ws: Workspace, case: dict) -> dict[str, str]:
    """The keys a case needs, plus the human's own value for any setting the case also sets.
    A case that talks to a live service gets every setting in secrets.env (the human's endpoint, model, ...):
    the machine's settings win over a case's defaults."""
    sec = load(ws)
    keys = set((case.get("needs") or {}).get("env", [])) | set(case.get("env") or {})
    if case.get("services"):
        keys |= set(sec)
    return {k: sec[k] for k in keys if k in sec and not os.environ.get(k)}


def values(ws: Workspace) -> list[str]:
    vals = set(load(ws).values())
    for k in _needed_names(ws):
        if os.environ.get(k):
            vals.add(os.environ[k])
    return sorted((v for v in vals if len(v) >= MIN_LEN), key=len, reverse=True)


def _needed_names(ws: Workspace) -> set[str]:
    # not at the top: tak.testing.acceptance imports tak.testing.acceptance.checks, which imports this file
    from tak.testing import acceptance
    return {k for c in acceptance.base.load_cases(ws) for k in (c.get("needs") or {}).get("env", [])}


def redact(text, vals: list[str]):
    if not isinstance(text, str) or not vals:
        return text
    for v in vals:
        text = text.replace(v, "***")
    return text


def redact_obj(obj, vals: list[str]):
    if isinstance(obj, str):
        return redact(obj, vals)
    if isinstance(obj, list):
        return [redact_obj(x, vals) for x in obj]
    if isinstance(obj, dict):
        return {k: redact_obj(v, vals) for k, v in obj.items()}
    return obj
