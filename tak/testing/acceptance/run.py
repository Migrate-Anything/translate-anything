"""Running the cases: on the source (record), on the target (replay, grade), with stubbed services, and on a mixed
build."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import shlex
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from tak.core import checks, git, logs, octets
from tak.core.util import (
    PLUGIN_ROOT,
    TakError,
    json_sha,
    now,
    read_json,
    rmtree,
    run_case,
    slug,
    write_json,
)
from tak.run import sandbox
from tak.run.modulesjson import split_top
from tak.run.ws import Workspace
from tak.source import deps
from tak.testing import answers, leftout, normalize, standin
from tak.testing.acceptance import secretenv
from tak.testing.acceptance.base import (
    FIELDS,
    MAX_OUT,
    _exe,
    acc_dir,
    api_boundary,
    build_source,
    case_hash,
    cfg,
    expected_path,
    load_cases,
    read_programs,
    results_path,
    source_copy,
    target_snippet,
)
from tak.testing.acceptance.checks import skip_reason, skips
from tak.testing.diff import difftest
from tak.testing.diff.difftest import _read_out, expect_files_problems, write_files
from tak.testing.recheck import NO_ANSWER
from tak.testing.stub import RecordingProxy, StubServer
from tak.testing.target import tfiles


# ---------------------------------------------------------------- running
def _source_env(ws: Workspace) -> dict:
    env = deps.ready_env(ws)
    if (env is None or not env.get("ok")) and ws.profile.source.env_setup:
        env = deps.setup_env(ws)
    return env or {}


def _snippet_cmd(ws: Workspace, c: dict, side: str, tmp: str, senv: dict, sanitize: bool = False) -> str:
    """`sanitize`: a linked case built with the boundary's memory checker flags (snippet_sanitize), on either side."""
    extra = f" {api_boundary(ws).snippet_sanitize}" if sanitize else ""
    if side == "source":
        tpl = ws.profile.source.probe_run
        if not tpl:
            raise TakError("the source's recipe has no run_program: snippet cases cannot run on the source")
        src = (source_copy(ws) if split_top(ws) else None) or difftest.source_copy(ws)
        flags = (c.get("flags") or "").replace("{src}", str(src)) + extra
        return tpl.format(env=senv.get("env", ""), file=shlex.quote(str(acc_dir(ws) / c["source_snippet"])),
                          tmp=tmp, flags=flags)
    if "target_flags" in c:                  # the source snippet itself, linked to the target's export layer
        b = api_boundary(ws)
        if b is None:
            raise TakError(f"case {c['id']} has target_flags, but the plan has no export layer to link it against")
        return f"{_link_cmd(ws, b, c, tmp, extra)} && {b.snippet_run.format(tmp=tmp)}"
    tpl = ws.profile.target.snippet_run
    if not tpl:
        raise TakError("the target's recipe has no run_program: snippet cases cannot run on the target")
    rel = target_snippet(ws, c)
    if not rel:
        raise TakError(f"case {c['id']} has no target side yet (target_snippets.json: the final wire writes it)")
    f = ws.target / rel
    return tpl.format(target=shlex.quote(str(ws.target)), file=shlex.quote(str(f)), name=f.stem, tmp=tmp)


def _link_cmd(ws: Workspace, b, c: dict, tmp: str, extra: str = "") -> str:
    """Build a snippet's source file on the target's export layer: the boundary's snippet_build with the case's
    target_flags ({src}: the old build, for the headers callers keep; {target_dir}: the target's build dir)."""
    flags = (c.get("target_flags") or "").replace("{src}", str(difftest.source_copy(ws))) \
        .replace("{target_dir}", str(sandbox.target_dir(ws))).replace("{target}", str(ws.target)) + extra
    return b.snippet_build.format(file=shlex.quote(str(acc_dir(ws) / c["source_snippet"])), flags=flags, tmp=tmp)


def build_target(ws: Workspace) -> str:
    """The target's release build (its static library, for the snippets linked to it): '' or the error."""
    cmd = ws.profile.target.build
    if not cmd:
        return ""
    with ws.lock("build"):
        r = sandbox.sh(cmd, ws.target, sandbox.env(ws, "target"))
    if r["exit_code"] == 0:
        return ""
    rec = logs.save(ws, "acceptance", "acc:target_build", cmd=cmd, exit=r["exit_code"], stdout=r["stdout"],
                    stderr=r["stderr"])
    return f"`{cmd}` failed (exit {r['exit_code']}): {logs.excerpt(r['stderr'] + r['stdout'], 1500, rec, ws)}"


def unexported(ws: Workspace, text: str) -> list[str]:
    """Names a snippet linked to the target's export layer could not find (the boundary's missing_symbol_regex)."""
    b = api_boundary(ws)
    rxs = [] if b is None else [b.missing_symbol_regex] if isinstance(b.missing_symbol_regex, str) \
        else b.missing_symbol_regex
    return sorted({m.group(1) for rx in rxs if rx for m in re.finditer(rx, text or "")})


