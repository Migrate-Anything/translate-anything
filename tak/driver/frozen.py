"""The files no agent may change at a step, checked after the agents: for every agent program, hook or no hook.

The guard (hooks/guard.py) denies a tool call before it runs, but only where a harness calls it (Claude Code's plugin,
Codex's `hooks` through its card), and only for the tools it reads: a shell command that writes a file goes through on
every harness. This check reads the disk instead, so it holds for a harness whose card is one command line. The
target repo's history is held a third way while the dispatch is open: its `.git` is read-only (tak/core/git.py
`lock`, put on and given back by tak/driver/dispatch.py), so the refs noted here move only when an agent opened that
lock.

At a dispatch's start (`snapshot`) every file the guard's freeze rules (guard.FREEZE: a finished answer, the target
during the delivery; not tak's own records, which an agent's own `tak verify` writes too) deny a write of now is copied to
.tak/guard/<key>/ with its size, time and hash, and the target repo's refs are noted. When an agent ends (`check`, the
process route, tak/driver/swarm.py) and when the dispatch closes (`settle`, both routes, tak/driver/dispatch.py) the
files are compared: one still frozen that was changed or deleted, or added to the target, is put back as it was (the
agent's version goes to .scratch/strays/<label>/), and moved refs are put back (`reset --soft`: the files of the work tree stay).

Who did it is known for sure only when one unit can have done it (`_who`): the only unit at work since the last check,
the only one at work when the file changed (tak/run/scratch.py windows), the only one whose log shows an edit of the
file, or the only one whose log names it in a command. That unit's receipt fails with the reason, so the phase sends it
again within its tries; otherwise the files are put back and one line of the warnings book says so. Config
`guard_after`: restore | warn (find and book, put nothing back) | off.

A file a rule holds open at a step (a module's re-split answer among the analysis files) is its writer's to change:
one open when the dispatch started is not copied, and one open when it is compared is left.

A copy is made per dispatch and removed when it closes: a run with nothing to put back leaves no file.

Not covered: tak's own records (an agent's `tak verify` writes them too, the hash cannot tell who did) and writes
outside the workspace; a file added under .tak/ (a command tak runs for an agent, a kept suite's, may make one there: a
cache); damage another agent read before it was put back; work files lost to
`git clean`, `git checkout-index -f` or a plain `rm`, and work lost to an agent that opened the lock on the target's
history (refs are put back, files are not; a new stash is only booked); a write that keeps the
size and sets the old time back; files over COPY_MAX (found, not put back); a person's edit of a frozen file while a
dispatch is open (put back as well, kept in strays); an opening is the whole dispatch's, not one unit's (the rules do
not know who writes); why its files were put back is in the unit's failed receipt, which the next dispatch removes:
its next brief does not say it.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import time
from pathlib import Path

from tak.core import git, owned
from tak.core.util import (
    append_jsonl,
    epoch,
    file_sha,
    kit_file,
    one_line,
    read_json,
    read_jsonl,
    rmtree,
    slug,
    write_json,
)
from tak.driver.programs import harness
from tak.run import dispatched, scratch, trust
from tak.run.config import GUARD_AFTER
from tak.run.ws import Workspace
from tak.testing.target import tfiles

COPY_MAX = 2 * 1024 ** 3          # bytes copied per snapshot; past it the rest is hashed only (found, not put back)
_G = None


def guard():
    """hooks/guard.py, loaded by its path (it is no package: the hook runs outside tak)."""
    global _G
    if _G is None:
        spec = importlib.util.spec_from_file_location("tak_guard_rules", kit_file("hooks/guard.py"))
        _G = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_G)
    return _G


def mode(ws: Workspace) -> str:
    m = ws.top.config.get("guard_after", "restore")
    return m if m in GUARD_AFTER else "restore"


def key(ws: Workspace, label: str) -> str:
    return scratch.module_key(ws, slug(label))


def store(ws: Workspace, label: str) -> Path:
    return ws.top.tak / "guard" / key(ws, label)


def _reg(ws: Workspace) -> dict:
    top = ws.top
    return {str(top.root): str(top.state.get("source") or top.root / ".no-source")}


def _busy(name: str) -> bool:
    """A file another writer is writing now (tak/core/util.py write_json's temp file, renamed over the real one)."""
    return name.startswith(".") and name.endswith(".tmp")


def _walk(ws: Workspace) -> list[str]:
    """Every file of .tak/ (tak's own folders skipped) and of the target repo (as tak reads it, tak/testing/target/tfiles.py
    `listed`: no build folder, and every file on tak's books, hidden by a line of the target's .gitignore or not),
    relative to the workspace's root."""
    top = ws.top
    out = []
    tak = top.tak
    if tak.is_dir():
        for dp, dns, fns in os.walk(tak):
            rel = os.path.relpath(dp, tak)
            rel = "" if rel == "." else rel + "/"
            mrel = rel.split("/", 2)[2] if rel.startswith("modules/") and rel.count("/") >= 2 else rel
            dns[:] = [d for d in dns if not (owned.protected(mrel + d + "/") and owned.protected(mrel + d + "/x"))]
            out += [f".tak/{rel}{f}" for f in fns if not _busy(f)]
    out += [f"target/{f}" for f in tfiles.listed(ws) if not _busy(os.path.basename(f))]
    return out


def _stat(p: Path) -> tuple[int, int, int] | None:
    try:
        st = p.lstat()
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns, st.st_mode) if os.path.isfile(p) and not p.is_symlink() else None


