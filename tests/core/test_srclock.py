"""The source repo is locked by the file system, and `tak next` stops if it changes anyway."""

import os
import shutil
import stat
import subprocess

from conftest import FIX

from tak.cli import main
from tak.core.git import WRITE
from tak.phases.machine import next_action
from tak.run import srclock
from tak.run.ws import Workspace


def git(d, *a):
    subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True,
                   capture_output=True)


def test_lock_check_unlock(tmp_path):
    src = tmp_path / "tiny-c"
    shutil.copytree(FIX / "tiny-c", src)
    (src / "untracked.txt").write_text("not git's\n")
    (src / ".gitignore").write_text("untracked.txt\n__pycache__/\n")
    git(src, "init", "-q")
    git(src, "add", "-A")
    git(src, "commit", "-qm", "init")
    os.chmod(src / "Makefile", 0o640) if (src / "Makefile").exists() else None
    tracked = [p for p in src.rglob("*") if p.is_file() and ".git" not in p.parts and p.name != "untracked.txt"]
    before = {p: stat.S_IMODE(p.stat().st_mode) for p in tracked}
    out = tmp_path / "out"
    assert main(["init", str(src), "--pair", "fake-rust", "--out", str(out)]) == 0
    ws = Workspace(out)
    assert all(not p.stat().st_mode & WRITE for p in tracked)
    assert (src / "untracked.txt").stat().st_mode & stat.S_IWUSR          # not tracked: left alone
    (src / "src" / "__pycache__").mkdir()                                   # directories stay writable
    assert srclock.changed(ws) == []
    (src / "new.c").write_text("int x;\n")                                  # a change despite the lock
    a = next_action(ws)
    assert a["action"] == "stop" and "new.c" in a["why"] and "tak source accept" in a["fix"]
    assert main(["source", "accept", "--ws", str(out)]) == 0
    ws._state = None
    assert next_action(ws)["action"] == "job"
    assert not (src / "new.c").stat().st_mode & WRITE              # locked too now
    assert main(["source", "unlock", "--ws", str(out)]) == 0
    assert {p: stat.S_IMODE(p.stat().st_mode) for p in tracked} == before
    assert srclock.changed(ws) == []                                        # unlocked: no check
