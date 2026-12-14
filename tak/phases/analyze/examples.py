"""Runnable examples in a bridge.

A bridge says "to translate X from the source language, write Y in the target". Nothing tested that a rule is true.
A rule may now carry an example: a program in the source language and one in the target, which must print the same
thing. tak runs both (the source with the source profile's `probe_run`, the target with the target profile's
`example_*` fields) and compares stdout and exit code. A rule with no example is "not checked", and is counted so.

Where it lives: `examples.toml` next to the bridge's RULES.md:

    [ex.byte-unsigned]
    section = "numbers"                 # one of the 11 headings' keys (pairs.semantic_keys)
    claim = "a C unsigned char holds 0..255"
    stdin = ""                          # optional
    normalize = [["\\\\d+ms", "Nms"]]      # optional [regex, replacement] applied to both outputs
    source = '''...a program in the source language...'''
    target = '''...a program in the target language...'''

and a rule in RULES.md points at it by ending its bullet with `{ex: byte-unsigned}`.

A side that cannot run here (no `probe_run`, a tool not installed, no `example_run` on the target) makes the example
"skipped" with the reason: it never stops a run. A side that runs and fails (does not build, times out), or two outputs
that differ, is a failed example: the bridge is wrong (or the example is) and goes back to its writer.
"""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from tak.core import checks
from tak.core.util import rmtree, run_proc
from tak.profiles import folder, pairs
from tak.run import env as runenv
from tak.source import deps

FILE = "examples.toml"
MARK = re.compile(r"\{ex:\s*([\w.\-]+)\s*\}")
TIMEOUT = 120
OUT_LIMIT = 4000
KEYS = {"section", "claim", "stdin", "normalize", "source", "target"}
CHECK = "bridge.example"


# ---------------------------------------------------------------- reading
def load(bridge: Path) -> tuple[dict, list[str]]:
    """({id: example}, problems) of a bridge folder. No file: no examples, no problem."""
    f = Path(bridge) / FILE
    if not f.is_file():
        return {}, []
    try:
        raw = folder.read_toml(f)
    except Exception as e:  # noqa: BLE001
        return {}, [f"{FILE}: not valid TOML ({e})"]
    keys = pairs.semantic_keys()
    probs = [f"{FILE}: only [ex.<id>] tables are read (got `{k}`)" for k in raw if k != "ex"]
    exs = raw.get("ex", {})
    if not isinstance(exs, dict):
        return {}, probs + [f"{FILE}: `ex` must hold one [ex.<id>] table for each example"]
    for i, e in exs.items():
        if not isinstance(e, dict):
            probs.append(f"{FILE}: ex.{i} must be a table")
            continue
        probs += [f"{FILE}: ex.{i} has an unknown key `{k}` (one of {', '.join(sorted(KEYS))})" for k in e if k not in KEYS]
        if e.get("section") not in keys:
            probs.append(f"{FILE}: ex.{i}.section must be one of {', '.join(keys)} (the keys of the bridge's headings)")
        for k in ("claim", "source", "target"):
            if not str(e.get(k) or "").strip():
                probs.append(f"{FILE}: ex.{i}.{k} is empty")
        for n in e.get("normalize") or []:
            try:
                re.compile(n[0])
                assert len(n) == 2
            except Exception:  # noqa: BLE001
                probs.append(f"{FILE}: ex.{i}.normalize must be [regex, replacement] pairs, the regex valid ({n!r})")
    return {i: e for i, e in exs.items() if isinstance(e, dict)}, probs


def rules(text: str) -> list[dict]:
    """The rules of a RULES.md: each bullet under a `## ` heading, with the example ids its text points at."""
    out, cur, head = [], None, ""
    for line in text.splitlines():
        if m := re.match(r"##\s+(.+?)\s*$", line):
            head, cur = m.group(1), None
        elif re.match(r"\s{0,3}[-*]\s+\S", line):
            cur = {"heading": head, "text": line.strip(), "ids": []}
            out.append(cur)
        elif cur is not None and line.strip() and line.startswith((" ", "\t")):
            cur["text"] += " " + line.strip()
        else:
            cur = None
        if cur is not None:
            cur["ids"] = MARK.findall(cur["text"])
    return out