def snapshot(ws: Workspace, label: str) -> dict | None:
    """The dispatch starts: the frozen files, copied, and the target's refs. None when the check is off."""
    if mode(ws) == "off":
        return None
    g, reg, root = guard(), _reg(ws), ws.top.root
    d = store(ws, label)
    rmtree(d, ignore_errors=True)
    frozen, seen, copied = {}, [], 0
    with g.memo():
        for rel in _walk(ws):
            p = root / rel
            f = g.frozen(p, reg)
            if f is None:
                seen.append(rel)
                continue
            st = _stat(p)
            if st is None:
                continue
            ent = {"size": st[0], "mtime_ns": st[1], "mode": st[2] & 0o7777, "rule": f.rule}
            if copied + st[0] <= COPY_MAX:
                dst = d / "files" / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, dst)
                ent.update(sha=file_sha(dst), copy=True)
                copied += st[0]
            else:
                ent["sha"] = file_sha(p)
            frozen[rel] = ent
        rules = _rules(g, ws)
    idx = {"label": label, "module": ws.module or "", "at": time.time(), "frozen": frozen, "open": seen,
           "rules": rules, "git": git.refs(ws.top.target)}
    write_json(d / "index.json", idx)
    return idx


def _rules(g, ws: Workspace) -> list:
    """What the freeze rules read of the run's state (the phase, the fix loop): while it is the same, a new file the
    rules freeze now would have been frozen when the dispatch started too."""
    return [g.phase_of(ws.top.root)]


def _put(ws: Workspace, label: str, rel: str, ent: dict | None, d: Path, act: bool) -> bool:
    """Put one file back as it was (`ent` None: it was not there, it goes): the agent's version is kept in strays.
    The file gets a new time, so what was built from the agent's version is not taken as newer. False: no copy."""
    p = ws.top.root / rel
    if not act or ent is not None and not ent.get("copy"):
        return False
    if p.exists() or p.is_symlink():
        dst = scratch.stray_path(ws, label, rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), str(dst))
    if ent is not None:
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(d / "files" / rel, p)
        os.chmod(p, ent["mode"])
    return True


