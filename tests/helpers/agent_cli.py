"""A stand-in for an agent program, started by the fake cards of tests/conftest.py (`fake`, `fake-stdin`): it does no
work. It notes how it was started (its arguments, what came on stdin, its folder, some of its environment, whether it
leads a session) in the file $AGENT_REC, prints $AGENT_SAY, and ends with the exit code $AGENT_EXIT. With
$AGENT_LEAVE it first starts a command that outlives it, in a session of its own, and notes its pid: what an agent's
`nohup ... &` leaves behind.

For the agents of a swarm (tak/driver/swarm.py) it plays one agent of a unit, the unit being its log's name
($TAK_AGENT_LOG, `<unit>.jsonl`):
- $AGENT_TRACE: a file it adds a line to when it starts and when it ends (`{"unit", "at", "event"}`; the start
  holds its arguments, `argv`; the end holds
  the exit code and the last output of the plan's `run` command, `run_exit` and `run_out`), and with the pid of what
  it leaves (`"event": "left"`);
- $AGENT_PLAN: a JSON file, unit (or "*") -> what it does, or a list of those, one per start of that unit (the last
  one for the starts after): `first` (text it prints at once), `sleep` (seconds it stays silent), `ticks` (lines it
  prints, one each 0.1 s, before it ends), `err_ticks` (the same, among its errors), `out` (text it prints last),
  `exit` (its exit code), `leave` (a command that outlives it, as above), `write` (path relative to the folder it starts in -> the text it writes there, null:
  the file goes), `run` (a shell command it runs in that folder).
  Asked the one short question (`--probe`), it answers it: what the plan's "--probe" prints (`out`), else as
  `claude -p` answers it.

It reads no test helper and no part of tak: the card gives it one command line, as a real program would get.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

NOTED = ("TMPDIR", "TAK_DRIVER_RUN", "TAK_AGENT_LOG", "TAK_DRIVER_LOG", "FAKE_CARD_VAR", "ANTHROPIC_DEFAULT_HAIKU_MODEL",
         "TAK_PLUGIN_ROOT", "FAKE_SMALL_MODEL", "FAKE_WINDOW", "FAKE_ONE_MODEL")


def trace(unit: str, event: str, **extra) -> int:
    """Add a line to $AGENT_TRACE; the starts of this unit before this one."""
    path = os.environ.get("AGENT_TRACE")
    if not path:
        return 0
    before = 0
    if os.path.exists(path):
        with open(path) as fh:
            lines = [json.loads(x) for x in fh if x.strip()]
        before = sum(1 for d in lines if d["unit"] == unit and d["event"] == "start")
    with open(path, "a") as fh:
        fh.write(json.dumps({"unit": unit, "at": time.time(), "event": event, **extra}) + "\n")
    return before


def plan(unit: str, nth: int) -> dict:
    path = os.environ.get("AGENT_PLAN")
    if not path:
        return {}
    with open(path) as fh:
        p = json.load(fh)
    got = p.get(unit, p.get("*", {}))
    return (got[min(nth, len(got) - 1)] if got else {}) if isinstance(got, list) else got


def leave() -> int:
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"], start_new_session=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid


def swarm_agent(unit: str) -> int:
    todo = plan(unit, trace(unit, "start", argv=sys.argv[1:]))
    if todo.get("leave"):
        trace(unit, "left", pid=leave())
    if todo.get("first"):
        print(todo["first"], flush=True)
    for rel, text in (todo.get("write") or {}).items():
        if text is None:
            os.remove(rel)
        else:
            with open(rel, "w") as fh:
                fh.write(text)
    ran = {}
    if todo.get("run"):
        # what the command printed is kept for the trace (a test that fails can then say why its agent's `tak`
        # calls did nothing); in a file, not a pipe: a child the command leaves behind would hold a pipe open
        with tempfile.TemporaryFile("w+") as out:
            rc = subprocess.run(todo["run"], shell=True, check=False, stdout=out, stderr=out).returncode
            out.seek(0)
            ran = {"run_exit": rc, "run_out": out.read()[-2000:]}
    time.sleep(float(todo.get("sleep") or 0))
    for i in range(int(todo.get("ticks") or 0)):
        print(json.dumps({"type": "tick", "n": i}), flush=True)
        time.sleep(0.1)
    for i in range(int(todo.get("err_ticks") or 0)):
        print(f"asked again {i}", file=sys.stderr, flush=True)
        time.sleep(0.1)
    if todo.get("out"):
        print(todo["out"], flush=True)
    trace(unit, "end", **ran)
    return int(todo.get("exit") or 0)


def main() -> int:
    if os.environ.get("AGENT_TRACE") or os.environ.get("AGENT_PLAN"):
        if sys.argv[1:2] == ["--probe"]:          # the one short question: answered as `claude -p` answers it,
            with open(os.environ.get("AGENT_PLAN") or os.devnull) as fh:          # or as the plan's "--probe" says
                said = (json.loads(fh.read() or "{}").get("--probe") or {}).get("out")
            print(said or json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "ok"}))
            return 0
        return swarm_agent(os.path.basename(os.environ.get("TAK_AGENT_LOG", "")).removesuffix(".jsonl"))
    rec = {"argv": sys.argv[1:], "stdin": sys.stdin.read(), "cwd": os.getcwd(),
           "env": {k: os.environ.get(k) for k in NOTED}, "path": os.environ.get("PATH", "").split(os.pathsep),
           "tak": shutil.which("tak"),
           "own_session": os.getsid(0) == os.getpid()}
    if os.environ.get("AGENT_GIT"):           # the repo git finds from these folders (relative to its own), or None
        import subprocess
        rec["repos"] = {d: subprocess.run(["git", "-C", d, "rev-parse", "--show-toplevel"], capture_output=True,
                                          text=True, check=False).stdout.strip() or None
                        for d in os.environ["AGENT_GIT"].split(os.pathsep)}
    if os.environ.get("AGENT_LEAVE"):
        rec["left"] = leave()
    if os.environ.get("AGENT_REC"):
        with open(os.environ["AGENT_REC"], "w") as fh:
            json.dump(rec, fh)
    if os.environ.get("AGENT_SAY"):
        print(os.environ["AGENT_SAY"], flush=True)
    return int(os.environ.get("AGENT_EXIT") or 0)


if __name__ == "__main__":
    sys.exit(main())
