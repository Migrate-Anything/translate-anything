"""tak's copy of the old code, and its build, are kept while the old side is the same and nobody wrote in the copy.

Every harness check and every test round copied the old code and ran `source_build` again. On three small repos that
was 0 to 9 seconds; on a C++ repo (a copy of 156 MB, built by `make`) it was 59 seconds of each check, also of one
that changed nothing, and of each round. The copy now stands while the old side's key (difftest.side_key, what the
kept answers stand on) is the same and every file of the copy is as the build left it.
"""

import os
import stat

from helpers.flow import write_exe
from testing.test_corpus import setup

from tak.core.util import read_json, write_json
from tak.testing.diff import difftest
from tak.testing.diff.harnesscheck import verify_harness

NO_CORPUS = {"corpus_cfg": [], "corpus_none_reason": "cases only here"}


def _counted(ws, **cfg) -> None:
    """The harness with a source build that leaves one line in a file outside the copy each time it runs."""
    setup(ws, **NO_CORPUS, **cfg)
    p = difftest.dt_dir(ws) / "config.json"
    write_json(p, {**read_json(p), "source_build": f"echo built >> {ws.root / 'builds.log'}"})


def _builds(ws) -> int:
    f = ws.root / "builds.log"
    return len(f.read_text().splitlines()) if f.exists() else 0


def _source_step(ws) -> dict:
    return ws.receipt("difftest", "build")["steps"]["source"]


def test_a_check_with_nothing_changed_does_not_copy_or_build_the_old_code_again(ws):
    _counted(ws)
    r = verify_harness(ws)
    assert r["ok"] and _builds(ws) == 1 and "kept" not in _source_step(ws)
    assert difftest.copy_mark_path(ws).is_file()
    r = verify_harness(ws)
    assert r["ok"] and _builds(ws) == 1 and _source_step(ws)["kept"] is True
    assert r["did"]["seconds"]["copy"] == 0.0 and r["did"]["seconds"]["source_build"] == 0.0


def test_a_round_runs_on_the_copy_the_harness_check_built(ws):
    _counted(ws)
    assert verify_harness(ws)["ok"]
    d = difftest.run_cases(ws, 0)
    assert d["matched"] == 5 and _builds(ws) == 1 and d["did"]["seconds"]["source_build"] == 0.0
    assert difftest.run_cases(ws, 1)["matched"] == 5 and _builds(ws) == 1


def test_a_change_of_the_old_side_makes_the_copy_again(ws):
    _counted(ws)
    twin = difftest.dt_dir(ws) / "twins" / "t" / "run.sh"
    write_exe(twin, "#!/bin/sh\necho one\n")
    assert verify_harness(ws)["ok"] and _builds(ws) == 1
    copied = difftest.dt_dir(ws) / "source_copy" / ".twins" / "t" / "run.sh"
    assert copied.read_text() == "#!/bin/sh\necho one\n"
    twin.write_text("#!/bin/sh\necho two\n")
    assert verify_harness(ws)["ok"] and _builds(ws) == 2
    assert copied.read_text() == "#!/bin/sh\necho two\n"                  # the twin of now is in the copy
    write_exe(ws.source / "tools" / "old", "#!/bin/sh\nprintf 'now:'\ncat\n")   # the old code itself
    assert verify_harness(ws)["ok"] and _builds(ws) == 3


def test_a_copy_somebody_wrote_in_is_made_again(ws):
    """An agent that tries a fix in tak's copy, a corpus input command, a fixer's rerun: what they leave in the copy
    is not what the old code is."""
    _counted(ws)
    assert verify_harness(ws)["ok"]
    old = difftest.dt_dir(ws) / "source_copy" / "tools" / "old"
    old.unlink()
    old.write_text("#!/bin/sh\necho changed in the copy\n")
    os.chmod(old, stat.S_IRWXU)
    r = verify_harness(ws)
    assert r["ok"] and _builds(ws) == 2 and old.read_text() == (ws.source / "tools" / "old").read_text()
    (difftest.dt_dir(ws) / "source_copy" / "left_behind.txt").write_text("a file a run left\n")
    assert verify_harness(ws)["ok"] and _builds(ws) == 3
    assert not (difftest.dt_dir(ws) / "source_copy" / "left_behind.txt").exists()


