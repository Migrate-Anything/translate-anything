"""`tak verify env <group>.<id>`: an env-installer's answer is checked by running the tools it installed
(the book and the units: tak/run/env.py).

- `env.shape` (protocol): the answer reads, and every tool of the unit has an entry.
- `env.no_sudo` (protocol): no command used `sudo` (a yolo run installs in the user's own folders only).
- `env.paths` (protocol): every folder put on PATH is under `env.prefix` or `env.work_dir`.
- `env.tool_runs` (outcome): with the book and this answer applied to a copy of the environment, the agent's check
  command exits 0; with no check of its own, the tool is on PATH and `<tool> --version` exits 0. The check is the
  measure: what an agent asks for may be no command (a library, an npm or Python package), and no name of it is on
  PATH.
Passed: the answer goes into the book (env.add), env.sh is written again, and this process sees the tools.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from tak.core import checks, logs
from tak.core.util import read_json, run_proc
from tak.run import env
from tak.run.ws import Workspace

TIMEOUT = 300
SUDO = re.compile(r"(^|[\s;&|(`$])sudo(\s|$)")


def read(ws: Workspace, uid: str) -> list[dict]:
    """The answer's tools (raises when it cannot be read)."""
    p = env.answer_path(ws, uid)
    d = read_json(p, default={})
    if not isinstance(d, dict) or not isinstance(d.get("tools"), list):
        raise ValueError(f"{p}: no answer, or not {{\"tools\": [...]}}")  # noqa: TRY004 - what settle catches
    out = []
    for i, t in enumerate(d["tools"]):
        if not isinstance(t, dict) or not isinstance(t.get("tool"), str) or not t["tool"].strip():
            raise ValueError(f"{p}: tools[{i}] has no `tool` name")
        for k, typ in (("commands", list), ("path", list), ("vars", dict)):
            if k in t and not isinstance(t[k], typ):
                raise ValueError(f"{p}: tools[{i}].{k} is not a {typ.__name__}")
        if any(not isinstance(c, str) for c in t.get("commands") or []) or \
                any(not isinstance(c, str) for c in t.get("path") or []):
            raise ValueError(f"{p}: tools[{i}]: commands and path are lists of strings")
        out.append(t)
    return out


def _under(p: str, roots: list[Path]) -> bool:
    try:
        q = Path(p).resolve()
    except (OSError, RuntimeError):
        return False
    return Path(p).is_absolute() and any(q == r or r in q.parents for r in roots)


def _run(cmd: str, envd: dict) -> dict:
    try:
        r = run_proc(cmd, shell=True, env=envd, timeout=TIMEOUT, reap=True, cwd="/")
        return {"exit": r.returncode, "stdout": r.stdout, "stderr": r.stderr}
    except subprocess.TimeoutExpired:
        return {"exit": "timeout", "stdout": "", "stderr": f"timed out after {TIMEOUT}s"}
    except (subprocess.SubprocessError, OSError) as e:
        return {"exit": "error", "stdout": "", "stderr": str(e)}


def verify(ws: Workspace, uid: str) -> dict:
    probs: list = []
    want = [t["tool"] for t in env.unit(ws, uid).get("tools") or []]
    if not want:
        checks.add(probs, ws, "env.shape", uid, f"no install unit {uid} (.tak/env/units/{uid}.json)")
        return ws.write_receipt(env.PHASE, uid, False, {"errors": probs})
    try:
        tools = read(ws, uid)
    except Exception as e:  # noqa: BLE001
        checks.add(probs, ws, "env.shape", uid, str(e))
        return ws.write_receipt(env.PHASE, uid, False, {"errors": probs})
    by = {t["tool"]: t for t in tools}
    if gone := [w for w in want if w not in by]:
        checks.add(probs, ws, "env.shape", uid, f"no entry for {gone} in {env.answer_path(ws, uid)}: each tool of the unit "
                                           "has one (what was run, or why it cannot be installed)")
    for t in tools:
        for c in [*(t.get("commands") or []), str(t.get("check") or "")]:
            if SUDO.search(c):
                checks.add(probs, ws, "env.no_sudo", uid, f"`{c[:200]}` ({t['tool']}) uses sudo: install into "
                                                     f"{env.prefix(ws)} as this user, with no system rights")
    roots = [env.prefix(ws).resolve(), env.work_dir(ws).resolve()]
    for t in tools:
        if bad := [p for p in t.get("path") or [] if not _under(p, roots)]:
            checks.add(probs, ws, "env.paths", uid, f"{t['tool']}: PATH folders {bad} are not under env.prefix "
                                               f"({roots[0]}) or env.work_dir ({roots[1]})")
    # the book with this answer on it, in a copy of the environment
    b = env.book(ws)
    for t in tools:
        b["path"] += [p for p in t.get("path") or [] if p not in b["path"]]
        b["vars"].update({str(k): str(v) for k, v in (t.get("vars") or {}).items()})
    envd = env.environ(b)
    ran = {}
    for name in want:
        t = by.get(name) or {}
        own = str(t.get("check") or "").strip()
        if not own and not env.found(name, envd):
            checks.add(probs, ws, "env.tool_runs", uid, f"`{name}` is not on PATH with the book and this answer applied "
                                                   f"(PATH starts {envd['PATH'][:300]}); a tool that is no command "
                                                   "of its own (a library, a package) needs a `check` that uses it")
            continue
        cmd = own or f"{name} --version"
        r = _run(cmd, envd)
        ran[name] = {"check": cmd, "exit": r["exit"]}
        if r["exit"] != 0:
            rec = logs.save(ws, env.PHASE, f"env:{uid}:{name}", cmd=cmd, exit=r["exit"], stdout=r["stdout"],
                            stderr=r["stderr"], unit=uid)
            checks.add(probs, ws, "env.tool_runs", uid, f"`{cmd}` exited {r['exit']}: "
                  + logs.excerpt(r["stderr"] + r["stdout"], 800, rec, ws))
        elif not t.get("version"):
            first = (r["stdout"] or r["stderr"]).strip().splitlines()
            t["version"] = first[0][:120] if first else ""
    ok = not probs
    if ok and not getattr(ws, "dry", False):          # `tak lint` writes nothing
        env.add(ws, uid, [by[w] for w in want if w in by])
    return ws.write_receipt(env.PHASE, uid, ok, {"errors": probs, "ran": ran})
