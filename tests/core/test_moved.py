"""A file of the target that was moved after a book named it is found again in the target's own history
(tak/run/moved.py): by what git calls a rename, or by its file name when one file went and one came with it."""

import subprocess

import pytest
from helpers.core import commit_all

from tak.run import moved

TEXT = "".join(f"line {i} of a file that is long enough for git to compare\n" for i in range(40))


class _Ws:
    """What moved.py reads of a workspace: its phase, and the target repo of the run."""

    def __init__(self, root, phase="testfix"):
        self.target = root / "target"
        self.target.mkdir(exist_ok=True)
        self.state = {"phase": phase}
        self.top = self


def _put(ws, files: dict) -> None:
    for f, text in files.items():
        (ws.target / f).parent.mkdir(parents=True, exist_ok=True)
        (ws.target / f).write_text(text)


def _mv(ws, old: str, new: str, text: str | None = None) -> None:
    (ws.target / new).parent.mkdir(parents=True, exist_ok=True)
    (ws.target / old).rename(ws.target / new)
    if text is not None:
        (ws.target / new).write_text(text)


@pytest.fixture
def w(tmp_path):
    ws = _Ws(tmp_path)
    _put(ws, {"a/x.txt": TEXT, "keep.txt": "stays\n"})
    commit_all(ws.target, "round 0")
    return ws


def test_a_moved_file_is_followed_by_gits_pairing(w):
    assert moved.table(w) == {} and moved.follow(w, ["a/x.txt"]) == ["a/x.txt"]
    _mv(w, "a/x.txt", "b/x.txt", TEXT.replace("line 3 ", "LINE 3 "))
    assert moved.now(w, "a/x.txt") == []                # a move that is in no commit yet is not seen
    sha = commit_all(w.target, "round 1")
    (mv,) = moved.table(w)["a/x.txt"]
    assert (mv.to, mv.by, mv.commit) == ("b/x.txt", "git", sha) and 50 <= mv.score < 100
    assert moved.now(w, "a/x.txt") == ["b/x.txt"]
    assert moved.follow(w, ["keep.txt", "a/x.txt", "nowhere.txt"]) == ["keep.txt", "b/x.txt", "nowhere.txt"]
    assert moved.followed(w, ["a/x.txt", "keep.txt"]) == [
        {"from": "a/x.txt", "to": "b/x.txt", "by": "git", "score": mv.score, "commit": sha}]


def test_a_chain_of_moves_ends_at_todays_path(w):
    _mv(w, "a/x.txt", "b/x.txt")
    commit_all(w.target, "round 1")
    _mv(w, "b/x.txt", "c/y.txt", TEXT + "one more line\n")
    sha = commit_all(w.target, "round 2")
    assert moved.now(w, "a/x.txt") == ["c/y.txt"] and moved.now(w, "b/x.txt") == ["c/y.txt"]
    (mv,) = moved.table(w)["a/x.txt"]
    assert mv.commit == sha and mv.by == "git" and mv.score < 100      # the lowest share on the way


def test_a_file_moved_back_is_where_the_book_says(w):
    _mv(w, "a/x.txt", "b/x.txt")
    commit_all(w.target, "round 1")
    _mv(w, "b/x.txt", "a/x.txt")
    commit_all(w.target, "round 2")
    assert "a/x.txt" not in moved.table(w)
    assert moved.follow(w, ["a/x.txt"]) == ["a/x.txt"] and moved.follow(w, ["b/x.txt"]) == ["a/x.txt"]
    assert moved.follow(w, ["a/x.txt", "b/x.txt"]) == ["a/x.txt", "b/x.txt"]        # the list writes it itself