def target_link_problems(ws: Workspace, cs: list[dict]) -> list[str]:
    """Each case builds on the target's export layer, but for names it does not export yet (the fix rounds add
    them: a failure is routed to the layer's unit). Not checked while the target does not build."""
    b = api_boundary(ws)
    if b is None or not cs or build_target(ws):
        return []
    probs = []
    for c in cs:
        if not isinstance(c.get("source_snippet"), str) or not (acc_dir(ws) / c["source_snippet"]).is_file():
            continue                         # validate_case says so
        with tempfile.TemporaryDirectory(prefix="tak-acc-") as tmp, ws.lock(difftest.LOCK, shared=True):
            r = sandbox.sh(_link_cmd(ws, b, c, tmp), Path(tmp), sandbox.env(ws, "target"), timeout=600)
        out = r["stderr"] + r["stdout"]
        if r["exit_code"] != 0 and not unexported(ws, out):
            probs.append(f"{c['id']}: its source snippet does not build on the target's library with its "
                         f"target_flags ({c['target_flags']}): "
                         f"{logs.keep(ws, 'acceptance', 'acc:' + c['id'] + ':link', out.strip(), 600)}")
    return probs


def snippet_units(ws: Workspace) -> dict[str, list[str]]:
    """A split repo: the snippet cases with no target side, by the unit that wrote them (one wire unit each)."""
    if not split_top(ws):
        return {}
    out: dict[str, list[str]] = {}
    for c in load_cases(ws):
        if c.get("kind") == "snippet" and not c.get("target_snippet") and not skip_reason(ws, c):
            out.setdefault(str(c.get("unit") or "acc"), []).append(c["id"])
    return out


def execute(ws: Workspace, c: dict, side: str, env: dict, senv: dict | None = None,
            where: Path | None = None, exe: Path | None = None, sanitize: bool = False) -> dict:
    """Run one case on one side in a fresh temp dir. Returns {stdout, stderr, exit_code, files}. `where`: a split
    repo's mixed build copy, where the program lives; `exe`: a `cli` case's program instead of its own; `sanitize`:
    a linked snippet under the memory checker. Under the old code's copy's lock, shared (difftest.LOCK): a source
    side runs its program from the copy, and a linked snippet builds with the copy's files (`{src}`); taken before
    the build lock below, never inside it."""
    with ws.lock(difftest.LOCK, shared=True):
        return _execute(ws, c, side, env, senv, where, exe, sanitize)


def _execute(ws: Workspace, c: dict, side: str, env: dict, senv: dict | None, where: Path | None, exe: Path | None,
             sanitize: bool) -> dict:
    with tempfile.TemporaryDirectory(prefix="tak-acc-") as tmp:
        if c.get("fixture"):
            src = acc_dir(ws) / c["fixture"]
            if src.is_dir():
                shutil.copytree(src, tmp, dirs_exist_ok=True, symlinks=True)
            else:
                shutil.copy2(src, Path(tmp) / src.name)
        side_env = ws.profile.side(side).run_env   # the recipe's
        full_env = {**os.environ, **side_env, **(c.get("env") or {}), **env}
        try:
            write_files(Path(tmp), c.get("files"))
            stdin = octets.unpack(c.get("stdin"))
            if c["kind"] == "cli":
                if exe is None:
                    progs = read_programs(ws)
                    exe = _exe(ws, progs[difftest.program_of(c, progs)], side, where)
                r = run_case([str(exe), *c.get("args", [])], cwd=tmp, input=stdin, timeout=c.get("timeout", 120),
                             env=full_env)
            else:
                cmd = _snippet_cmd(ws, c, side, tmp, senv or {}, sanitize)
                lock = ws.lock("build") if side == "target" else contextlib.nullcontext()
                with lock:          # in sh: 126/127 is a run that did not happen (answers.no_run)
                    r = run_case(cmd, shell=True, cwd=tmp, input=stdin, timeout=c.get("timeout", 600), env=full_env)
        except (OSError, TakError, KeyError, ValueError) as e:
            r = {"stdout": "", "stderr": str(e), "exit_code": "exec_error"}
        out = {"stdout": r["stdout"][-MAX_OUT:], "exit_code": r["exit_code"],       # a checker's report starts at its
               "stderr": r["stderr"][:MAX_OUT] if sanitize else r["stderr"][-MAX_OUT:],   # first error: keep the head
               "stdout_h": _whole(r["stdout"], c)}      # the whole stdout, as compared (only its tail is kept)
        if len(r["stdout"]) > MAX_OUT or len(r["stderr"]) > MAX_OUT:     # the outputs compared stay cut; all: tak show
            rec = logs.save(ws, "acceptance", f"acc:{c['id']}", exit=r["exit_code"], stdout=r["stdout"],
                            stderr=r["stderr"], cmd=f"{side}{' (memory checker)' if sanitize else ''}")
            if rec.get("id"):
                out["log"] = rec["id"]
        rels = (c.get("judge") or {}).get("expect_files", [])
        ok = not expect_files_problems({"expect_files": rels}, c["id"])     # a path in the case's folder only
        out["files"] = {rel: _read_out(Path(tmp) / rel, MAX_OUT) if ok else None for rel in rels}  # a folder: its files
        return out


def _whole(text: str, c: dict) -> str:
    rules = (c.get("judge") or {}).get("normalize")
    return hashlib.sha256(octets.encode(normalize.apply(text or "", rules))).hexdigest()[:16]


def _differs(c: dict, a: dict, b: dict) -> list[str]:
    """Return compared fields that differ after normalization.
    Use full-output hashes for stdout when both records provide them; otherwise compare stored tails."""
    fields = (c.get("judge") or {}).get("compare", ["stdout", "exit_code"])
    na, nb = _norm_out(a, c), _norm_out(b, c)
    diff = [f for f in fields if na.get(f) != nb.get(f)]
    if "stdout" in fields and "stdout" not in diff and a.get("stdout_h") and b.get("stdout_h") \
            and a["stdout_h"] != b["stdout_h"]:
        diff.append("stdout")
    return diff


