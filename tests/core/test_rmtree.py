"""Remove tool-created read-only directories by restoring owner permissions within the tree."""
import os
import stat

import pytest

from tak.core import proc
from tak.core.util import rmtree


def _read_only_tree(root):
    """As Go leaves its module cache: folders r-x, files r--."""
    mod = root / "modcache" / "github.com" / "x" / "match@v1.1.1"
    mod.mkdir(parents=True)
    (mod / "match.go").write_text("package match\n")
    for p in [mod / "match.go", *sorted({mod, *mod.parents} - {*root.parents, root}, key=lambda x: -len(x.parts))]:
        p.chmod(stat.S_IRUSR | (stat.S_IXUSR if p.is_dir() else 0))
    return root / "modcache"


@pytest.mark.skipif(os.geteuid() == 0, reason="root deletes read-only files anyway")
def test_a_read_only_tree_is_removed(tmp_path):
    tree = _read_only_tree(tmp_path / "env")
    rmtree(tmp_path / "env")
    assert not tree.exists() and not (tmp_path / "env").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root deletes read-only files anyway")
def test_nothing_outside_the_tree_changes(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("x")
    outside.chmod(stat.S_IRUSR | stat.S_IXUSR)
    env = tmp_path / "env"
    _read_only_tree(env)
    (env / "link").symlink_to(outside, target_is_directory=True)
    try:
        rmtree(env)
        assert not env.exists()
        assert (outside / "keep.txt").read_text() == "x"
        assert stat.S_IMODE(outside.stat().st_mode) == stat.S_IRUSR | stat.S_IXUSR
    finally:
        outside.chmod(stat.S_IRWXU)


def test_missing_raises_unless_ignored(tmp_path):
    with pytest.raises(FileNotFoundError):
        rmtree(tmp_path / "none")
    rmtree(tmp_path / "none", ignore_errors=True)


def _server(cwd, trap=""):
    """A build that leaves a server running in its folder on purpose (as sbt 2 does), the way tak runs a build:
    run_proc, its group not reaped. The server's pid."""
    from tak.core.util import run_proc
    cwd.mkdir(parents=True, exist_ok=True)
    r = run_proc(f"{trap} sleep 300 >/dev/null 2>&1 </dev/null & echo $!", cwd=cwd, shell=True, timeout=30)
    return int(r.stdout.strip())


def _alive(pid):
    return proc.alive(pid)


@pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="the processes are found through /proc")
def test_a_server_a_build_left_in_the_folder_is_stopped(tmp_path):
    """Stop kit-started processes in a directory before removing it, escalating past SIGTERM without touching other directories."""
    from tak.core.util import stop_inside
    copy, other = tmp_path / "source_copy", tmp_path / "other"
    pids = [_server(copy), _server(copy / "sub", "trap '' TERM;"), _server(other)]
    try:
        assert all(_alive(p) for p in pids)
        rmtree(copy)
        assert not copy.exists()
        assert not _alive(pids[0]) and not _alive(pids[1])
        assert _alive(pids[2])
        assert stop_inside(tmp_path / "nothing_here") == []
    finally:
        for p in pids:
            try:
                os.kill(p, 9)
            except OSError:
                pass


@pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="the processes are found through /proc")
def test_this_process_and_its_parents_are_never_stopped(tmp_path, monkeypatch):
    from tak.core.util import stop_inside
    monkeypatch.chdir(tmp_path)
    assert os.getpid() not in stop_inside(tmp_path)


@pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="the processes are found through /proc")
def test_a_process_the_kit_did_not_start_is_left_alone(tmp_path):
    """A person's own shell open in the folder (no TAK_PLUGIN_ROOT in its environment) is not stopped."""
    import subprocess

    from tak.core.util import KIT_MARK, stop_inside
    env = {k: v for k, v in os.environ.items() if k != KIT_MARK}
    p = subprocess.Popen(["sleep", "300"], cwd=tmp_path, env=env, start_new_session=True)
    try:
        assert stop_inside(tmp_path) == [] and p.poll() is None
    finally:
        p.kill()
        p.wait()