def test_a_name_used_again_names_both_files(w):
    """The file moved away and a new file took its name: nothing says which of the two the book meant, so its entry
    names both, and neither is left on no book."""
    _mv(w, "a/x.txt", "b/x.txt")
    commit_all(w.target, "round 1")
    assert moved.follow(w, ["a/x.txt"]) == ["b/x.txt"]
    _put(w, {"a/x.txt": "another file with the old name\n"})
    assert moved.follow(w, ["a/x.txt"]) == ["a/x.txt", "b/x.txt"]
    commit_all(w.target, "round 2")
    assert moved.now(w, "a/x.txt") == ["b/x.txt"] and moved.follow(w, ["a/x.txt"]) == ["a/x.txt", "b/x.txt"]
    _mv(w, "a/x.txt", "d/x.txt", TEXT[::-1])            # that file moves too, written again: by its name
    commit_all(w.target, "round 3")
    assert moved.follow(w, ["keep.txt", "a/x.txt"]) == ["keep.txt", "b/x.txt", "d/x.txt"]


def test_two_files_that_change_places_are_where_the_book_says(w):
    _put(w, {"a/y.txt": TEXT[::-1]})
    commit_all(w.target, "round 1")
    one, two = (w.target / "a/x.txt").read_text(), (w.target / "a/y.txt").read_text()
    _put(w, {"a/x.txt": two, "a/y.txt": one})
    commit_all(w.target, "round 2")
    assert moved.follow(w, ["a/x.txt", "a/y.txt"]) == ["a/x.txt", "a/y.txt"]


def test_a_file_moved_and_written_again_is_paired_by_its_name(w):
    """git pairs two files when half of the text is the same. A file moved and rewritten in one round has less: it
    is the file that went and the file that came with the same name, when the commit has one of each."""
    _put(w, {"a/other.txt": "x\n" * 30})
    commit_all(w.target, "round 1")
    _mv(w, "a/x.txt", "b/x.txt", "nothing of the old text is left\n" * 20)
    _mv(w, "a/other.txt", "b/other.txt")                # git pairs this one itself: it is no part of the name rule
    sha = commit_all(w.target, "round 2")
    t = moved.table(w)
    assert t["a/x.txt"] == (moved.Move("b/x.txt", "name", None, sha),)
    assert t["a/other.txt"][0].by == "git"
    _mv(w, "b/x.txt", "c/x.txt")
    commit_all(w.target, "round 3")
    (mv,) = moved.table(w)["a/x.txt"]
    assert (mv.to, mv.by, mv.score) == ("c/x.txt", "name", None)       # a name on the way is the evidence said


def test_a_name_two_files_share_pairs_nothing(w):
    _put(w, {"e/x.txt": "the other file with that name\n" * 20})
    commit_all(w.target, "round 1")
    (w.target / "a/x.txt").unlink()
    (w.target / "e/x.txt").unlink()
    _put(w, {"b/x.txt": "a new file\n" * 20})
    commit_all(w.target, "round 2")
    assert moved.table(w) == {} and moved.follow(w, ["a/x.txt", "e/x.txt"]) == ["a/x.txt", "e/x.txt"]


def test_a_move_whose_new_file_is_gone_changes_nothing(w):
    _mv(w, "a/x.txt", "b/x.txt")
    commit_all(w.target, "round 1")
    (w.target / "b/x.txt").unlink()
    assert moved.now(w, "a/x.txt") == []                # gone from the disk
    commit_all(w.target, "round 2")
    assert "a/x.txt" not in moved.table(w) and moved.follow(w, ["a/x.txt"]) == ["a/x.txt"]


def test_a_folder_and_a_path_outside_are_left_and_a_spelling_is_read(w):
    _mv(w, "a/x.txt", "b/x.txt")
    commit_all(w.target, "round 1")
    odd = ["a/", "/abs/a/x.txt", "../a/x.txt", "", None, 7]
    assert moved.follow(w, odd) == odd
    assert moved.follow(w, ["./a/x.txt", "a//x.txt"]) == ["b/x.txt", "a//x.txt"]     # the file is said once


def test_a_moved_file_never_takes_a_path_that_is_anothers(w):
    _mv(w, "a/x.txt", "b/x.txt")
    commit_all(w.target, "round 1")
    assert moved.follow(w, ["a/x.txt"], taken=["b/x.txt"]) == ["a/x.txt"]
    assert moved.follow(w, ["a/x.txt"], taken=["./b/x.txt", "c/"]) == ["a/x.txt"]
    assert moved.follow(w, ["a/x.txt", "b/x.txt"]) == ["a/x.txt", "b/x.txt"]        # the list writes it itself


