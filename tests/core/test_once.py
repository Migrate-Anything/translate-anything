"""The cache of the target profiles' build steps (profiles/targets/java/runner/tak_once.py): a step runs again only
when what it reads changed, a failure is never kept, and a test round can always ask for a fresh build."""

import json
import os
import subprocess
import sys
from pathlib import Path

ONCE = Path(__file__).resolve().parents[2] / "profiles" / "targets" / "java" / "runner" / "tak_once.py"

# a compiler: joins the listed files into <out>/all.txt, counts its runs, fails on a file that says BAD
CC = """import sys, pathlib
out, lst = pathlib.Path(sys.argv[1]), sys.argv[2]
with open("runs", "a") as f: f.write("x")
text = "".join(pathlib.Path(x.strip()).read_text() for x in open(lst) if x.strip())
if "BAD" in text:
    sys.exit(f"error: {lst} has BAD in it")
if "SLOW" in text:
    pathlib.Path("a.src").write_text("changed while it built")
(out / "all.txt").write_text(text)
"""


def _tree(tmp_path: Path) -> Path:
    (tmp_path / "cc.py").write_text(CC)
    (tmp_path / "a.src").write_text("a\n")
    (tmp_path / "b.src").write_text("b\n")
    (tmp_path / "list.txt").write_text("a.src\nb.src\n")
    return tmp_path


def _once(d: Path, *extra: str, env: dict | None = None, out: str = "build/main") -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ONCE), "--out", out, "--files", "list.txt", *extra, "--",
                           sys.executable, "cc.py", "@out@", "list.txt"], cwd=d, capture_output=True, text=True,
                          env={**os.environ, **(env or {})}, check=False)


def _runs(d: Path) -> int:
    return len((d / "runs").read_text()) if (d / "runs").exists() else 0


def test_a_step_runs_again_only_when_a_listed_file_changes(tmp_path):
    d = _tree(tmp_path)
    assert _once(d).returncode == 0 and _runs(d) == 1
    assert (d / "build/main/all.txt").read_text() == "a\nb\n"
    r = _once(d)
    assert r.returncode == 0 and r.stdout == r.stderr == "" and _runs(d) == 1        # a hit: nothing ran
    (d / "a.src").write_text("a\n")                                                  # the same text again
    assert _once(d).returncode == 0 and _runs(d) == 1
    (d / "a.src").write_text("a2\n")
    assert _once(d).returncode == 0 and _runs(d) == 2
    assert (d / "build/main/all.txt").read_text() == "a2\nb\n"
    (d / "list.txt").write_text("a.src\n")                                           # a file left out
    assert _once(d).returncode == 0 and _runs(d) == 3
    log = [json.loads(x) for x in (d / "build/once.jsonl").read_text().splitlines()]
    assert [x["hit"] for x in log] == [False, True, True, False, False]


def test_a_flag_a_variable_or_a_tool_that_changes_is_a_miss(tmp_path):
    d = _tree(tmp_path)
    assert _once(d, "--env", "TAK_X", env={"TAK_X": "1"}).returncode == 0 and _runs(d) == 1
    assert _once(d, "--env", "TAK_X", env={"TAK_X": "1"}).returncode == 0 and _runs(d) == 1
    assert _once(d, "--env", "TAK_X", env={"TAK_X": "2"}).returncode == 0 and _runs(d) == 2
    tool = d / "tool"
    tool.write_text("v1")
    assert _once(d, "--tool", str(tool)).returncode == 0 and _runs(d) == 3
    assert _once(d, "--tool", str(tool)).returncode == 0 and _runs(d) == 3
    tool.write_text("version 2")
    assert _once(d, "--tool", str(tool)).returncode == 0 and _runs(d) == 4


def test_a_failed_build_is_never_kept_and_says_its_errors_each_time(tmp_path):
    d = _tree(tmp_path)
    assert _once(d).returncode == 0
    (d / "b.src").write_text("BAD\n")
    for n in (2, 3):
        r = _once(d)
        assert r.returncode != 0 and "has BAD in it" in r.stderr and _runs(d) == n
        assert not (d / "build/main").exists()                  # the old build is not left to pass for this one
    (d / "b.src").write_text("b\n")
    assert _once(d).returncode == 0 and _runs(d) == 4
    assert not [p for p in (d / "build").iterdir() if p.name.startswith(".")]          # no folder left behind


def test_an_input_changed_while_it_built_leaves_no_key(tmp_path):
    d = _tree(tmp_path)
    (d / "b.src").write_text("SLOW\n")                          # the compiler rewrites a.src as it runs
    assert _once(d).returncode == 0 and (d / "build/main/all.txt").exists()
    assert not (d / "build/main/.tak-once").exists()
    assert _once(d).returncode == 0 and _runs(d) == 2


def test_a_test_round_or_tak_once_off_always_builds(tmp_path):
    d = _tree(tmp_path)
    assert _once(d).returncode == 0
    assert _once(d, env={"TAK_FRESH": "1"}).returncode == 0 and _runs(d) == 2
    assert _once(d, env={"TAK_ONCE": "off"}).returncode == 0 and _runs(d) == 3
    assert _once(d).returncode == 0 and _runs(d) == 3           # the last fresh build serves the next call


def test_an_empty_list_is_an_empty_build_when_allowed(tmp_path):
    d = _tree(tmp_path)
    (d / "list.txt").write_text("")
    assert _once(d, "--empty-ok").returncode == 0 and _runs(d) == 0
    assert (d / "build/main").is_dir() and not (d / "build/main/all.txt").exists()
    assert _once(d, "--empty-ok").returncode == 0 and _runs(d) == 0