def _norm_out(out: dict, c: dict) -> dict:
    rules = (c.get("judge") or {}).get("normalize")
    return {f: ({k: normalize.apply(v, rules) for k, v in out[f].items()} if f == "files"
                else normalize.apply(out[f], rules)) for f in FIELDS if f in out}


def upstream(ws: Workspace, svc: dict) -> str:
    """Where a service really lives: the human's endpoint (the service's env var in secrets.env or the
    environment) beats the case's default `upstream`. Record and replay must agree on it."""
    return secretenv.lookup(ws, svc["env"]) or svc["upstream"]


def _service_env(c: dict, urls: list[str]) -> dict:
    return {s["env"]: u for s, u in zip(c.get("services") or [], urls)}


def stubs_dir(ws: Workspace, cid: str) -> Path:
    return acc_dir(ws) / "stubs" / slug(cid)


def _run_replay(ws: Workspace, c: dict, side: str, env: dict, senv: dict | None = None,
                where: Path | None = None, sanitize: bool = False) -> dict:
    """Run with the case's services answered from the recorded stubs (offline, free)."""

    svcs = c.get("services") or []
    if not svcs:
        return execute(ws, c, side, env, senv, where, sanitize=sanitize)
    servers = [StubServer(stubs_dir(ws, c["id"]) / str(i), seq=True) for i in range(len(svcs))]
    for s in servers:
        s.__enter__()
    try:
        urls = [f"http://127.0.0.1:{s.port}{urlsplit(upstream(ws, svc)).path.rstrip('/')}" for s, svc in zip(servers, svcs)]
        return execute(ws, c, side, {**env, **_service_env(c, urls)}, senv, where, sanitize=sanitize)
    finally:
        for s in servers:
            s.__exit__()


def _run_record(ws: Workspace, c: dict, env: dict, senv: dict, vals: list[str]) -> dict:
    """The live run on the source: every service goes through a recording proxy."""
    svcs = c.get("services") or []
    d = stubs_dir(ws, c["id"])
    if d.exists():
        rmtree(d)
    proxies = [RecordingProxy(d / str(i), upstream(ws, s),
                              redact=lambda t: secretenv.redact(t, vals)) for i, s in enumerate(svcs)]
    for p in proxies:
        p.__enter__()
    try:
        return execute(ws, c, "source", {**env, **_service_env(c, [p.url for p in proxies])}, senv)
    finally:
        for p in proxies:
            p.__exit__()


def step1(c: dict, exp: dict, out: dict) -> str:
    """'' when the run succeeded the way the source did, else why not."""
    if answers.no_run(out, shell=c.get("kind") != "cli"):
        return f"did not run: {out['exit_code']} {out.get('stderr', '')[-500:]}"
    if out["exit_code"] != exp["exit_code"]:
        return f"exit code {out['exit_code']}, the source exits {exp['exit_code']}; stderr: {out.get('stderr', '')[-800:]}"
    miss = [f for f, v in (out.get("files") or {}).items() if v is None and (exp.get("files") or {}).get(f) is not None]
    if miss:
        return f"expected files missing: {miss}"
    return ""


# A snippet case runs on the source in the scratch env (`env_setup`). When that env cannot load the code the snippet
# imports, the snippet dies before it does anything. Such a run says nothing about the
# source. Whether a run reached the code is the acceptance-builder's word: the case goes back to
# it like any case that ended with an error, and it answers `cannot_run` of kind `setup` (the env, not the program:
# recorded again once the env's setup changes), `expect_error` (a real error of the program) or fixes the case. The
# source profile's setup_error is a hint on the case (`setup_hint`): a regex that is empty says nothing, one too wide
# would hide a real behaviour. Only snippets: a cli case runs the program itself, whose own messages may look alike.
def setup_failure(ws: Workspace, c: dict, out: dict) -> str:
    """The line of a failed snippet run's output that says it never reached its own code ('' when none)."""
    rx = ws.profile.source.setup_error
    if c.get("kind") != "snippet" or not rx or out.get("exit_code") in (0, None):
        return ""
    text = f"{out.get('stderr') or ''}\n{out.get('stdout') or ''}"
    m = re.search(rx, text, re.MULTILINE)
    if not m:
        return ""
    end = text.find("\n", m.end())
    return text[text.rfind("\n", 0, m.start()) + 1:end if end >= 0 else None].strip()[:300]


def setup_key(ws: Workspace) -> str:
    """What the source env is made with (its commands and the kit scripts they run): a case that failed on the setup
    is recorded again when it changes."""
    p = ws.profile.source
    h = hashlib.sha256(f"{p.env_setup}\0{p.env_refresh}\0{p.probe_run}".encode())
    for rel in sorted(set(re.findall(r"\{kit\}/(\S+)", f"{p.env_setup} {p.env_refresh} {p.probe_run}"))):
        f = PLUGIN_ROOT / rel
        h.update(f.read_bytes() if f.is_file() else b"")
    return h.hexdigest()[:16]


def _standing(ws: Workspace, c: dict) -> dict | None:
    """The case's record as it stands: the one recorded for the case's current definition, else None."""
    exp = read_json(expected_path(ws, c["id"]), default=None)
    return exp if exp and exp.get("case_hash") == case_hash(ws, c) else None


