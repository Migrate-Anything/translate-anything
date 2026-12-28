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
    (src / "new.c").write_text("int x;\n")
    git(src, "add", "new.c")                                                # a change despite the lock
    a = next_action(ws)
    assert a["action"] == "stop" and "new.c" in a["why"] and "tak source accept" in a["fix"]
    assert main(["source", "accept", "--ws", str(out)]) == 0
    ws._state = None
    assert next_action(ws)["action"] == "job"
    assert not (src / "new.c").stat().st_mode & WRITE              # locked too now
    assert main(["source", "unlock", "--ws", str(out)]) == 0
    assert {p: stat.S_IMODE(p.stat().st_mode) for p in tracked} == before
    assert srclock.changed(ws) == []                                        # unlocked: no check


def _run(tmp_path, sub=""):
    """A locked run on a small repo (or on the folder `sub` of one) that had a file of its owner git does not track."""
    top = tmp_path / "repo"
    shutil.copytree(FIX / "tiny-c", top / sub if sub else top)
    src = top / sub if sub else top
    (src / ".gitignore").write_text("*.log\n")
    git(top, "init", "-q")
    git(top, "add", "-A")
    git(top, "commit", "-qm", "init")
    (src / "mine.txt").write_text("the owner's\n")
    out = tmp_path / "out"
    assert main(["init", str(src), "--pair", "fake-rust", "--out", str(out)]) == 0
    return top, src, Workspace(out)


def _strays(ws):
    d = ws.tak / "source_strays"
    return sorted(str(p.relative_to(d)).split("/", 1)[1] for p in d.rglob("*") if p.is_file() or p.is_symlink())


def test_new_files_are_moved_out_and_the_run_goes_on(tmp_path):
    _, src, ws = _run(tmp_path)
    (src / "units.json").write_text("{}\n")
    (src / "name with space é.txt").write_text("x\n")
    (src / "new" / "deep").mkdir(parents=True)
    (src / "new" / "deep" / "a.c").write_text("int a;\n")
    (src / "new" / "run.log").write_text("ignored\n")
    (src / "src" / "b.c").write_text("int b;\n")
    (src / "link").symlink_to("nowhere")
    assert next_action(ws)["action"] != "stop"
    assert srclock.changed(ws) == []
    assert _strays(ws) == ["link", "name with space é.txt", "new/deep/a.c", "src/b.c", "units.json"]
    assert not (src / "new" / "deep").exists() and (src / "new" / "run.log").exists()   # what git ignores stays
    assert (src / "mine.txt").read_text() == "the owner's\n"
    assert any("units.json" in str(n) for n in ws.state["notes"])


def test_a_new_file_beside_a_real_change_stays_and_the_run_stops(tmp_path):
    _, src, ws = _run(tmp_path)
    c = next((src / "src").glob("*.c"))
    c.rename(src / "src" / "renamed.c")                                     # git: one file gone, one new
    a = next_action(ws)
    assert a["action"] == "stop" and "renamed.c" in a["why"] and c.name in a["why"]
    assert (src / "src" / "renamed.c").exists() and not (ws.tak / "source_strays").exists()


def test_a_source_that_is_one_folder_of_a_repo(tmp_path):
    top, src, ws = _run(tmp_path, "pkg/lib")
    (src / "x.json").write_text("{}\n")
    assert next_action(ws)["action"] != "stop"
    assert _strays(ws) == ["x.json"] and not (src / "x.json").exists()
    (top / "other.txt").write_text("not the run's\n")                       # outside the source: not tak's to move
    a = next_action(ws)
    assert a["action"] == "stop" and "other.txt" in a["why"] and (top / "other.txt").exists()


def test_a_repo_cloned_into_the_source_is_moved_whole(tmp_path):
    _, src, ws = _run(tmp_path)
    (src / "clone").mkdir()
    git(src / "clone", "init", "-q")
    (src / "clone" / "f").write_text("f\n")
    git(src / "clone", "add", "f")
    git(src / "clone", "commit", "-qm", "c")
    assert next_action(ws)["action"] != "stop"
    assert not (src / "clone").exists() and "clone/f" in _strays(ws)
