"""A fake agent that drives a whole run with `tak next` (tests/driver/test_hints_off.py).

Unlike test_full_flow, which is a script of one run step by step, this is a loop: it asks `tak next`, runs a job the
way the driver does, answers a workflow with the answer a good agent would give for the fixture repo (from the
repo, never from tak's drafts), and goes on until `done`. Where the kit cannot go on (a stop, a Python error, a check
that fails a right answer, a measure that reads nothing), the loop looks the place up in a list of known breaks: a
known one is recorded and its bypass (what a person or a real agent would do) lets the run go on; an unknown one
fails the test with what happened.
"""
from __future__ import annotations

import contextlib
import io
import re
import shlex
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field

from conftest import hand_in, report_open, rows_known

from helpers.actions import as_workflow, phase_of, units_of
from tak.cli import main
from tak.phases.machine import next_action
from tak.run import dispatched, runcopy

KINDS = ("stop", "python error", "silent mismeasure", "forces the agent")
# the config of a whole fake run after `hints=...`: no stop to wait for a person, the recipe and the review by agents
RUN_SETS = ("yolo=true", "max_attempts=2", "difftest.min_cases=5", "rules.recipe=agent", "review.on=true")


@dataclass
class Break:
    """One place where a run with hints off cannot go on by itself."""
    id: str
    phase: str
    where: str                   # file:line in the kit
    kind: str                    # one of KINDS
    task: int                    # the task of  that removes it
    match: str                   # regex on what happened (a stop's why, an error, a failed check's errors)
    bypass: Callable | None = None   # (ws, what) -> None: what lets the run go on
    repos: tuple[str, ...] = ()      # only on these fixture repos (empty: every one)

    def __post_init__(self):
        assert self.kind in KINDS, self.kind


@dataclass
class Run:
    ws: object
    repo: str
    known: list[Break]
    answers: dict                # (regex at the start of the phase, agent or *) -> fn(run, action, unit) -> None
    after: list = field(default_factory=list)   # [(regex on a job's command, fn(run, cmd, rc, out))]: the checks
                                                # that the job measured what it should (a planted error was seen)
    seen: dict[str, str] = field(default_factory=dict)      # break id -> what happened (first time)
    steps: list[str] = field(default_factory=list)
    memo: dict = field(default_factory=dict)                # the fake agent's own notes (a planted error, a try)
    briefs: dict[str, str] | None = None                    # set to {}: each unit's `tak brief`, read as an agent
                                                            # would before it works ("<phase>:<unit>" -> text)
    info: object = None                                     # what the fake agent knows of the repo and the target
                                                            # (helpers/fake_answers.py Repo)

    @property
    def root(self) -> str:
        return str(self.ws.root)

    def hit(self, phase: str, what: str) -> Break:
        """The known break for this event (recorded), else the test fails with what happened."""
        for b in self.known:
            if (not b.repos or self.repo in b.repos) and (b.phase in ("*", phase)) and re.search(b.match, what, re.DOTALL):
                self.seen.setdefault(b.id, what[:400])
                return b
        raise AssertionError(f"new break on {self.repo} in phase {phase} (add it to KNOWN with where, kind, task and "
                             f"a bypass, or fix the kit):\n{what}\n\nsteps so far: {self.steps[-15:]}")

    def tak(self, *args: str, ok: bool = True, job: bool = False) -> tuple[int, str]:
        """A tak command, its exit code and what it printed. A failure that `ok` expected not to happen is a break
        (looked up; its bypass runs, then the command runs once more): any failure of the fake agent's own check
        of a right answer, and a stop (exit 2) of a driver's job (`job`: exit 1 is a job's normal "not yet")."""
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                rc = main([*args, *([] if "--ws" in args else ["--ws", self.root])])
        except Exception as e:
            b = self.hit(self.ws.current().state["phase"],
                         f"`tak {' '.join(args)}`: {type(e).__name__}: {e} at {_kit_frame(e.__traceback__)}")
            if b.bypass is None:
                raise
            b.bypass(self, e)
            return self.tak(*args, ok=ok, job=job)
        if ok and (rc == 2 if job else rc != 0):
            b = self.hit(self.ws.current().state["phase"], f"`tak {' '.join(args)}` exited {rc}: {out.getvalue()}")
            if b.bypass:
                b.bypass(self, " ".join(args))
            return self.tak(*args, ok=False)
        return rc, out.getvalue()


def _kit_frame(tb) -> str:
    """The last frame of the kit's own code in a traceback: file:line function."""
    frames = [f for f in traceback.extract_tb(tb) if "/tak/" in f.filename]
    f = frames[-1] if frames else traceback.extract_tb(tb)[-1]
    return f"{f.filename.split('/tak/')[-1]}:{f.lineno} {f.name}"


def drive(run: Run, max_steps: int = 300) -> dict:
    """`tak next` until done; returns the last action."""
    with runcopy.active(run.root):
        for _ in range(max_steps):
            ws = run.ws
            ws._state = None
            report_open(ws)
            try:
                a = as_workflow(next_action(ws))     # the process route's job: the workflow it replaces
            except Exception as e:
                phase = ws.current().state["phase"]
                b = run.hit(phase, f"{type(e).__name__}: {e} at {_kit_frame(e.__traceback__)}")
                if b.bypass is None:
                    raise
                b.bypass(run, e)
                continue
            phase = a.get("phase") or ws.current().state["phase"]
            step = f"{phase}:{a['action']}"
            if a["action"] == "done":
                run.steps.append(step)
                return a
            if a["action"] == "job":
                cmd = shlex.split(a["cmd"])
                cmd = cmd[1:] if cmd and cmd[0] == "tak" else cmd
                line = " ".join(c for c in cmd if not c.startswith("/") and c != "--ws")
                run.steps.append(f"{step}:{line}")
                rc, out = run.tak(*cmd, job=True)
                for rx, fn in run.after:
                    if re.search(rx, line):
                        fn(run, cmd, rc, out)
            elif a["action"] == "workflow":
                rows_known(a)
                us = units_of(a)
                ph = phase_of(a)
                run.steps.append(f"{step}:{ph}:{[u['id'] for u in us]}")
                for u in us:
                    if run.briefs is not None:      # the agent reads its brief first (a brief that fails is a break)
                        run.briefs[f"{ph}:{u['id']}"] = run.tak("brief", ph, u["id"], ok=False)[1]
                    fn = _answer_of(run, ph, u["agent"])
                    fn(run, a, u)
                w = ws.current()
                if any(r["label"] == a["label"] for r in dispatched.open_dispatches(w)):
                    hand_in(w, a["label"])
            elif a["action"] == "stop":
                run.steps.append(step)
                b = run.hit(phase, f"stop: {a.get('why')}")
                if b.bypass is None:
                    raise AssertionError(f"known break {b.id} stops the run and has no bypass")
                b.bypass(run, a)
            else:
                raise AssertionError(f"the fake driver does not take a {a['action']!r} action: {a}")
        raise AssertionError(f"no end after {max_steps} steps: {run.steps[-20:]}")


def _answer_of(run: Run, phase: str, agent: str):
    for (ph, ag), fn in run.answers.items():
        if re.match(ph, phase) and ag in (agent, "*"):
            return fn
    raise AssertionError(f"the fake agent has no answer for phase {phase!r}, agent {agent!r} on {run.repo} (a test "
                         f"gap, not a kit break): steps {run.steps[-10:]}")