def pending_record(ws: Workspace) -> list[dict]:
    """Cases (not skipped) whose source output is not recorded for their current definition, or that their unit says
    the setup broke (`cannot_run` kind setup: recorded again once the setup changed)."""
    s = skips(ws)
    out = []
    for c in load_cases(ws):
        if skip_reason(ws, c, s):
            continue
        exp = _standing(ws, c)
        if exp is None:
            out.append(c)
        elif (c.get("cannot_run") or {}).get("kind") == "setup" and exp.get("setup_key") != setup_key(ws):
            out.append(c)                              # the builder said the env broke it: the env changed since
    return out


def record(ws: Workspace, refresh: list[str] | None = None) -> dict:
    """Run cases on the source (twice; live services once, through the recording proxy, then replayed)."""
    todo = pending_record(ws)
    if refresh:
        todo += [c for c in load_cases(ws) if c["id"] in refresh and c not in todo]
    if not todo:
        return {"ok": True, "recorded": 0}
    if any(c.get("kind") == "cli" for c in todo) or any(c.get("flags") for c in todo):
        with ws.lock(difftest.LOCK):     # it builds the copy: no one runs from it meanwhile
            # the old side alone: the answers are the old program's, and the new one may not be written yet (the
            # agent that builds the measure records them beside the phases that write it)
            if difftest.active(ws) and not difftest.source_copy(ws).exists():
                difftest.build(ws, sides=("source",))
        if err := build_source(ws):
            raise TakError(err)
    senv = {}
    if any(c.get("kind") == "snippet" for c in todo) and ws.profile.source.env_setup:
        # set up again: a later install can undo the first one (superstruct:
        senv = deps.setup_env(ws)              # npm install removed the package's own link, every snippet failed)
    elif any(c.get("kind") == "snippet" for c in todo):
        senv = _source_env(ws)
    vals = secretenv.values(ws)
    n_ok, recs = 0, []
    by: dict[str, list[str]] = {}
    for k, c in enumerate(todo, 1):
        env = secretenv.env_for(ws, c)
        a = _run_record(ws, c, env, senv, vals) if c.get("services") else execute(ws, c, "source", env, senv)
        b = _run_replay(ws, c, "source", env, senv)
        j = c.get("judge") or {}
        rec = {"case": c["id"], "case_hash": case_hash(ws, c), "at": now(), "mode": j.get("mode"),
               "setup_key": setup_key(ws), **secretenv.redact_obj(a, vals)}
        missing = [f for f, v in a["files"].items() if v is None]
        shell, compare = c.get("kind") != "cli", j.get("compare", ["stdout", "exit_code"])
        exact = j.get("mode") == "exact"        # else only the exit code is the source's answer (an llm judges)
        state = answers.state_of(a, b, (lambda o, c=c, fs=compare: [_norm_out(o, c).get(f) for f in fs]
                                        + [o.get("stdout_h") if "stdout" in fs else None]) if exact
                                 else (lambda o: o["exit_code"]), shell=shell)
        if state == "did_not_run" or (state is None and missing):
            rec["source_failed"] = (f"expect_files missing on the source too: {missing}" if state is None else
                                    f"the source did not run: {a['exit_code']} {a['stderr'][-500:]}")
            state = "did_not_run"
        elif state == "flaky":
            rec["flaky"] = (_differs(c, a, b) if exact else []) or ["exit_code"]
        if state is None and a["exit_code"] != 0:
            state = "fails"            # an error path is a valid case, but only one its unit says it is (expect_error)
        if state == "fails" and (why := setup_failure(ws, c, a)):      # a hint for the unit that answers it
            rec["setup_hint"] = (f"the source profile's setup_error finds `{why}` in its output: the snippet may "
                                 "never have reached the source's code (the env did not load what it imports; env "
                                 f"setup log: {senv.get('log') or 'none'})")
        if state:
            rec |= _unsettled_log(ws, c, state, secretenv.redact_obj(a, vals), secretenv.redact_obj(b, vals))
        if state in (None, "fails") and memory_checked(ws, c):
            rec["memory"] = _old_memory(ws, c, env, senv, a["exit_code"])
        gone = normalize.erased(a, j.get("normalize"), j.get("compare", ["stdout", "exit_code"])) \
            if state in (None, "fails") else []
        if gone:                     # any kind of case, any judge: its own rules make it pass with any output
            rec |= {"weak": normalize.ERASED, "erased": gone}
            by.setdefault("weak", []).append(c["id"])
        elif state in (None, "fails") and (kind := _standin_passes(ws, c, a, env)):
            rec["weak"] = kind
            by.setdefault("weak", []).append(c["id"])
        elif state:
            by.setdefault(state, []).append(c["id"])
        else:
            n_ok += 1
        recs.append(rec)
        print(f"[{now()}] case {k}/{len(todo)} {c['id']}: "
              + ("weak" if rec.get("weak") else {"did_not_run": "did not run",
                                                 "fails": "exits " + str(a["exit_code"])}.get(state, state or "ok")),
              file=sys.stderr, flush=True)
    for rec in recs:                 # every case, whatever it did: a case that did not pass goes back to its unit
        write_json(expected_path(ws, rec["case"]), rec)
    return {"ok": True, "recorded": len(todo), "usable": n_ok, **by}


# how a case can fail to give an answer on the source; each is answered by the case's unit (tak/testing/answers.py)
ANSWERABLE = ("fails", "flaky", "did_not_run")


def _unsettled_log(ws: Workspace, c: dict, state: str, a: dict, b: dict) -> dict:
    """A case that did not give an answer on the source (or ended with an error): its two runs saved whole, for the
    unit that answers it (tak/testing/answers.py)."""
    return answers.unsettled(ws, "acceptance", answers.log_key("acc", c["id"]), state, a, b,
                             cmd=f"source ({c.get('kind')})", unit=c.get("unit"))