def coverage(bridge: Path) -> dict:
    """How many rules of a bridge have an example: {rules, with_example, without_example, examples, problems}.
    `problems`: a bad examples.toml, a rule that points at an example that is not there, an example whose section
    is not the heading of the rule that uses it."""
    bridge = Path(bridge)
    exs, probs = load(bridge)
    rf = bridge / "RULES.md"
    rs = rules(rf.read_text()) if rf.is_file() else []
    heads = dict(zip(pairs.bridge_headings(), pairs.semantic_keys()))
    for r in rs:
        for i in r["ids"]:
            if i not in exs:
                probs.append(f"RULES.md: `{{ex: {i}}}` points at an example that {FILE} does not have")
            elif heads.get(r["heading"]) and exs[i].get("section") != heads[r["heading"]]:
                probs.append(f"RULES.md: `{{ex: {i}}}` is under `## {r['heading']}` but the example's section is "
                             f"`{exs[i].get('section')}`")
    used = {i for r in rs for i in r["ids"]}
    probs += [f"{FILE}: ex.{i} is not used by any rule (end the rule it shows with `{{ex: {i}}}`)"
              for i in exs if i not in used]
    n = sum(1 for r in rs if any(i in exs for i in r["ids"]))
    return {"rules": len(rs), "with_example": n, "without_example": len(rs) - n, "examples": len(exs),
            "problems": probs}


# ---------------------------------------------------------------- running
def _scratch(ws=None) -> Path:
    return Path(tempfile.mkdtemp(prefix="bridge-example-", dir=scratch(ws)))


def _norm(text: str, rules_: list) -> str:
    for rx, to in rules_ or []:
        text = re.sub(rx, to, text)
    return text


def _exec(cmd: str, cwd: Path, stdin: str, env: dict | None = None) -> dict:
    try:
        r = run_proc(cmd, cwd=cwd, shell=True, timeout=TIMEOUT, input=stdin or None,
                     env={**os.environ, **(env or {})})
        return {"stdout": r.stdout, "stderr": r.stderr, "exit": r.returncode}
    except Exception as e:  # noqa: BLE001  (a timeout, tak stopping)
        return {"stdout": "", "stderr": f"{type(e).__name__}: {e}", "exit": "error"}


def source_side(ws, ex: dict, tmp: Path, env: dict | None) -> dict | str:
    """The source program's output, or a string: why it cannot run here."""
    s = ws.profile.source
    if not s.probe_run:
        return f"the source language ({s.lang or 'source'}) has no probe_run"
    if m := runenv.absent(ws, s.tools):
        return f"{', '.join(m)} not on this machine"
    if "{env}" in s.probe_run and not (env and env.get("ok")):
        return "the source env is not ready (tak deps env)"
    d = tmp / "src"
    d.mkdir()
    f = d / ("example" + (s.exts[0] if s.exts else ".txt"))
    f.write_text(ex["source"])
    out = _exec(s.probe_run.format(env=(env or {}).get("env", ""), file=f, tmp=d, flags=""), d, ex.get("stdin", ""),
                s.run_env)
    if s.setup_error and re.search(s.setup_error, out["stdout"] + out["stderr"]):
        return "the source's setup failed before the example's code ran"
    return out


def target_side(ws, ex: dict, tmp: Path) -> dict | str:
    t = ws.profile.target
    if not (t.example_run and t.example_file):
        return f"the target ({t.lang or 'target'}) has no example_run"
    if m := runenv.absent(ws, t.tools):
        return f"{', '.join(m)} not on this machine"
    d = tmp / "dst"
    d.mkdir()
    for rel, text in t.example_files.items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(text)
    f = d / t.example_file
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(ex["target"])
    return _exec(t.example_run.format(dir=d, file=f), d, ex.get("stdin", ""), t.run_env)


