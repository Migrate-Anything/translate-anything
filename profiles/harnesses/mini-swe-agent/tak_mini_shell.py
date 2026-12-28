"""The shell of an agent of mini-swe-agent: the program's own (`LocalEnvironment`), but of what a command prints it
keeps only what the agent is shown, the first and the last HALF characters (agent.yaml beside this file cuts there).

The program keeps all a command printed, in its memory and in the conversation it writes to a file after every step.
Those files stand where agents search (`grep -r` over the run's folder reads the conversation of every other agent),
so each search took in the files before it whole, and the next one took in that: the files grew many times over with
every search, until a search did not end and the agent was stopped as one that stands still. With a bound on what one
command leaves, a file grows by the same little with every step, whatever the command reads.

The program finds this class by its module's name (harness.toml `pythonpath`, `environment.environment_class`). It runs
in the program's Python, not in tak's: it imports nothing of tak.

Everything else is as the program's own: the shell, the time limit, the exit code, the words of an error, the closing
command. Not covered: a command that writes much to a file of its own; the agent still finds other agents' words when
it searches the run's folder.
"""
import codecs
import io
import os
import signal
import subprocess
import threading
from pathlib import Path

from minisweagent.environments.local import LocalEnvironment

HALF = 15_000             # characters kept at each end; agent.yaml shows the agent as many
CHUNK = 65_536
KILLED_WAIT = 5           # seconds for the pipe to close once all is killed (what left the process group may hold it)


class Kept:
    """The two ends of a text that comes in parts, and its length."""

    def __init__(self):
        self.head, self.tail, self.total = "", "", 0

    def add(self, text: str) -> None:
        self.total += len(text)
        room = HALF - len(self.head)
        self.head += text[:room]
        self.tail = (self.tail + text[room:])[-HALF:]

    def text(self) -> str:
        left_out = self.total - len(self.head) - len(self.tail)
        return self.head + (f"\n[{left_out} characters left out]\n" if left_out else "") + self.tail


def _read(pipe, kept: Kept) -> None:
    """All of the pipe, decoded as the program decodes it: UTF-8, a wrong byte replaced, each line's end a \\n."""
    decode = io.IncrementalNewlineDecoder(codecs.getincrementaldecoder("utf-8")("replace"), translate=True).decode
    while part := pipe.read1(CHUNK):
        kept.add(decode(part))
    kept.add(decode(b"", final=True))


def child_env(env: dict) -> dict:
    """The environment of a command: without this folder on PYTHONPATH, which is there for the program alone."""
    here = str(Path(__file__).resolve().parent)
    env = dict(env)
    if rest := [p for p in env.pop("PYTHONPATH", "").split(os.pathsep) if p and p != here]:
        env["PYTHONPATH"] = os.pathsep.join(rest)
    return env


def run(command: str, cwd: str, env: dict, timeout: float) -> tuple[Kept, int | None]:
    """Run it in a shell; (what it printed, its exit code), None for one cut at the time limit with all it started.
    As the program's own, it waits until nothing holds the output any more, not only for the shell to end."""
    p = subprocess.Popen(command, shell=True, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         start_new_session=True)
    kept = Kept()
    reads = threading.Thread(target=_read, args=(p.stdout, kept), daemon=True)
    reads.start()
    try:
        reads.join(timeout)
        if not reads.is_alive():
            return kept, p.wait()
    except BaseException:             # the program is told to stop: the command does not outlive it
        os.killpg(p.pid, signal.SIGKILL)
        raise
    os.killpg(p.pid, signal.SIGKILL)
    reads.join(KILLED_WAIT)
    p.wait()
    return kept, None


class Shell(LocalEnvironment):
    def execute(self, action: dict, cwd: str = "", *, timeout: int | None = None) -> dict:
        command = action.get("command", "")
        limit = timeout or self.config.timeout
        kept = Kept()
        try:
            kept, code = run(command, cwd or self.config.cwd or os.getcwd(), child_env(os.environ | self.config.env), limit)
            if code is None:
                raise subprocess.TimeoutExpired(command, limit)
            output = {"output": kept.text(), "returncode": code, "exception_info": ""}
        except Exception as e:  # noqa: BLE001  (the agent is told, as the program does)
            output = {"output": kept.text(), "returncode": -1,
                      "exception_info": f"An error occurred while executing the command: {e}",
                      "extra": {"exception_type": type(e).__name__, "exception": str(e)}}
        output["total_chars"] = kept.total
        self._check_finished(output)
        return output