def test_a_build_killed_halfway_leaves_the_last_good_one_and_is_swept(tmp_path):
    d = _tree(tmp_path)
    assert _once(d).returncode == 0
    dead = d / "build" / ".main.tmp.999999999"                  # a pid no process has
    dead.mkdir()
    (dead / "half").write_text("")
    assert _once(d).returncode == 0 and _runs(d) == 1 and not dead.exists()
    assert (d / "build/main/all.txt").read_text() == "a\nb\n"


def test_no_command_is_an_error(tmp_path):
    r = subprocess.run([sys.executable, str(ONCE), "--out", "x"], cwd=tmp_path, capture_output=True, text=True,
                       check=False)
    assert r.returncode == 2 and "no command" in r.stderr


# ---------------------------------------------------------------- the list on stdin
def _piped(d: Path, names: str = "a.src\nb.src\n", env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ONCE), "--out", "build/main", "--files", "-", "--empty-ok", "--",
                           sys.executable, "cc.py", "@out@", "@list@"], cwd=d, input=names, capture_output=True,
                          text=True, env={**os.environ, **(env or {})}, check=False)


def test_a_list_given_on_stdin_is_the_key_and_the_command_gets_it_as_a_file(tmp_path):
    d = _tree(tmp_path)
    (d / "list.txt").unlink()                                   # no list file in the tree at all
    assert _piped(d).returncode == 0 and _runs(d) == 1
    assert (d / "build/main/all.txt").read_text() == "a\nb\n"   # the compiler read the list file it was given
    assert _piped(d).returncode == 0 and _runs(d) == 1          # the same names, the same contents: a hit
    assert _piped(d, "a.src\n").returncode == 0 and _runs(d) == 2 and (d / "build/main/all.txt").read_text() == "a\n"
    (d / "a.src").write_text("a2\n")
    assert _piped(d, "a.src\n").returncode == 0 and _runs(d) == 3
    assert _piped(d, "").returncode == 0 and _runs(d) == 3      # --empty-ok: an empty build, the command not run
    assert not [p.name for p in (d / "build").iterdir() if p.name.startswith(".")]     # the list file is gone


# ---------------------------------------------------------------- a call beside others (TAK_SLOT)
def _snap(d: Path) -> dict:
    return {str(p.relative_to(d)): (p.stat().st_ino, p.stat().st_mtime_ns, p.stat().st_size)
            for p in sorted(d.rglob("*")) if not p.name.startswith("once.")}


def test_beside_others_a_hit_is_a_hit_and_touches_nothing(tmp_path):
    d = _tree(tmp_path)
    assert _piped(d).returncode == 0
    before = _snap(d / "build")
    r = _piped(d, env={"TAK_SLOT": "2"})
    assert r.returncode == 0 and r.stdout == r.stderr == "" and _runs(d) == 1
    assert _snap(d / "build") == before
    assert [json.loads(x)["hit"] for x in (d / "build/once.2.jsonl").read_text().splitlines()] == [True]
    assert len((d / "build/once.jsonl").read_text().splitlines()) == 1         # its own log, not the shared one


def test_beside_others_a_step_that_would_build_builds_nothing_and_says_so(tmp_path):
    """Other calls read the built folder at that moment: a new build put in its place, or a failed one that removes
    it, would take the files from under them."""
    d = _tree(tmp_path)
    slot = {"TAK_SLOT": "1"}
    r = _piped(d, env=slot)                                     # never built
    assert r.returncode == 75 and "beside others" in r.stderr and _runs(d) == 0 and not (d / "build/main").exists()
    assert _piped(d).returncode == 0 and _runs(d) == 1          # alone: built
    dead = d / "build" / ".main.tmp.999999999"                  # a folder that looks left behind: not this call's to judge
    dead.mkdir()
    before = _snap(d / "build")
    (d / "a.src").write_text("a2\n")                            # the program changed
    assert _piped(d, env=slot).returncode == 75
    (d / "a.src").write_text("BAD\n")                           # it does not build
    assert _piped(d, env=slot).returncode == 75
    (d / "a.src").write_text("a\n")
    assert _piped(d, env={**slot, "TAK_FRESH": "1"}).returncode == 75      # a fresh build is a build
    assert _runs(d) == 1 and _snap(d / "build") == before       # the compiler never ran, nothing moved or went
    assert (d / "build/main/all.txt").read_text() == "a\nb\n"
    assert _piped(d, env={"TAK_SLOT": ""}).returncode == 0 and _runs(d) == 1 and not dead.exists()   # empty: alone


def test_many_hits_at_once_leave_the_build_as_it_is(tmp_path):
    d = _tree(tmp_path)
    assert _piped(d).returncode == 0
    before = _snap(d / "build")
    cmd = [sys.executable, str(ONCE), "--out", "build/main", "--files", "-", "--", sys.executable, "cc.py", "@out@",
           "@list@"]
    ps = [subprocess.Popen(cmd, cwd=d, stdin=subprocess.PIPE, text=True, env={**os.environ, "TAK_SLOT": str(i)})
          for i in range(1, 9)]
    for p in ps:
        p.communicate("a.src\nb.src\n")
    assert [p.returncode for p in ps] == [0] * 8 and _runs(d) == 1 and _snap(d / "build") == before
