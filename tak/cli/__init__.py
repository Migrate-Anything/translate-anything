"""tak command-line interface. Every command prints JSON (except `brief`/`status --text`).

This file holds the parser (every command, its arguments and its help, in the order `tak` lists them) and `main`.
The function of a command is `cmd_<name>` of one module of this package, loaded only when that command runs, so a
light command (`tak say`, which ends every agent) does not load the whole kit:
- `setup`: making a run and its settings (init, doctor, models, clone, phase, env, rules, hints);
- `runner`: running it (next, run, job, the runner's own calls, dispatches, status, report, review);
- `agent`: a unit's brief and the checks of its answer (brief, build, verify, lint, own, who, symbols, parse);
- `notes`: what an agent writes into the run's books or reads from them while it works (say, show, recipe, place);
- `steps`: the steps of the phases (analyze, deps, docs, the measures, the mixed build, materials, deliver, ...).
A command function only reads its arguments, calls the module of its field, and prints.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import signal
import sys
import threading

from tak import __version__
from tak.core.util import NotJson, TakError, emit, set_case_memory, stop_groups, stop_words
from tak.run import env, runcopy, sandbox
from tak.run.ws import PHASES, Workspace

# The kinds of `tak verify`, in the order its usage lists them. Every one but PROFILE_KINDS is the word of a check of
# tak/phases/table.py (`verbs`; tests/driver/test_verifiers.py holds them equal). Not read from there: that module
# loads most of the kit, and the parser of every command needs this list; its order is the one an agent reads.
VERIFY_KINDS = ("env", "plan", "scaffold", "master", "tests", "harness", "kept", "split", "place",
                "hybrid", "boundary", "wire", "gen", "resplit", "profile", "bridge", "bridge-examples", "target",
                "recipe", "dep", "deps", "acceptance", "materials", "deliver", "analyze", "decide",
                "member")
PROFILE_KINDS = ("target", "bridge-examples")       # the kit's checks of its own profiles: no unit, no receipt


def ws_of(a) -> Workspace:
    """The workspace a command works on: the module being migrated, in a repo split into modules. The run's book of
    installed tools is put on this process's environment (tak/run/env.py), so every command tak runs sees them, and
    the memory cap of a test case is the config's (sandbox.case_memory), so every case this process runs has it."""
    ws = Workspace.locate(getattr(a, "ws", None)).current()
    env.apply(ws)
    set_case_memory(sandbox.case_memory(ws))
    return ws


def done(r: dict) -> int:
    """Print a command's answer; its exit code is 0 when it says ok, else 1."""
    emit(r)
    return 0 if r["ok"] else 1