def _state(exp: dict) -> str | None:
    """How a recorded case went on the source (None: one answer)."""
    return exp.get("state")


def expect_error_problem(ws: Workspace, c: dict, exp: dict) -> str:
    """'' when the case's expect_error holds on its record (or it has none), else why not."""
    ee = c.get("expect_error")
    if ee is None:
        return ""
    if not (isinstance(ee, dict) and isinstance(ee.get("sign"), str) and ee["sign"].strip()
            and len(str(ee.get("why") or "").strip()) >= 20):
        return ('expect_error is {"sign": "<words of the error the program prints, in its output>", "why": "<the '
                'error the user meets, in a sentence of at least 20 characters>"}')
    if exp.get("exit_code") == 0:
        return "the source exits 0 on it: it is no error path; take expect_error out of the case"
    if _state(exp) != "fails":
        return f"the source did not give one answer on it ({_state(exp)}): expect_error answers a case that ends " \
               "with the same error twice"
    has = answers.log_has(ws, exp.get("log"), ee["sign"])
    if has is False or (has is None and ee["sign"] not in f"{exp.get('stdout') or ''}\n{exp.get('stderr') or ''}"):
        return (f"the sign `{ee['sign']}` is not in the output of both runs on the source"
                + (f" (`{logs.ref(ws, exp['log'])}`)" if exp.get("log") else ""))
    return ""


def settle(ws: Workspace, cases: list[dict] | None = None, unit: str | None = None,
           verify: bool = False) -> tuple[dict[str, dict], list[str]]:
    """The recorded cases (of `unit`, or all) that did not give an answer on the source, by id: {id, state, sig, log,
    unit} with "left_out" once answered (cannot_run) or, the unit's tries used up, unanswered; a case `fails` whose
    expect_error holds is an answer and not here. And the named checks' errors, for the unit's verify step
    (`verify`: a case not answered is an error even on the unit's last try; it is left out once the try is over)."""
    cases = load_cases(ws) if cases is None else cases
    s = skips(ws)
    out: dict[str, dict] = {}
    probs: list[str] = []
    by_unit: dict[str, list[dict]] = {}
    for c in cases:
        if (unit is not None and c.get("unit") != unit) or skip_reason(ws, c, s):
            continue
        exp = _standing(ws, c)
        if exp is None:
            continue
        by_unit.setdefault(str(c.get("unit") or ""), []).append(c)
        if (why := expect_error_problem(ws, c, exp)) and (
                p := checks.fail(ws, "acc.expect_error", c["id"], f"{c['id']}: {why}", unit=c.get("unit") or "")):
            probs.append(p)
        st = _state(exp)
        if st not in ANSWERABLE or (st == "fails" and c.get("expect_error") and not why):
            continue
        out[c["id"]] = {"id": c["id"], "state": st, "sig": exp.get("sig", ""), "unit": c.get("unit") or "",
                        **({"log": exp["log"]} if exp.get("log") else {})}
    for u, cs in by_unit.items():
        uns = {c["id"]: out[c["id"]] for c in cs if c["id"] in out and out[c["id"]]["state"] in ANSWERABLE}
        mine = [c for c in cs if isinstance(c.get("cannot_run"), dict)]
        entries = [{**c["cannot_run"], "cases": [c["id"]]} for c in mine]
        for c in mine:
            probs += [checks.fail(ws, "acc.cannot_run", f"{c['id']}:cannot_run", p, unit=u)
                      for p in answers.entry_problems(c["cannot_run"], f"{c['id']}: cannot_run", named=False,
                                                             setup=True)]
        # not the last try but the tries over: its own check and its brief, while the agent is out, list them all
        last = not verify and bool(u) and ws.attempts("tests", u) >= ws.config["max_attempts"]
        probs += answers.settle(ws, "acc", entries, uns, {c["id"] for c in cs}, u or "acceptance", unit=u or None,
                                full=False, last=last, labels=[f"{c['id']}: cannot_run" for c in mine],
                                fix="its args, files, `judge.normalize` or `timeout`; a case that checks an error "
                                    "the program reports declares `expect_error`",
                                every="each case's two runs: `tak show source:acc:<id>`", states=ANSWERABLE)
    return out, [p for p in probs if p]


# Run linked snippets under the boundary's memory checker on both source and target libraries.
# A target memory error on a source-clean case becomes a `memory` failure routed to the layer's unit.
def memory_checked(ws: Workspace, c: dict) -> bool:
    """The case runs under the memory checker: linked to the export layer, whose boundary has one."""
    if "target_flags" not in c:
        return False
    b = api_boundary(ws)
    return b is not None and bool(b.snippet_sanitize and b.sanitize_report)


def memory_report(ws: Workspace, text: str) -> str:
    """The checker's report in a run's stderr (from its first error line), '' when it reported nothing."""
    b = api_boundary(ws)
    m = re.search(b.sanitize_report, text or "", re.MULTILINE) if b is not None and b.sanitize_report else None
    return text[m.start():] if m else ""


def _old_memory(ws: Workspace, c: dict, env: dict, senv: dict, exit_code) -> dict:
    """The old library under the checker: {"clean": True}, {"clean": False, "report"}, or {"clean": None, "why"} (it
    did not build or run so: no compiler support, a flag the platform lacks)."""
    out = _run_replay(ws, c, "source", env, senv, sanitize=True)
    if rep := memory_report(ws, out["stderr"]):
        return {"clean": False, "report": rep[:3000]}
    if out["exit_code"] == exit_code:
        return {"clean": True}
    return {"clean": None, "why": f"exit {out['exit_code']} under the checker, {exit_code} without it: "
                                  f"{out['stderr'][-500:].strip()}"}


