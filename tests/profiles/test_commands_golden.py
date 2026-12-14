"""The test and list commands of every target profile, as written (before {target_dir} is filled). A change to how a
target builds its tests (the cache of tak_once.py, a flag) shows here as a diff of the targets it touched, and the
others are seen not to move. Regenerate with TAK_GOLDEN=1 after a deliberate change."""
import json
import os

import tomllib
from conftest import ROOT

GOLDEN = ROOT / "tests" / "golden" / "test_commands.json"
TARGETS = ROOT / "profiles" / "targets"


def commands(root=TARGETS) -> dict:
    out = {}
    for f in sorted(root.glob("*/target.toml")):
        t = tomllib.loads(f.read_text())["target"]
        tl = t.get("test_list") or {}
        out[f.parent.name] = {"test": t.get("test", ""), "test_build": t.get("test_build", ""),
                              "test_list.cmd": tl.get("cmd", ""), "test_list.targets": tl.get("targets", "")}
    return out


def test_the_test_commands_of_every_target_are_the_golden_ones():
    got = commands()
    if os.environ.get("TAK_GOLDEN"):
        GOLDEN.write_text(json.dumps(got, indent=1, sort_keys=True) + "\n")
    want = json.loads(GOLDEN.read_text())
    assert sorted(got) == sorted(want)
    assert [t for t in got if got[t] != want[t]] == []


def test_only_the_targets_measured_for_it_let_their_lists_run_side_by_side():
    """A list command that names $TAK_SLOT is run beside other lists (tak/testing/translated/testmap.py). The three JVM targets
    do: a list of theirs takes seconds (a compiler started on the test file). The others' takes a second or their
    tool keeps its own lock, and their commands must not move."""
    got = commands()
    assert sorted(t for t in got if "TAK_SLOT" in got[t]["test_list.cmd"]) == ["java", "kotlin", "scala"]
    assert not [t for t in got if "TAK_SLOT" in got[t]["test"] + got[t]["test_build"] + got[t]["test_list.targets"]]


def test_the_test_and_the_list_of_a_target_build_the_program_by_one_step():
    """The step that compiles the program (runner/tak_once.py) is the same text in the test and the list command:
    its key is made of that text, and two texts would compile the whole program again at every change from a list
    to a fixer's check and back."""
    got = commands()
    for t in ("java", "kotlin", "scala"):
        steps = [[x for x in got[t][k].split(" && ") if "--out .tak-test/main" in x] for k in ("test", "test_list.cmd")]
        assert len(steps[0]) == 1 and steps[0] == steps[1], t
        assert "--files -" in steps[0][0] and "@list@" in steps[0][0] and "main.txt" not in got[t]["test_list.cmd"]