def _lang_flags(s) -> None:
    s.add_argument("--pair", help="<source-lang>-<target>, e.g. c-rust: shortcut for --source-lang/--target")
    s.add_argument("--source-lang", help="a folder of profiles/langs/ (e.g. c, python)")
    s.add_argument("--target", help="the target language: a folder of profiles/targets/ (e.g. go, rust), or any "
                                    "language (no profile: no hints); no default")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tak", description="TranslateAnything deterministic core")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, mod, **kw):
        """A command: its function is cmd_<name> of tak/cli/<mod>.py, loaded only when it runs (`_load`)."""
        sp = sub.add_parser(name, **kw)
        sp.add_argument("--ws", help="workspace dir (default: $TAK_WS or search upward)")
        sp.set_defaults(fn=f"{mod}:cmd_{name.replace('-', '_')}")
        return sp

    s = add("init", "setup", help="create a migration workspace")
    s.add_argument("source")
    _lang_flags(s)
    s.add_argument("--out", required=True)
    s.add_argument("--spec", help="this run's own rules (e.g. the API a library must export), read after the "
                                  "language rules; copied into the workspace")
    s.add_argument("--deliver", help="a delivery contract (TOML, see tak/testing/deliver/__init__.py): at the end, put the "
                                     "target back inside a copy of the source repo, built by the repo's own build; "
                                     "copied into the workspace")
    s.add_argument("--set", action="append",
                   help="config key=json-value (e.g. max_attempts=2, models.agent.planner='{\"model\":\"sonnet\"}')")
    s.add_argument("--yolo", action="store_true", help="fully hands-off: take every agent decision (source analysis, dependencies) without "
                                                         "the review stop")
    s.add_argument("--check", action="store_true", help="check the arguments and print the models the run will use "
                                                          "(as `tak models --text`); writes nothing")
    s = add("doctor", "setup", help="check external tools")
    _lang_flags(s)
    s.add_argument("--set", action="append", help="config key=json-value, as `tak init` takes it: checked as the run "
                                                  "will have it (its agent program, its route)")
    s.add_argument("--spec", help="this run's own rules file (checked that it exists)")
    s.add_argument("--deliver", help="a delivery contract (checked that it loads)")
    s.add_argument("--probe", action="store_true", help="ask the model one short question through the agent program "
                                                        "(on its tier `cheap`; costs a few cents)")
    s = add("status", "runner")
    s.add_argument("--text", action="store_true")
    s.add_argument("--advice", action="store_true",
                   help="also scan each unit's code for advice now (slow on a big repo: every unit, the target's "
                        "package list)")
    add("next", "runner", help="the next action for the /translate driver")
    s = add("run", "runner", help="the process route with no driver: `tak next` and each job it offers, until a "
                                 "review, a stop or the end (the answer printed as `tak next` gave it); `wait`: wait "
                                 "until the run's runner (scripts/translate.sh) stops, and say where the run stands; "
                                 "`job`: the job the driver handed over, run once as the runner runs it (its lines "
                                 "on stderr)")
    s.add_argument("action", nargs="?", choices=["wait", "job"])
    s.add_argument("--minutes", type=float, default=30, help="wait: at most this long (then `state: running`)")
    s.add_argument("--text", action="store_true", help="wait: as text, its first line `state: <state>`")
    s = add("job", "runner", help="run the offered job (no time limit), or show its status")
    s.add_argument("action", choices=["run", "status", "ended"],
                   help="ended: the process that ran the job died before it wrote how the job ended; --exit tells "
                        "its exit (a driver in a session, after its background `tak job run`; the runner tells it "
                        "itself, tak/cli/runloop.py run_job)")
    s.add_argument("--exit", type=int, help="ended: the runner's exit code (128+N: killed by signal N)")
    s.add_argument("--text", action="store_true")
    s = add("deliver", "steps", help="the delivery (tak init --deliver): `baseline` runs the contract's builds "
                                         "on the source (a job); `export <dir>` makes <dir> hold the delivered repo; "
                                         "`code-bug <file>` (the deliverer): a failure of the contract is the code's")
    s.add_argument("action", choices=["baseline", "export", "code-bug"])
    s.add_argument("dir", nargs="?", help="export: the folder; code-bug: the target's file the failure is in")
    s.add_argument("--force", action="store_true", help="export: into a folder with files that is not a git repo")
    s.add_argument("--command", help="code-bug: the failing command or check of the contract, or its label")
    s.add_argument("--why", help="code-bug: a line of its output that shows the cause in the file")
    s.add_argument("--build", help="code-bug: the contract's build, when it has more than one")
    s = add("materials", "steps", help="the materials step: `baseline` builds the target before the unit "
                                             "`manifest` changes its manifest (a job), so its check knows whether the "
                                             "build was broken already")
    s.add_argument("action", choices=["baseline"])
    s = add("source", "steps", help="the read-only lock on the source repo")
    s.add_argument("action", choices=["unlock", "accept"])
    s = add("models", "setup", help="the resolved model and effort per phase and agent; `env`: shell lines "
                                       "that point the agent program's short model names at models.map (and "
                                       "set MODEL and EFFORT for --driver)")
    s.add_argument("action", nargs="?", choices=["env"])
    s.add_argument("--driver", help="env: the driver's model, printed back as MODEL=<its tier> under a map, with "
                                    "EFFORT=<config models.driver.effort>")
    s.add_argument("--text", action="store_true")
    s = add("phase", "setup", help="force the phase (manual override)")
    s.add_argument("phase", choices=PHASES)
    s = add("clone", "setup", help="copy the workspace (--ws) to OUT, which then runs on its own (same source); "
                                     "for checks on a finished run without touching it")
    s.add_argument("out")
    s.add_argument("--phase", choices=PHASES, help="set the clone's phase (as `tak phase`)")
    s.add_argument("--full", action="store_true", help="also copy the repos acceptance mining cloned")
    s = add("docs", "steps")
    s.add_argument("which", choices=["source"])
    s = add("symbols", "agent", help="the items the target's own tool sees in one target file (name, kind, "
                                         "parent type, lines): what tak's checks of a defined item read")
    s.add_argument("file", help="a target file, relative to the target tree")
    s = add("show", "notes", help="the whole output of what tak ran (a failed build, a test round, a failure "
                                   "whose output a record cut), numbered, by failure key or log id")
    s.add_argument("what", help="a failure key (test:<path>$<name>, tests:build, diff:<id>, kept:<suite>:<id>, ...) "
                                "or a log id (as `tak show <id>` in a record's text)")
    s.add_argument("--round", help="the log of this round (default: the newest)")
    s.add_argument("--unit", help="the log of this unit's check")
    s.add_argument("--grep", help="only the lines this regex finds (with --context lines around)")
    s.add_argument("--context", type=int, default=2)
    s.add_argument("--lines", help="only these lines: <first>-<last>")
    s.add_argument("--head", type=int, help="the first N lines (of what the other options pick)")
    s.add_argument("--tail", type=int, help="the last N lines")
    s.add_argument("--list", action="store_true", help="list the saved outputs of this key (JSON)")
    s = add("parse", "agent", help="read a command's output with a reader tak has (test, list, build or packages reader), "
                                     "printed as tak reads it; --list: every reader tak has")
    s.add_argument("reader", nargs="?", help="a reader's name (tak parse --list)")
    s.add_argument("file", nargs="?", help="the command's output (default: stdin)")
    s.add_argument("--list", action="store_true", help="every reader tak has: name, kind, sides, needs (the second command a reader reads too) (JSON)")
    s.add_argument("--regex", help="the pattern of the `regex` build reader")
    s = add("brief", "agent", help="print the brief for one unit")
    s.add_argument("phase")
    s.add_argument("id")
    s = add("schema", "agent", help="print the format of a file an agent writes for tak (its keys, how tak uses "
                                      "them, what the check refuses); with no name: the names")
    s.add_argument("name", nargs="?")
    s = add("build", "agent", help="locked build; errors filtered to --unit/--files")
    s.add_argument("--unit")
    s.add_argument("--files", nargs="*")
    s.add_argument("--scope")
    s = add("verify", "agent", help="check a unit's answer: protocol and outcome checks fail it; the advice of "
                                       "lint checks is its `lint` and never does")
    s.add_argument("kind", choices=VERIFY_KINDS)
    s.add_argument("id", nargs="?", default="")
    s.add_argument("extra", nargs="*")
    s = add("lint", "agent", help="read only: the advice of the lint checks on a unit's answer as it is now (the "
                                   "same arguments as verify); it never fails an answer and writes nothing")
    s.add_argument("kind", choices=[k for k in VERIFY_KINDS if k not in PROFILE_KINDS])
    s.add_argument("id", nargs="?", default="")
    s.add_argument("extra", nargs="*")
    s = add("analyze", "steps", help="the source analysis: facts, the reviewer's summary, approval")
    s.add_argument("action", choices=["facts", "approve", "tree", "scan-links", "links", "join-kept"])
    s.add_argument("dir", nargs="?", default="", help="tree: the directory to show deeper; links: the folder whose "
                                                      "parts and links to show")
    s.add_argument("--depth", type=int, default=2, help="tree: levels below the directory")
    s = add("review", "runner", help="the review the run waits for (analysis or dependencies), if any")
    s.add_argument("--text", action="store_true")
    s = add("deps", "steps", help="third-party dependency phase")
    s.add_argument("action", choices=["scan", "env", "approve"])
    s = add("stub-server", "steps", help="replay canned HTTP responses (.tak/difftest/stubs)")
    s.add_argument("--port", type=int, default=0)
    s = add("settle", "runner", help="check units whose agents returned without their verify step (the job "
                                       "`tak next` offers, with the unit ids)")
    s.add_argument("phase")
    s.add_argument("ids", nargs="*")
    s = add("say", "notes", help="an agent's last step: its summary, its blockers and the hints it set aside "
                                 "(JSON on stdin), kept for the next try and the report")
    s.add_argument("phase")
    s.add_argument("unit")
    s = add("dispatch", "runner", help="workflow dispatch records (list); a workflow that returned is closed by "
                                           "the next `tak next`")
    s.add_argument("action", choices=["list"])
    s = add("swarm", "runner", help="the job of a dispatch of the process route: start each unit's agent, a process "
                                     "of the run's agent program, in the order of their deps (tak/driver/swarm.py)")
    s.add_argument("action", choices=["run"])
    s.add_argument("label")
    s = add("side", "runner", help="the agents at work beside the phases: `wait` (a job) until none is, `stop` them "
                                   "(the run stops) (tak/driver/side.py)")
    s.add_argument("action", choices=["wait", "stop"])
    s = add("log", "runner", help="run log entries: human help (minutes)")
    s.add_argument("kind", choices=["human"])
    s.add_argument("amount", help="minutes")
    s.add_argument("what", nargs="*", help="what was done")
    s = add("runlog", "runner", help="per-repo run log: ingest one driver run")
    s.add_argument("action", choices=["ingest"])
    s.add_argument("--log", help="ingest: the driver's stream-json log")
    s.add_argument("--why", default="", help="ingest: why the driver run ended")
    s.add_argument("--unread", action="store_true",
                   help="ingest: every driver run log next to the workspace that has no record yet (a runner killed "
                        "in the middle of one); --why defaults to `stopped`")
    s = add("driver", "runner", help="runner: after a driver run, how it ended (why, what to wait for or stop on), "
                                       "its cost into the run log, and the workflow it left closed (tak/cli/runloop.py ended)")
    s.add_argument("action", choices=["ended"])
    s.add_argument("--log", required=True, help="the driver's stream-json log")
    s.add_argument("--exit", type=int, default=0, help="the driver's exit code")
    s.add_argument("--watched", default="exited", help="what the watchdog said (`stuck` when it killed the driver)")
    s = add("wait", "runner", help="runner: wait for the model's API after a driver run whose end says so (a usage "
                                   "limit, the API down), asking it again after each sleep (tak/driver/programs/ends.py wait_out)")
    s.add_argument("--why", required=True, choices=["session_limit", "gateway_down"])
    s.add_argument("--reset-at", type=int, default=0, help="unix time the limit resets (0: unknown)")
    s.add_argument("--detail", default="", help="what the API said")
    s.add_argument("--model", default="", help="the driver's model, for the one-question probe")
    s = add("watch", "runner", help="runner watchdog: wait for a driver pid, kill it if its workflow is stuck")
    s.add_argument("--pid", type=int, required=True)
    s.add_argument("--log", required=True, help="the driver's stream-json log")
    s.add_argument("--poll", type=float, default=60)
    s.add_argument("--run", default="", help="the driver run's id (its TAK_DRIVER_RUN): only the workflows it sent "
                                             "are watched (all, if not given)")
    s = add("procs", "runner", help="runner: stop the processes a driver run or a job left (tak/driver/procs.py)")
    s.add_argument("action", choices=["sweep"])
    s.add_argument("--sid", type=int, help="every process of this session (the pid the runner started with setsid)")
    s.add_argument("--marker", default="", help="every process whose TAK_DRIVER_LOG starts with this (Linux)")
    s.add_argument("--grace", type=float, default=5, help="seconds between SIGTERM and SIGKILL")
    s = add("map", "agent", help="the map of the work, once the new code is being written: `show` the parts "
                                 "(each with the stub bodies and missing files tak counts now), `set` a change of it "
                                 "(JSON on stdin) (tak/units/workmap.py)")
    s.add_argument("action", choices=["show", "set"])
    s.add_argument("parts", nargs="*", help="show: these parts alone")
    s = add("team", "agent", help="the agents one agent leads: `give` a piece of work (its words on stdin), `list` "
                                  "them, `wait` until one ends, `stop` one (tak/driver/team.py)")
    s.add_argument("action", choices=["give", "list", "wait", "stop"])
    s.add_argument("name", nargs="?", default="", help="give, stop: the agent's name (one that has ended goes on in its "
                                                       "session)")
    s.add_argument("--part", action="append", default=[], help="give: a part of the map the work is about")
    s.add_argument("--after", action="append", default=[], help="give: it starts once this agent has ended")
    s = add("who", "agent", help="the unit that owns each file (reads only; changes nothing)")
    s.add_argument("files", nargs="+")
    s = add("recipe", "notes", help="wrong: a command of the frozen recipe is wrong or missing for your work (a "
                                       "unit reports it; the recipe-writer changes the recipe, then your unit goes "
                                       "out again)")
    s.add_argument("action", choices=["wrong"])
    s.add_argument("side", help="the recipe's side: target")
    s.add_argument("--key", required=True, help="the recipe's key that is wrong or missing: fetch, fetch.cmd, "
                                                "build.cmd, test.cmd, packages, tools, ...")
    s.add_argument("--why", required=True, help="what the command does wrong or lacks for your work, and what it "
                                                "should do")
    s.add_argument("--unit", required=True, help="your own unit")
    s.add_argument("--evidence", nargs="+", default=[], help="cmd:<log id>[:<first>-<last>] of a log tak saved of "
                                                             "the recipe's command (a failed spike names its log)")
    s.add_argument("--run", default="", help="a command you ran that shows it: tak runs it in the target repo and "
                                             "keeps its log as the evidence")
    s = add("place", "notes", help="the test-placer places test files of its batch in a module")
    s.add_argument("action", choices=["assign"])
    s.add_argument("module", nargs="?", default="", help="a module of the split, or `none` (a kept suite's file that "
                   "tests no module)")
    s.add_argument("--files", nargs="+", default=[], help="files of your batch, or a folder/ (its files in your batch)")
    s.add_argument("--match", default="", help="a glob over the files of your batch, instead of --files")
    s.add_argument("--why", default="", help="what the test checks, and why that is this module's code")
    s.add_argument("--name", default="", help="the name (a function, a type, a program) the cited lines hold")
    s.add_argument("--evidence", nargs="+", default=[], help="<file>:<line> of a file you place and of a code file of "
                   "the module, each holding --name")
    s = add("tests", "steps")
    s.add_argument("action", choices=["inventory", "register", "map", "list", "verdict", "source-list", "rule"])
    s.add_argument("args", nargs="*", help="map: <unit> <map.json> (each source case -> its target tests); list: "
                                          "<unit> (the source cases and the tests the runner sees in the unit's "
                                          "files); source-list: the source's runner lists the source tests (the "
                                          "draft); rule <answer.json>: what each source test file is (tests, a "
                                          "helper, nothing to translate); verdict <test> agree|disagree: on a case "
                                          "a translation calls not applicable")
    s.add_argument("--reason", default="", help="verdict: why")
    s = add("acceptance", "steps", help="acceptance tests: record, needs, skip, verdict, mine")
    s.add_argument("action", choices=["record", "needs", "skip", "verdict", "mine"])
    s.add_argument("args", nargs="*", help="record: case ids to re-record; skip: what; verdict: <round> <case>")
    s.add_argument("--reason", default="", help="skip / verdict: why (required)")
    s.add_argument("--score", type=float, help="verdict: 0..1, how well the target output does the task vs the source")
    s = add("kept", "steps", help="kept test suites (the source's own tests run against the target): run one on "
                                   "the source (baseline), read each module's link surface from the old build "
                                   "(link-surface) and the struct layouts C code reads from its debug info "
                                   "(layouts)")
    s.add_argument("action", choices=["baseline", "link-surface", "layouts"])
    s.add_argument("suite", nargs="?", default="", help="baseline: the suite id")
    s = add("integrate", "steps", help="the mixed build of a module (split repo): run its cases on the source "
                                             "(baseline), or one round on the mixed build (run; a round measured "
                                             "after files of a done module changed runs that module's tests too)")
    s.add_argument("action", choices=["baseline", "run"])
    s.add_argument("n", type=int, nargs="?", default=0)
    _measure_flags(s)
    s = add("env", "setup", help="the tools installed for this run (env.prefix): `sh` prints the env.sh to source, "
                                 "`show` the book and what is missing")
    s.add_argument("action", choices=["sh", "show"])
    s = add("hints", "setup", help="read only: the kit's hints (rules, drafts) agents set aside, across runs "
                                     "(for a person, between rounds of runs)")
    s.add_argument("action", choices=["gather"])
    s.add_argument("runs", nargs="*", help="run folders (default: this workspace)")
    s.add_argument("--json", action="store_true")
    s = add("rules", "setup", help="promote: copy a drafted language profile of the run into the kit")
    s.add_argument("action", choices=["promote"])
    s.add_argument("--force", action="store_true", help="replace a profile the kit has")
    s = add("resplit", "steps", help="approve the re-split of a module that failed (split repo)")
    s.add_argument("action", choices=["approve"])
    s = add("modules", "steps", help="split repo: go on after the first module over module_gate_lines (its "
                                         "cost and tests seen)")
    s.add_argument("action", choices=["approve"])
    s = add("wire", "steps", help="split repo, every module done: build the whole target and run every module's "
                                   "tests and mixed-build cases once more")
    s.add_argument("action", choices=["check"])
    s.add_argument("--round", type=int, default=0, help="the check after fix round N-1 (default 0: the first)")
    _measure_flags(s)
    s = add("check", "steps", help="test round: tests + difftest + kept suites + acceptance (`run`); the keys of "
                                     "its failing cases and the totals of each part (`failing`); its failing "
                                     "cases on the old code once more (`again`)")
    s.add_argument("action", choices=["run", "failing", "again"])
    s.add_argument("n", type=int)
    s.add_argument("--loop", default="testfix", help="failing: the fix loop whose round to read (testfix, the "
                                                     "default; intfix: a module's mixed build; wirefix: a split "
                                                     "repo's final check)")
    _measure_flags(s)
    s = add("fix", "steps", help="a fix loop's own steps: build the target as it is, before the loop's agent is "
                                 "sent again (`build`)")
    s.add_argument("action", choices=["build"])
    s.add_argument("phase", help="the fix loop's phase (testfix, ...)")
    add("report", "runner")
    return p