def _memory(ws: Workspace, c: dict, exp: dict, r: int, env: dict) -> dict:
    """A linked case that passed (or waits for its judge) run again on the target under the checker: {"memory": how
    it went}, with status fail at step "memory" when the old library was clean and the target is not. The run's
    output goes to round r's out/."""
    old = exp.get("memory")
    if old is None:                           # recorded before the check existed: the old library's run now
        old = _old_memory(ws, c, env, _source_env(ws), exp["exit_code"])
        write_json(expected_path(ws, c["id"]), {**exp, "memory": old})
    if old.get("clean") is False:
        return {"memory": "old library not clean"}
    if old.get("clean") is None:
        return {"memory": f"not checked: {old.get('why', '')[:300]}"}
    out = secretenv.redact_obj(_run_replay(ws, c, "target", env, sanitize=True), secretenv.values(ws))
    write_json(acc_dir(ws) / f"round_{r}" / "out" / f"{slug(c['id'])}.memory.json", out)
    if rep := memory_report(ws, out["stderr"]):
        b = api_boundary(ws)
        return {"status": "fail", "step": "memory", "memory": "error",
                "reason": "the old library runs this program with no leak and no memory error under the memory "
                          f"checker ({b.snippet_sanitize}); the target's library does not (rules: `{b.rules}`, "
                          f"Threads and memory). The checker's report:\n{rep[:3000]}"}
    if out["exit_code"] == exp["exit_code"]:
        return {"memory": "clean"}
    return {"memory": f"not checked: exit {out['exit_code']} under the checker on the target: "
                      f"{out['stderr'][-300:].strip()}"}


def _standin_passes(ws: Workspace, c: dict, src: dict, env: dict) -> str | None:
    """The stand-in a `cli` case judged `exact` passes with (graded like a round against the source's `src`), or
    None. Other cases are not checked: a snippet's program is the library itself, an llm verdict costs money."""
    if c.get("kind") != "cli" or (c.get("judge") or {}).get("mode") != "exact":
        return None
    return standin.first(lambda prog: grade(c, src, execute(ws, c, "source", env, exe=prog))["status"] == "pass")


def weak_cases(ws: Workspace) -> dict[str, list[str]]:
    """unit -> its cases recorded as weak (for their current definition)."""
    out: dict[str, list[str]] = {}
    for c in load_cases(ws):
        exp = read_json(expected_path(ws, c["id"]), default={})
        if exp.get("weak") and exp.get("case_hash") == case_hash(ws, c):
            out.setdefault(c.get("unit", ""), []).append(c["id"])
    return out


def erased_fields(ws: Workspace, cid: str) -> list[str]:
    """The fields of a case whose `normalize` rules erased the source's output when it was recorded ([] if none)."""
    exp = read_json(expected_path(ws, cid), default={}) or {}
    return list(exp.get("erased") or []) if exp.get("weak") == normalize.ERASED else []


RULE_STATUSES = {"flaky": "its two runs on the source differ", "source_failed": "recorded from a broken source env",
                 "not_recorded": "its source output was not recorded", "not_judged": "no judge scored it",
                 "target_dirtied": "its run changed the target repo"}


def exclusions(ws: Workspace) -> list[dict]:
    """The acceptance cases left out, as rows of tak/testing/leftout.py: answered in `cannot_run` or unanswered (by
    unit), weak, skipped by a human (or by tak under --yolo), and what the last round left out by tak's own rule
    (RULE_STATUSES)."""
    # not at the top: tak.testing.acceptance.judge imports this file
    from tak.testing.acceptance import judge
    if not acc_dir(ws).exists():
        return []
    uns, _ = settle(ws)
    by: dict[str, list[dict]] = {}
    for e in uns.values():
        by.setdefault(e["unit"] or "acceptance", []).append(e)
    out = [r for u, es in sorted(by.items()) for r in leftout.answer_rows(es, "acceptance", f"acceptance {u}", u)]
    s = skips(ws)
    for c in load_cases(ws):
        if why := skip_reason(ws, c, s):
            out.append(leftout.row(c["id"], "acceptance", "skipped", why,
                                   "tak (yolo)" if why.startswith("yolo:") else "human", "acceptance skipped"))
        elif (exp := read_json(expected_path(ws, c["id"]), default={}) or {}).get("weak"):
            out.append(leftout.row(c["id"], "acceptance", "weak", f"passes on {standin.WHAT.get(exp['weak'], '?')}",
                                   "tak", f"acceptance {c.get('unit') or 'acceptance'}"))
    if (r := leftout.round_of(ws, acc_dir(ws))) is not None:
        out += [leftout.row(cid, "acceptance", x["status"], f"{RULE_STATUSES[x['status']]} (round {r})", "tak",
                            "acceptance", rule=True)
                for cid, x in judge.final(ws, r).items() if x["status"] in RULE_STATUSES]
    return out


def setup_broken(ws: Workspace) -> list[str]:
    """Cases whose run never reached the source's code, by their unit's word (`cannot_run` kind setup): recorded
    again once the env setup changes."""
    said = {c["id"] for c in load_cases(ws) if (c.get("cannot_run") or {}).get("kind") == "setup"}
    return sorted(i for i in settle(ws)[0] if i in said)


DIRTIED = "target_dirtied"