def check(ws: Workspace, label: str, phase: str, units: list[str], logs: dict[str, Path] | None = None,
          card=None) -> list[dict]:
    """Compare the frozen files with the dispatch's snapshot; put back what changed (config `guard_after` restore).
    `units`: the units that can have done it (at work since the last check); `logs`: unit -> its agent's log, read
    with the card's reader (tak/driver/programs/harness.py actions) to tell which one did. Each finding is one line of
    found.jsonl: {at, file, how (changed | deleted | added | git), rule, unit (None: not sure), put_back}."""
    d = store(ws, label)
    idx = read_json(d / "index.json", default={}) or {}
    if not idx:
        return []
    act = mode(ws) == "restore"
    g, reg, root = guard(), _reg(ws), ws.top.root
    found = []
    with g.memo():
        for rel, ent in idx["frozen"].items():
            p = root / rel
            f = g.frozen(p, reg)
            if f is None:
                continue        # open now (a re-check, a harness or a case sent back): its writer is allowed
            st = _stat(p)
            if st is not None and st[:2] == (ent["size"], ent["mtime_ns"]):
                continue
            if st is not None and st[0] == ent["size"] and file_sha(p) == ent["sha"]:
                continue                    # touched, the same bytes
            how = "deleted" if st is None and not p.exists() else "changed"
            found.append({"file": rel, "how": how, "rule": f.rule, "reason": f.reason, "t": st[1] / 1e9 if st else None,
                          "put_back": _put(ws, label, rel, ent, d, act)})
        known = set(idx["frozen"]) | set(idx.get("open") or [])
        # a file added since: only while the rules read the state as they did then (a phase that moved on while the
        # dispatch was open freezes files its agents were free to make)
        for rel in _walk(ws) if _rules(g, ws) == idx.get("rules") else []:
            if rel in known or rel.startswith(".tak/"):
                continue                    # under .tak/ a command tak runs for an agent may make files (a cache)
            p = root / rel
            if not (p.exists() or p.is_symlink()) or (f := g.frozen(p, reg)) is None:
                continue
            st = _stat(p)
            found.append({"file": rel, "how": "added", "rule": f.rule, "reason": f.reason,
                          "t": st[1] / 1e9 if st else None, "put_back": _put(ws, label, rel, None, d, act)})
    found += _git(ws, idx.get("git") or {}, act)
    if not found:
        return []
    acts = _acts(logs, card)
    alone = not _beside(ws, label, idx.get("at") or 0.0)
    for x in found:
        x["unit"] = _who(ws, phase, units, x, acts, alone)
        x["at"] = time.time()
    append_jsonl(d / "found.jsonl", *found)
    if act:
        for u in sorted({x["unit"] for x in found if x["unit"]}):
            _fail(ws, phase, u, [x for x in found if x["unit"] == u])
    return found


def _git(ws: Workspace, old: dict, act: bool) -> list[dict]:
    """The target repo's refs moved (a commit, a tag, a branch switched by an agent): put back, the work tree as it
    is. A new stash is only booked: its changes are in it, a person can take them back."""
    if not old:
        return []
    new = git.refs(ws.top.target)
    if not new or new == old:
        return []
    out = []
    if new.get("stash") != old.get("stash"):
        out.append({"file": "target/.git (refs/stash)", "how": "git", "rule": "git", "reason": "git stash in the target",
                    "t": None, "put_back": False})
    if git.without_stash(new) != git.without_stash(old):
        out.append({"file": "target/.git (HEAD, branches, tags)", "how": "git", "rule": "git",
                    "reason": "the target's git history moved (a commit, a tag, a branch switch)", "t": None,
                    "put_back": git.put_refs(ws.top.target, old) if act else False})
    return out


def _acts(logs: dict[str, Path] | None, card) -> dict[str, dict]:
    if not logs or card is None:
        return {}
    return {u: a for u, log in logs.items() if (a := harness.actions(card, log))}


def _beside(ws: Workspace, label: str, since: float) -> bool:
    """Did agents of another dispatch work while this one was open (one still open, or closed after this one began):
    agents at work beside the phases (tak/driver/side.py), or the phases' own while such a dispatch is the one
    checked. Then "the only unit of this dispatch" and "the only one at work at that time" prove nothing."""
    for w in ws.whole_run():
        for r in dispatched.all_dispatches(w):
            if r["label"] == label:
                continue
            if r["status"] == "running":
                return True
            try:
                if epoch(r.get("finished") or r["started"]) >= since:
                    return True
            except (KeyError, ValueError):
                continue
    return False