def _measure_flags(s) -> None:
    """The two ways a measure's command runs the measure itself (tak/cli/measurewait.py); neither is an agent's."""
    s.add_argument("--here", action="store_true", help=argparse.SUPPRESS)       # a job of the run
    s.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)     # the process the command started


def _on_signal(signum, _frame):
    """Stop child process groups when tak receives a signal, log the stop to stdout and stderr, then exit accordingly.
    SIGKILL cannot be caught; callers must also check whether the process remains alive."""
    stop_groups()
    msg = json.dumps({"ok": False, "stopped": stop_words(signal.Signals(signum).name)})
    try:                                    # once when both go to the same file (`> log 2>&1`)
        a, b = os.fstat(1), os.fstat(2)
        same = (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)
    except OSError:
        same = False
    for f in (sys.stdout,) if same else (sys.stdout, sys.stderr):
        try:
            print(msg, file=f, flush=True)
        except (OSError, ValueError):       # the terminal is gone (SIGHUP), or the stream is closed
            pass
    if signum == signal.SIGINT:
        raise KeyboardInterrupt
    raise SystemExit(128 + signum)


def _load(spec: str):
    """The function a command runs: `<module>:<function>` of this package."""
    mod, _, fn = spec.partition(":")
    return getattr(importlib.import_module(f"tak.cli.{mod}"), fn)


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    sigs = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
    old = {s: signal.signal(s, _on_signal) for s in sigs} if threading.current_thread() is threading.main_thread() \
        else {}
    try:
        fn = _load(a.fn)
        with runcopy.active(getattr(a, "ws", None) or getattr(a, "out", None)):     # the run's own profiles
            # a command that takes a second argument gets its workspace (ws_of): it starts by finding it
            rc = fn(a, ws_of(a)) if fn.__code__.co_argcount == 2 else fn(a)
        return rc or 0
    except (TakError, NotJson) as e:     # NotJson: a broken file of the run met outside a check; it names the file
        emit({"ok": False, "error": str(e)})
        return 2
    finally:
        for s, h in old.items():
            signal.signal(s, h)