def dirtied_why(dirt: dict[str, str], what: str = "the case's program") -> str:
    """Why a case is not graded: its run changed the target repo. A measure runs in its own folder and leaves the
    target as it found it; one that does not is the kit's fault or the profile's (a `snippet_run` that runs the
    program in the target), never the translated code's, so no fixer gets it."""
    names = list(dirt)
    return (f"{what} changed the target repo ({len(names)} file{'s' if len(names) != 1 else ''}: "
            f"{', '.join(names[:8])}{' ...' if len(names) > 8 else ''}): a measure must leave the target as it found "
            "it, so this is the kit's or the target profile's fault (does its snippet_run run the program in the "
            "target, not in the case's folder?), not the code's. tak put the files back and did not grade the case")


def run_cases(ws: Workspace, r: int) -> dict:
    """Test round r on the target: step 1 for every case, exact compare inline; llm cases wait for the judge."""
    out_p = results_path(ws, r)
    if out_p.exists():
        return read_json(out_p)
    vals = secretenv.values(ws)
    s = skips(ws)
    res: dict[str, dict] = {}
    linked = [c for c in load_cases(ws) if "target_flags" in c and not skip_reason(ws, c, s)]
    build_err = build_target(ws) if linked else ""
    uns, _ = settle(ws)
    watched = (ws.target / ".git").exists()       # a case must leave the target as it found it
    snap = tfiles.status(ws) if watched else {}
    for c in load_cases(ws):
        base = {"mode": (c.get("judge") or {}).get("mode"), "covers": c.get("covers") or {}, "task": c.get("task", "")}
        if why := skip_reason(ws, c, s):
            res[c["id"]] = {**base, "status": "skipped", "reason": why}
            continue
        exp = _standing(ws, c)
        if exp is None:
            res[c["id"]] = {**base, "status": "not_recorded", "reason": "source output not recorded"}
            continue
        if (e := uns.get(c["id"])) and exp.get("state") and e["state"] in ANSWERABLE:
            lo = e.get("left_out") or {}
            res[c["id"]] = {**base, "status": "unanswered" if lo.get("kind", "unanswered") == "unanswered" else "left_out",
                            **({"kind": answers.kind_of(lo)} if lo else {}),
                            "reason": lo.get("why") if lo and lo["kind"] != "unanswered" else
                            f"{_STATE_WHY[e['state']].format(e=exp.get('exit_code'))}, and its unit did not answer it"
                            + (f" (`tak show {e['log']}`)" if e.get("log") else "")}
            continue
        if exp.get("source_failed") or (why := setup_failure(ws, c, exp)):
            res[c["id"]] = {**base, "status": "source_failed",
                            "reason": exp.get("source_failed") or f"recorded from a broken source env: `{why}`; run "
                                      f"`tak acceptance record` to record it again"}
            continue
        if exp.get("flaky"):
            res[c["id"]] = {**base, "status": "flaky", "reason": f"two source runs differ in {exp['flaky']}"}
            continue
        if exp.get("weak"):
            res[c["id"]] = {**base, "status": "weak", "reason": f"passes on {standin.WHAT[exp['weak']]}"}
            continue
        if build_err and "target_flags" in c:
            res[c["id"]] = {**base, "status": "fail", "step": 1, "blocked": "build",
                            "reason": f"the target's library, which this case links to, did not build: {build_err}"}
            continue
        env = secretenv.env_for(ws, c)
        out = secretenv.redact_obj(_run_replay(ws, c, "target", env), vals)
        write_json(acc_dir(ws) / f"round_{r}" / "out" / f"{slug(c['id'])}.json", out)
        res[c["id"]] = {**base, **grade(c, exp, out)}
        if res[c["id"]]["status"] in ("pass", "needs_judge") and memory_checked(ws, c):
            res[c["id"]].update(_memory(ws, c, exp, r, env))
        if watched and (dirt := git.dirtied(snap, tfiles.status(ws))):
            git.put_back(ws.target, dirt)
            res[c["id"]] = {**base, "status": DIRTIED, "files": list(dirt)[:20], "reason": dirtied_why(dirt)}
    data = {"round": r, "at": now(), "cases": res}
    write_json(out_p, data)
    return data


def grade(c: dict, exp: dict, out: dict) -> dict:
    """One target run against the source's: step 1, then the exact compare; an llm case waits for the judge."""
    h = json_sha(_norm_out(out, c), 16)
    if why := step1(c, exp, out):
        return {"status": "fail", "step": 1, "reason": why, "out_hash": h}
    if (c.get("judge") or {}).get("mode") != "exact":
        return {"status": "needs_judge", "out_hash": h}
    ne, no = _norm_out(exp, c), _norm_out(out, c)
    diff = _differs(c, exp, out)
    ahead = "stdout" in diff and ne.get("stdout") == no.get("stdout")      # only ahead of the last part kept
    return {"status": "fail" if diff else "pass", "out_hash": h,
            **({"step": 2, "reason": f"output differs in {diff}" + (
                f" (stdout: before its last {MAX_OUT} characters, which match; the whole outputs: `tak show`)"
                if ahead else ""),
                "expected": {f: _cut(octets.show(ne.get(f))) for f in diff},
                "actual": {f: _cut(octets.show(no.get(f))) for f in diff}} if diff else {})}


def _cut(v: str) -> str:
    """Return the head and tail of a differing output; the complete output remains in the case files."""
    return logs.excerpt(v, answers.CASE_KEPT, where="the case's source and target output files")


