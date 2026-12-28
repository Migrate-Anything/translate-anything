"""profiles/harnesses/mini-swe-agent/tak_mini_shell.py: the shell of an agent of mini-swe-agent. It runs in the program's
Python, so here the program's own classes are two small stand-ins; the last tests run the real program's, where it is
installed."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest
import yaml
from conftest import ROOT
from jinja2 import StrictUndefined, Template

from tak.core.util import read_json
from tak.driver.programs import harness

DIR = ROOT / "profiles" / "harnesses" / "mini-swe-agent"
SHOWN = yaml.safe_load((DIR / "agent.yaml").read_text())["model"]["observation_template"]


class Submitted(Exception):
    pass


class LocalEnvironment:
    def __init__(self, cwd="", env=None, timeout=30):
        self.config = types.SimpleNamespace(cwd=cwd, env=env or {}, timeout=timeout)

    def _check_finished(self, output):
        if output["output"].startswith("COMPLETE") and output["returncode"] == 0:
            raise Submitted


@pytest.fixture
def shell(monkeypatch):
    for name in ("minisweagent", "minisweagent.environments", "minisweagent.environments.local"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    sys.modules["minisweagent.environments.local"].LocalEnvironment = LocalEnvironment
    spec = importlib.util.spec_from_file_location("tak_mini_shell", DIR / "tak_mini_shell.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def shown(output):
    """What the agent sees of it."""
    return Template(SHOWN, undefined=StrictUndefined).render(output=output)


def prints(tmp_path, data: bytes) -> str:
    (tmp_path / "out.bin").write_bytes(data)
    return f"cat {tmp_path}/out.bin"


@pytest.mark.parametrize("data", [
    b"", b"a\nb\n", b"a\r\nb\rc", b"x" * 30_000, b"x" * 30_001, b"\xff\xfe broken \xe1\xba", "ệ€😀\r\n".encode() * 60_000,
    b"y" * 65_535 + b"\r\n" + "ệ".encode() * 40_000,             # a line's end and a character cut between two reads
])
def test_the_agent_sees_what_it_saw_with_the_whole_output_kept(shell, tmp_path, data):
    whole = subprocess.run(prints(tmp_path, data), shell=True, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                           errors="replace", check=True).stdout            # as the program's own shell reads it
    got = shell.Shell().execute({"command": prints(tmp_path, data)})
    assert shown(got) == shown({"output": whole, "returncode": 0, "exception_info": ""})
    assert (got["total_chars"], got["returncode"], got["exception_info"]) == (len(whole), 0, "")
    assert got["output"] == whole if len(whole) <= 30_000 else len(got["output"]) < 30_100


def test_the_two_ends_kept_are_the_ones_the_agent_is_shown(shell):
    from tak.phases.common import size
    assert 2 * shell.HALF == size.CUT


def test_an_exit_code_a_missing_folder_and_the_closing_command(shell, tmp_path):
    s = shell.Shell()
    r = s.execute({"command": "echo out; echo err >&2; exit 3"})
    assert (r["output"], r["returncode"], r["exception_info"]) == ("out\nerr\n", 3, "")
    r = s.execute({"command": "true"}, cwd=str(tmp_path / "none"))
    assert r["returncode"] == -1 and r["extra"]["exception_type"] == "FileNotFoundError"
    with pytest.raises(Submitted):
        s.execute({"command": "echo COMPLETE"})


def test_a_command_past_its_time_is_stopped_with_all_it_started_and_what_it_printed_is_kept(shell, tmp_path):
    t0 = time.time()
    r = shell.Shell(timeout=1).execute({"command": f"echo first; (sleep 3; touch {tmp_path}/late) & sleep 60"})
    assert time.time() - t0 < 3 and r["output"] == "first\n" and r["returncode"] == -1
    assert r["exception_info"].startswith("An error occurred while executing the command: Command ")
    assert r["exception_info"].endswith(" timed out after 1 seconds")
    time.sleep(2.5)
    assert not (tmp_path / "late").exists()


def test_the_cards_folder_is_not_on_a_commands_pythonpath(shell, monkeypatch):
    ask = {"command": 'echo "${PYTHONPATH-unset}"'}
    monkeypatch.setenv("PYTHONPATH", str(DIR))
    assert shell.Shell().execute(ask)["output"] == "unset\n"
    monkeypatch.setenv("PYTHONPATH", f"{DIR}{os.pathsep}/a{os.pathsep}/b")
    assert shell.Shell().execute(ask)["output"] == f"/a{os.pathsep}/b\n"


def test_agents_that_search_each_others_conversations_do_not_blow_them_up(shell, tmp_path):
    """Each search reads the conversations of all, its own too, and is written into one of them. With whole outputs
    the files doubled with every search."""
    said = {n: ["the word\n" * 200] for n in "ab"}

    def save(n):
        (tmp_path / f"{n}.json").write_text(json.dumps(said[n], indent=2))
    for n in said:
        save(n)
    for _ in range(20):
        for n, texts in said.items():
            texts.append(shell.Shell().execute({"command": f"grep -rn word {tmp_path}"})["output"])
            save(n)
    # 20 searches of 30,000 characters each; JSON writes a quote and a backslash as two
    assert max(p.stat().st_size for p in tmp_path.iterdir()) < 20 * 2 * 31_000


def test_a_card_puts_its_modules_first_on_pythonpath_after_the_runs_own_variables(ws, tmp_path):
    from tak.run import env
    env.book_path(ws).parent.mkdir(parents=True, exist_ok=True)
    env.book_path(ws).write_text(json.dumps({"path": [], "vars": {"PYTHONPATH": "/a/tool"}, "tools": {}}))
    out = tmp_path / "said.json"
    code = f"import json, os; json.dump(os.environ.get('PYTHONPATH'), open({str(out)!r}, 'w'))"
    text = f'[harness]\nprogram = {json.dumps(sys.executable)}\nargs = ["-c", {json.dumps(code)}, "{{prompt}}"]\n'
    mine = tmp_path / "mine"
    (mine / "lib").mkdir(parents=True)
    for more, want in (("", "/a/tool"), ('pythonpath = "lib"\n', f"{mine / 'lib'}{os.pathsep}/a/tool")):
        (mine / "harness.toml").write_text(text + more)
        c = harness.load(str(mine))
        a = harness.start(ws, c, harness.command(c, ws, prompt="p"), log=tmp_path / "a.log", run_id="r")
        assert a.proc.wait(timeout=30) == 0 and read_json(out) == want
    for wrong, says in (('pythonpath = ""\n', "is a folder of modules"), ('pythonpath = "none"\n', "no folder")):
        (mine / "harness.toml").write_text(text + wrong)
        with pytest.raises(harness.TakError, match=says):
            harness.load(str(mine))


# ---------------------------------------------------------------- the real program
MINI = shutil.which("mini")
REAL = """
import json, resource, subprocess, sys
from minisweagent.environments import get_environment
names = {"own": "local", "kit": "tak_mini_shell.Shell"}
out = {}
for cmd, limit in json.loads(sys.argv[1]):
    for who, name in names.items():
        r = get_environment({"environment_class": name, "timeout": limit}).execute({"command": cmd})
        r.pop("total_chars", None)
        out.setdefault(cmd, {})[who] = r
kit = get_environment({"environment_class": names["kit"], "timeout": 60})
before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
n = kit.execute({"command": "head -c 200000000 /dev/zero | tr '\\\\0' x"})["total_chars"]
print(json.dumps({"same": out, "total": n, "grew_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before}))
"""


@pytest.mark.skipif(not MINI, reason="mini-swe-agent is not installed")
def test_the_real_program_loads_it_and_it_answers_as_the_programs_own():
    python = Path(MINI).resolve().read_text().splitlines()[0].removeprefix("#!")
    cmds = [("echo a; exit 4", 30), ("echo a; sleep 9", 1), ("printf 'a\\r\\nb'", 30), ("no-such-command", 30)]
    r = subprocess.run([python, "-c", REAL, json.dumps(cmds)], capture_output=True, text=True, timeout=60, check=True,
                       env={**os.environ, "PYTHONPATH": str(DIR), "MSWEA_SILENT_STARTUP": "1"})
    got = json.loads(r.stdout.splitlines()[-1])
    for cmd, by in got["same"].items():
        assert by["kit"] == by["own"], cmd
    assert got["total"] == 200_000_000 and got["grew_kb"] < 50_000