def test_a_commit_made_in_this_process_is_seen(w):
    assert moved.table(w) == {}
    _mv(w, "a/x.txt", "b/x.txt")
    commit_all(w.target, "round 1")
    assert list(moved.table(w)) == ["a/x.txt"]
    assert moved.table(w) is moved.table(w)             # kept until the history has a new commit: git is not asked


def test_the_table_is_kept_without_a_reflog_too(w):
    subprocess.run(["rm", "-rf", str(w.target / ".git" / "logs")], check=True)
    subprocess.run(["git", "config", "core.logAllRefUpdates", "false"], cwd=w.target, check=True)
    assert moved.table(w) == {}
    _mv(w, "a/x.txt", "b/x.txt")
    commit_all(w.target, "round 1")
    assert not (w.target / ".git" / "logs").exists() and list(moved.table(w)) == ["a/x.txt"]


def test_no_repo_no_commit_or_a_git_that_fails_follows_nothing(tmp_path, monkeypatch):
    ws = _Ws(tmp_path)
    _put(ws, {"a/x.txt": TEXT})
    assert moved.table(ws) == {} and moved.follow(ws, ["a/x.txt"]) == ["a/x.txt"]       # no repo
    subprocess.run(["git", "init", "-q"], cwd=ws.target, check=True)
    assert moved.table(ws) == {}                                                        # no commit
    commit_all(ws.target, "round 0")
    _mv(ws, "a/x.txt", "b/x.txt")
    commit_all(ws.target, "round 1")

    def fails(*a, **k):
        raise subprocess.TimeoutExpired("git", 30)
    monkeypatch.setattr(moved, "run_proc", fails)
    assert moved.table(ws) == {} and moved.follow(ws, ["a/x.txt"]) == ["a/x.txt"]


@pytest.mark.parametrize("phase,on", [("plan", False), ("implement", False), ("tests", False), ("testfix", True),
                                      ("integrate", True), ("modules", True), ("deliver", True), ("done", True),
                                      (None, False), ("no such phase", False)])
def test_a_path_is_followed_only_once_the_code_is_written(w, phase, on):
    """In a repo split in modules a later module may plan a new file where an earlier one left a path: until its
    own code is written, a path of its plan is no moved file."""
    _mv(w, "a/x.txt", "b/x.txt")
    commit_all(w.target, "round 1")
    w.state = {"phase": phase} if phase else {}
    assert moved.on(w) is on
    assert moved.follow(w, ["a/x.txt"]) == (["b/x.txt"] if on else ["a/x.txt"])
    assert bool(moved.followed(w, ["a/x.txt"])) is on


def test_a_state_that_cannot_be_read_follows_nothing(w):
    class Broken(_Ws):
        @property
        def state(self):
            raise ValueError("not JSON")

        @state.setter
        def state(self, v):
            pass
    b = Broken(w.target.parent)
    assert moved.on(b) is False and moved.follow(b, ["a/x.txt"]) == ["a/x.txt"]


def test_a_path_is_read_by_its_place_in_gits_answer_whatever_it_holds(w):
    """A file's name may hold a space, a tab, a line break, a letter outside ASCII, or look like a line of git's
    own answer: none of it is taken for anything but the path."""
    names = ["a/sp ace\tand tab.txt", "a/two\nlines.txt", "a/tiếng việt.txt", "a/R100", "a/D",
             "a/\x01" + "0" * 40]
    _put(w, {n: TEXT + n.encode().hex() + "\n" for n in names})
    commit_all(w.target, "round 1")
    for n in names:
        _mv(w, n, "b/" + n[2:])
    commit_all(w.target, "round 2")
    assert {n: moved.now(w, n) for n in names} == {n: ["b/" + n[2:]] for n in names}
    assert all(mv.by == "git" for n in names for mv in moved.table(w)[n])