def recorded(ws: Workspace, c: dict) -> dict | None:
    """The source's output of a case that can run: recorded for its current definition, not skipped, not failed,
    flaky or weak on the source; one that ended with an error only when its unit said it is an error path."""
    if skip_reason(ws, c):
        return None
    exp = _standing(ws, c)
    if exp is None or exp.get("source_failed") or exp.get("flaky") or exp.get("weak") or setup_failure(ws, c, exp):
        return None
    if _state(exp) == "fails" and (not c.get("expect_error") or expect_error_problem(ws, c, exp)):
        return None
    return exp


def answer_hash(exp: dict) -> str:
    """The recorded answer of a case as tak/testing/recheck.py reads it (an item's `src_h`): what the case asked and
    what the old program gave, not the marks tak writes on the record after (flaky, state, a log, when it was
    recorded). With the whole record hashed, sending a case back (`send_back` marks it flaky) changed its own
    fingerprint: the next `tak next` asked the old program again, found no settled record to compare with and wrote
    the case stable, and it went to a fixer while its unit never got it."""
    return json_sha({k: exp.get(k) for k in ("case_hash", *FIELDS, "stdout_h")}, 16, default=str)


_STATE_WHY = {"fails":"it ends with exit {e} on the source and does not say it checks an error (expect_error)",
              "flaky": "its two runs on the source differ",
              "did_not_run": "it did not run on the source (exit {e})"}


def mixed_cases(ws: Workspace, module: str) -> tuple[list[dict], int]:
    """A split repo's cases a module's mixed build runs: `cli` cases judged `exact` that cover the module (an llm
    judge waits for the final wire); and how many other cases cover it (snippets, llm: run at the wire only)."""
    top = ws.top
    if not split_top(top) or cfg(top).get("kind") == "off":
        return [], 0
    mine = [c for c in load_cases(top) if module in (c.get("covers") or {}).get("modules", [])]
    run = [c for c in mine if c.get("kind") == "cli" and (c.get("judge") or {}).get("mode") == "exact"
           and recorded(top, c)]
    return run, len(mine) - len(run)


def run_mixed(ws: Workspace, where: Path, data: dict) -> None:
    """A module's mixed build: its exact cli cases on the program the mixed copy built, as group `acceptance`."""
    top = ws.top
    run, other = mixed_cases(ws, ws.module)
    if other:
        data["acceptance_not_run"] = other
    if not run:
        return
    g = data.setdefault("groups", {}).setdefault("acceptance", [0, 0])
    vals = secretenv.values(top)
    for c in run:
        exp = recorded(top, c)
        out = secretenv.redact_obj(_run_replay(top, c, "target", secretenv.env_for(top, c), where=where), vals)
        x = grade(c, exp, out)
        g[1] += 1
        data["total"] += 1
        if x["status"] == "pass":
            g[0] += 1
            data["passed"] += 1
            continue
        cmd = " ".join([str(c.get("program", "")), *map(shlex.quote, c.get("args", []))])
        want, got, rec = answers.cut_outputs(
            ws, "integrate", f"integrate:acceptance:{c['id']}", {"stdout": octets.show(exp.get("stdout", ""))},
            {"stdout": octets.show(out.get("stdout", "")), "stderr": octets.show(out.get("stderr", ""))}, cmd=cmd)
        data["failures"].append({"suite": "acceptance", "id": c["id"], "group": "acceptance", "check": "exact",
                                 "cmd": cmd, "files": [], "reason": x.get("reason", ""),
                                 "expected": {"stdout": want["stdout"], "exit_code": exp.get("exit_code")},
                                 "actual": {"stdout": got["stdout"], "exit_code": out.get("exit_code"),
                                            "stderr": got["stderr"]},
                                 **({"log": rec["id"]} if rec and rec.get("id") else {})})


def module_of(ws: Workspace, c: dict, done: list[str]) -> str | None:
    """The one module of a split repo a case covers (its failure goes there), None when it covers several."""
    ms = [m for m in (c.get("covers") or {}).get("modules", []) if m in done]
    return ms[0] if len(ms) == 1 else None


# ---------------------------------------------------------------- the old program asked once more (recheck.py)
def source_recheck(ws: Workspace, items: list[dict], seen=None) -> dict[str, dict | str | None]:
    """A failing acceptance case run on the source once more (its services answered from the recorded stubs), and
    compared with the recorded answer by what its judge compares (an `exact` case: the compared fields after its
    normalize rules; any other: the exit code). {key: None | NO_ANSWER | found}: a run that gives nothing to compare
    is no verdict. `seen(key, verdict)` as each is known."""
    cases = {c["id"]: c for c in load_cases(ws)}
    out: dict[str, dict | str | None] = {it["key"]: None for it in items}
    senv = None
    for it in items:
        c = cases.get(it.get("case") or it["key"][len("acc:"):])
        exp = recorded(ws, c) if c else None
        if not c or not exp:
            continue
        if senv is None and c.get("kind") == "snippet":
            senv = _source_env(ws)
        env = secretenv.env_for(ws, c)
        new = _run_replay(ws, c, "source", env, senv)
        if answers.no_run(new, shell=c.get("kind") != "cli"):
            out[it["key"]] = NO_ANSWER
        else:
            j = c.get("judge") or {}
            if j.get("mode") == "exact":
                diff = _differs(c, exp, new)
            else:
                diff = ["exit_code"] if exp.get("exit_code") != new["exit_code"] else []
            if diff:
                out[it["key"]] = {"why": f"the source gave another {', '.join(diff)} when asked again",
                                  "old": exp, "new": new}
        if seen:
            seen(it["key"], out[it["key"]])
    return out