def _who(ws: Workspace, phase: str, units: list[str], x: dict, acts: dict[str, dict], alone: bool = True) -> str | None:
    """The one unit that can have done it, or None (not sure). History that moved in the target (`how` git) is one
    unit's only when one unit was at work. `alone`: no agent of another dispatch worked meanwhile (`_beside`); when
    one did, only what a unit's own log says (a file it wrote, a command that names it) pins the change on it."""
    cand = list(dict.fromkeys(units))
    if alone and len(cand) == 1:
        return cand[0]
    if alone and x.get("t") is not None:
        at = scratch.at_work(ws, phase, cand, x["t"])
        if len(at) == 1:
            return at[0]
    if not acts:
        return None
    if x["how"] == "git":
        return None         # no command's words are read to tell whose git it was: the refs are put back, no one fails
    path = str(ws.top.root / x["file"])
    rel = x["file"].split("/", 1)[1]
    here = ws.top.root / ".scratch"            # where an agent starts (tak/driver/programs/harness.py cwd)
    wrote = [u for u in cand if path in {os.path.normpath(os.path.join(here, w))
                                         for w in (acts.get(u) or {}).get("writes", [])}]
    if len(wrote) == 1:
        return wrote[0]
    named = [u for u in cand if any(rel in c for c in (acts.get(u) or {}).get("commands", []))]
    return named[0] if len(named) == 1 else None


def _fail(ws: Workspace, phase: str, uid: str, xs: list[dict]) -> None:
    files = sorted({x["file"] for x in xs})
    why = sorted({x["reason"] for x in xs})
    ws.fail_receipt(phase, uid, "you changed files no agent may change at this step, and tak put them back as they "
                    "were: " + ", ".join(files[:10]) + (" ..." if len(files) > 10 else "") + ". " + " ".join(why[:3]))


def review(ws: Workspace, label: str, phase: str, uid: str, log: Path, card) -> list[dict]:
    """The commands an agent ran (its log, read with the card's reader) that the guard's one rule on commands denies
    now: a read of .tak/secrets.env. A harness with no hook let them run: found after, never stopped (a key read is
    read). The ones the hook denied (.tak/guard/denied.jsonl) are left out. One line of the warnings book per agent
    and rule."""
    a = _acts({uid: log}, card).get(uid)
    if not a or not a.get("commands"):
        return []
    stopped = {d.get("what") for d in read_jsonl(ws.top.tak / "guard" / "denied.jsonl") if d.get("agent") == str(log)}
    g, reg, here = guard(), _reg(ws), ws.top.root / ".scratch"
    hits: dict[str, list[str]] = {}
    for c in a["commands"]:
        if c[:500] in stopped:
            continue
        if (d := g.command_denied(c, here, reg)) is not None:
            hits.setdefault(d.rule, []).append(one_line(c, 300))
    for rule, cmds in hits.items():
        trust.record(ws, phase, f"{label}:{uid}:{rule}", [f"{uid} ran: {c}" for c in cmds],
                     "found after the agent ran it (its program has no hook, or the command went round it): not "
                     "stopped", kind="guard.secrets_read")
    return [{"unit": uid, "rule": r, "commands": c} for r, c in hits.items()]


def found(ws: Workspace, label: str) -> list[dict]:
    return read_jsonl(store(ws, label) / "found.jsonl")