def run_example(ws, name: str, ex: dict, env: dict | None) -> dict:
    """One example: {id, status: pass|fail|skipped, why, source, target} (the two outputs when they ran)."""
    tmp = _scratch(ws)
    try:
        res = {"id": name, "claim": ex.get("claim", "")}
        a = source_side(ws, ex, tmp, env)
        b = target_side(ws, ex, tmp)
        if isinstance(a, str) or isinstance(b, str):
            return {**res, "status": "skipped", "why": a if isinstance(a, str) else b}
        res.update(source=a, target=b)
        for side, o in (("source", a), ("target", b)):
            if o["exit"] == "error":
                return {**res, "status": "fail", "why": f"the {side} program did not run: {o['stderr'][-300:]}"}
        n = ex.get("normalize")
        sa, sb = _norm(a["stdout"], n), _norm(b["stdout"], n)
        if sa != sb or a["exit"] != b["exit"]:
            return {**res, "status": "fail", "why": "the two programs do not print the same"
                    + ("" if a["exit"] == b["exit"] else f" (exit {a['exit']} vs {b['exit']})")}
        if a["exit"] != 0 and not sa.strip():
            return {**res, "status": "fail", "why": (f"both programs exit {a['exit']} with no output: neither ran its "
                                                     f"code (source: {a['stderr'][-200:]!r}; target: {b['stderr'][-200:]!r})")}
        return {**res, "status": "pass", "why": ""}
    finally:
        rmtree(tmp, ignore_errors=True)


def _show(o: dict) -> str:
    return f"exit {o['exit']}, stdout {o['stdout'][-OUT_LIMIT:]!r}" + (f", stderr {o['stderr'][-400:]!r}" if o["stderr"].strip() else "")


def run_bridge(ws, bridge: Path, only: list[str] | None = None, env: dict | None = None) -> dict:
    """Every example of a bridge folder: {ok, examples, coverage, errors}. `ok` is false for a failed example or a bad
    examples.toml; a skipped one does not fail it."""
    bridge = Path(bridge)
    exs, _ = load(bridge)
    cov = coverage(bridge)
    if env is None:
        env = deps.ready_env(ws)
    results = [run_example(ws, i, e, env) for i, e in exs.items() if not only or i in only]
    issues = [("examples", p) for p in cov["problems"]]
    for r in results:
        if r["status"] == "fail":
            msg = f"example `{r['id']}` ({r['claim']}): {r['why']}"
            if "source" in r:
                msg += f". {ws.profile.source.lang}: {_show(r['source'])}. {ws.profile.target.lang}: {_show(r['target'])}"
            issues.append((r["id"], msg))
    return {"ok": not issues, "examples": [{k: v for k, v in r.items() if k not in ("source", "target")} for r in results],
            "coverage": {k: v for k, v in cov.items() if k != "problems"}, "errors": [m for _, m in issues],
            "issues": issues}


def problems(ws, bridge: Path) -> list[str]:
    """The errors of `run_bridge`, as named errors of the `bridge.example` check (tak/core/checks.py): what
    `drafts.verify_bridge` adds to its own. A failed example is the writer's to fix: the rule or the example is wrong."""
    r = run_bridge(ws, bridge)
    return [checks.fail(ws, CHECK, case, msg, bridge.name) or msg for case, msg in r["issues"]]


def section(ws) -> list[str]:
    """The REPORT lines: how much of the run's bridge is checked. Nothing when the run has no bridge."""
    b = ws.profile.bridge_dir
    if not (b / "RULES.md").is_file():
        return []
    c = coverage(b)
    if not c["rules"]:
        return []
    return ["## Bridge examples", "",
            f"- {c['with_example']} of {c['rules']} rules have a runnable example; {c['without_example']} are not checked.",
            *(f"- problem: {p}" for p in c["problems"]), ""]


def scratch(ws=None) -> Path:
    """Where a target check's throwaway workspace and a bridge example's files go: TAK_SCRATCH when the user set it, else the
    run's `env.work_dir` (tak/run/env.py), else the temp dir (TMPDIR: the run scripts point it into the workspace)."""
    if d := os.environ.get("TAK_SCRATCH"):
        p = Path(d)
    elif ws is not None:
        p = runenv.work_dir(ws)
    else:
        p = Path(tempfile.gettempdir())
    p.mkdir(parents=True, exist_ok=True)
    return p