def test_an_old_program_that_writes_beside_itself_gets_a_new_copy_each_time(ws):
    """What this does not speed up, on the safe side: the copy is no longer as its build left it."""
    _counted(ws)
    write_exe(ws.source / "tools" / "old", "#!/bin/sh\n: > \"$(dirname \"$0\")/cache\"\nprintf 'in:'\ncat\n")
    assert verify_harness(ws)["ok"] and _builds(ws) == 1
    assert verify_harness(ws)["ok"] and _builds(ws) == 2


def test_a_program_gone_from_the_copy_or_answers_forgotten_make_the_copy_again(ws):
    _counted(ws)
    assert verify_harness(ws)["ok"]
    (difftest.dt_dir(ws) / "source_copy" / "tools" / "old").unlink()
    assert verify_harness(ws)["ok"] and _builds(ws) == 2
    difftest.forget_kept(ws)                                  # a program left the copy under a check (CopyGone)
    assert not difftest.copy_mark_path(ws).exists()
    assert verify_harness(ws)["ok"] and _builds(ws) == 3


def test_a_source_build_that_failed_is_run_again(ws):
    setup(ws, **NO_CORPUS)
    p = difftest.dt_dir(ws) / "config.json"
    write_json(p, {**read_json(p), "source_build": f"echo built >> {ws.root / 'builds.log'}; exit 3"})
    assert not difftest.build(ws)["ok"] and not difftest.copy_mark_path(ws).exists()
    assert not difftest.build(ws)["ok"] and _builds(ws) == 2


def test_a_copy_without_one_of_its_programs_is_not_kept(ws):
    setup(ws, **NO_CORPUS)
    p = difftest.dt_dir(ws) / "config.json"
    cfg = read_json(p)
    write_json(p, {**cfg, "source_build": f"echo built >> {ws.root / 'builds.log'}",
                   "programs": {**cfg["programs"], "q": {"source": "tools/none", "target": "bin/new"}}})
    assert not difftest.build(ws)["ok"] and not difftest.copy_mark_path(ws).exists()
    assert not difftest.build(ws)["ok"] and _builds(ws) == 2


def test_the_mark_of_the_copy_is_taks_file(ws):
    from tak.core import owned
    _counted(ws)
    assert verify_harness(ws)["ok"]
    assert difftest.copy_mark_path(ws) not in difftest.glue_files(ws)[0]
    assert any("difftest/source_copy.key".startswith(x) for x in owned.PROTECTED)


def test_the_copy_of_a_cloned_run_is_built_again_in_its_own_place(ws, tmp_path):
    """A source build may write the copy's own path into what it makes (a wrapper script that starts the program):
    kept as it is in a clone, it would run the files of the run it was cloned from."""
    from tak.cli.workspaces import clone_workspace
    setup(ws, **NO_CORPUS)
    p = difftest.dt_dir(ws) / "config.json"            # no path of the run in the config: the clone's key is the same
    write_json(p, {**read_json(p), "source_build": "echo built >> ../../../builds.log"})
    assert verify_harness(ws)["ok"] and _builds(ws) == 1
    c = clone_workspace(ws, tmp_path / "clone")
    assert difftest.copy_mark_path(c).is_file() and _builds(c) == 1          # the files came with it
    assert verify_harness(c)["ok"] and _builds(c) == 2 and "kept" not in _source_step(c)
    assert verify_harness(c)["ok"] and _builds(c) == 2
    assert verify_harness(ws)["ok"] and _builds(ws) == 1                     # the run it came from: untouched