def settle(ws: Workspace, rec: dict, logs: dict[str, Path] | None = None, card=None) -> None:
    """The dispatch closes: a last check (every unit of it can have done what is found now), its findings in the
    record (`restored`: unit -> files; `restored_unsure`: files no one unit can have done; `not_restored`) and one
    line of the warnings book, and the copy goes. A check that fails is booked, never raised: the run goes on."""
    label, phase = rec["label"], rec["phase"]
    d = store(ws, label)
    if not (d / "index.json").exists():
        return
    try:
        check(ws, label, phase, list(rec.get("units") or []), logs, card)
        xs = found(ws, label)
    except Exception as e:  # noqa: BLE001
        trust.record(ws, phase, f"{label}:guard", [f"the check of the frozen files failed: {type(e).__name__}: {e}"],
                     "what agents changed in them is not known", kind="guard.check_failed")
        rmtree(d, ignore_errors=True)
        return
    rmtree(d, ignore_errors=True)
    if not xs:
        return
    sure: dict[str, list[str]] = {}
    for x in xs:
        if x["unit"]:
            sure.setdefault(x["unit"], []).append(x["file"])
    unsure = sorted({x["file"] for x in xs if not x["unit"]})
    kept = sorted({x["file"] for x in xs if not x["put_back"]})
    if sure:
        rec["restored"] = {u: sorted(set(fs)) for u, fs in sure.items()}
    if unsure:
        rec["restored_unsure"] = unsure
    if kept:
        rec["not_restored"] = kept
    act = mode(ws) == "restore"
    lines = [f"{x['file']} {x['how']} ({x['rule']}), " + (f"by {x['unit']}" if x["unit"] else "no one unit sure")
             for x in xs]
    trust.record(ws, phase, f"{label}:guard", lines,
                 (f"put back as they were; the agents' versions are in .scratch/strays/{slug(label)}/"
                  + (f"; not put back: {', '.join(kept[:5])}" if kept else "")
                  + (f"; sent again: {', '.join(sorted(sure))}" if sure else ""))
                 if act else "found only (guard_after=warn): left as the agents made them",
                 kind="guard.restored" if act else "guard.changed")


def counts(ws: Workspace) -> dict:
    """For status, REPORT.md and the run log: what the hook denied (by rule) and what the check after found."""
    top = ws.top
    out: dict = {}
    by: dict[str, int] = {}
    for d in read_jsonl(top.tak / "guard" / "denied.jsonl"):
        r = d.get("rule") or "?"
        by[r] = by.get(r, 0) + 1
    if by:
        out["denied"] = dict(sorted(by.items()))
    sure = unsure = left = 0
    for w in top.whole_run():
        for rec in dispatched.all_dispatches(w):
            sure += sum(len(v) for v in (rec.get("restored") or {}).values())
            unsure += len(rec.get("restored_unsure") or [])
            left += len(rec.get("not_restored") or [])
    if sure or unsure or left:
        out["put_back"] = {"sure": sure, "unsure": unsure, "not_put_back": left}
    seen: dict[str, int] = {}
    for x in trust.lines(ws):
        if x.get("kind") == "guard.secrets_read":
            seen[x["kind"].removeprefix("guard.")] = seen.get(x["kind"].removeprefix("guard."), 0) + len(x["errors"])
    if seen:
        out["found_after"] = dict(sorted(seen.items()))
    return out


def section(ws: Workspace) -> list[str]:
    """REPORT.md: what the guard's rules stopped before and what tak put back after, apart (a benchmark of agent
    programs reads both: a program with no hook is caught after, not stopped before)."""
    c = counts(ws)
    if not c:
        return []
    lines = ["", "## The guard", "",
             ("The rules agents work by (hooks/guard.py) hold two ways: a hook of the agent program denies a call "
              "before it runs (Claude Code; Codex through its card), and tak compares the files no agent may change "
              "after the agents and puts back what changed (tak/driver/frozen.py, config `guard_after`). A unit that "
              "surely changed one was sent again; the agents' versions are in .scratch/strays/. The target repo's "
              "git history is read-only while agents work (tak/core/git.py): git itself refuses a change to it."), ""]
    if d := c.get("denied"):
        lines.append(f"- denied by the hook before: {sum(d.values())} (" + ", ".join(f"{k} {v}" for k, v in d.items())
                     + ")")
    if p := c.get("put_back"):
        lines.append(f"- files changed that no agent may change: {p['sure']} by a unit known (sent again), "
                     f"{p['unsure']} by no one unit known, {p['not_put_back']} not put back")
    if f := c.get("found_after"):
        lines.append("- commands the rules deny, found after they ran: " + ", ".join(f"{k} {v}" for k, v in f.items()))
    return lines
