"""`tak own` reads each path as a path of the target, the way `tak who` reads it, and `--drop` takes back
an entry that was never written."""

import json

import pytest
from helpers.acceptance import plan_calc
from helpers.core import target_as
from helpers.flow import FILES, tak, write

from tak.core.util import read_json, write_json
from tak.phases.build.verify import file_problems
from tak.source import moduletree

REFUSED = 2                     # a TakError: the command says why and writes nothing
NEW = "calc/src/extra.rs"


def book(ws, unit="CLI"):
    return read_json(ws.tak / "owners" / f"{unit}.json", default={"files": []})["files"]


def own(ws, capsys, *files, unit="CLI", drop=False):
    capsys.readouterr()
    rc = tak("own", unit, *files, *(["--drop"] if drop else []), "--ws", str(ws.root))
    return rc, json.loads(capsys.readouterr().out)


def who(ws, capsys, f):
    capsys.readouterr()
    assert tak("who", f, "--ws", str(ws.root)) == 0
    return json.loads(capsys.readouterr().out)[f]


def test_own_reads_a_path_given_from_the_workspace_folder(ws, capsys):
    """The agent stands in the workspace's folder and names a file it has not written yet as `target/<file>`: the
    book gets the file's path in the target, the answer says so last, and the unit's check finds the file."""
    plan_calc(ws)
    rc, got = own(ws, capsys, f"target/{NEW}")
    assert rc == 0 and got["files"] == [NEW] and got["read_as"] == {f"target/{NEW}": NEW}
    assert list(got)[-1] == "read_as"                               # an agent reads the answer with `| tail -3`
    assert read_json(ws.tak / "owners" / "CLI.json") == {"unit": "CLI", "files": [NEW]}
    assert who(ws, capsys, f"target/{NEW}") == "CLI" and who(ws, capsys, NEW) == "CLI"
    rc, got = own(ws, capsys, "calc/src/more.rs", f"target/{NEW}")  # a plain path: nothing to say; the same file once
    assert rc == 0 and got["files"] == [NEW, "calc/src/more.rs"] and got["read_as"] == {f"target/{NEW}": NEW}
    rc, got = own(ws, capsys, "calc/src/more.rs")
    assert rc == 0 and "read_as" not in got
    write(ws, NEW, "pub fn e() {}\n")
    write(ws, "calc/src/more.rs", "pub fn m() {}\n")
    assert file_problems(ws, book(ws), allow_stubs=False) == []


def test_a_build_folder_of_that_name_changes_nothing(ws, capsys):
    """The target's build tool writes into `target/target/`: that folder holds no file of the product, so the path
    is still one given from the workspace's folder, whatever the agent's .gitignore says. Asking writes nothing."""
    plan_calc(ws)
    write(ws, "target/debug/build.out", "bin")
    write(ws, ".gitignore", "*.tmp\n")                              # the agent's own: no line for the build folder
    exclude = ws.target / ".git" / "info" / "exclude"
    exclude.write_text("# not tak's lines\n")
    assert who(ws, capsys, f"target/{NEW}") is None
    rc, got = own(ws, capsys, f"target/{NEW}")
    assert rc == 0 and got["files"] == [NEW]
    assert exclude.read_text() == "# not tak's lines\n"
    # a path that is there under the build folder is that path
    assert own(ws, capsys, "target/debug/build.out")[1]["files"] == [NEW, "target/debug/build.out"]


def test_a_product_folder_of_that_name_keeps_the_path_as_given(ws, capsys, monkeypatch):
    """A target that builds elsewhere and has code in a folder named as the workspace's target folder: a new file
    under it is that file. A file that is there under the shorter path is still read as that one."""
    plan_calc(ws)
    target_as(monkeypatch, out_dir="out", gitignore=["/out"])
    for f in (".gitignore", ".git/info/exclude"):                        # as `tak init` writes them for that target
        (ws.target / f).write_text("/out\n")
    write(ws, "target/gen/a.rs", "pub fn a() {}\n")
    rc, got = own(ws, capsys, "target/gen/b.rs")
    assert rc == 0 and got["files"] == ["target/gen/b.rs"] and "read_as" not in got
    assert who(ws, capsys, f"target/{FILES['CLI'][0]}") == "CLI"


def test_a_stale_entry_of_an_old_book_makes_no_product_folder(ws, capsys):
    """A book written before paths were read holds `target/<file>` as typed. That entry names no file: it does not
    make `target/` a folder of the product, and `--drop` takes it back as the book holds it."""
    plan_calc(ws)
    write_json(ws.tak / "owners" / "CLI.json", {"unit": "CLI", "files": [f"target/{NEW}"]})
    (ws.target / "target").mkdir()
    assert file_problems(ws, book(ws), allow_stubs=False) == [f"[files] missing file target/{NEW}"]
    rc, got = own(ws, capsys, f"target/{NEW}")
    assert rc == 0 and got["files"] == [NEW, f"target/{NEW}"]
    write(ws, NEW, "pub fn e() {}\n")
    rc, got = own(ws, capsys, f"target/{NEW}", drop=True)
    assert rc == 0 and got["dropped"] == [f"target/{NEW}"] and got["files"] == [NEW] == book(ws)
    assert file_problems(ws, book(ws), allow_stubs=False) == []


def test_own_checks_the_file_not_the_string(ws, capsys):
    plan_calc(ws)
    r = str(ws.root)
    assert own(ws, capsys, f"target/{FILES['CLI'][0]}", unit="Lexer")[0] == REFUSED     # CLI's file, by its plan
    assert own(ws, capsys, f"target/{NEW}")[0] == 0
    rc, got = own(ws, capsys, f"target/{NEW}", unit="Lexer")                           # CLI's file, by the book
    assert rc == REFUSED and "already owned" in got["error"] and book(ws, "Lexer") == []
    assert own(ws, capsys, str(ws.target / "calc/src/abs.rs"))[1]["files"] == ["calc/src/abs.rs", NEW]
    for bad in ("../outside.rs", str(ws.root / "elsewhere.rs"), "calc/../../x.rs", "."):
        assert tak("own", "CLI", bad, "--ws", r) == REFUSED
    assert tak("own", "Nobody", "calc/src/n.rs", "--ws", r) == REFUSED
    assert book(ws) == ["calc/src/abs.rs", NEW]
    # a folder keeps its last `/` (the books tell a folder from a file by it)
    assert own(ws, capsys, "data/seeds/", "target/data/more/")[1]["files"] == [
        "calc/src/abs.rs", NEW, "data/more/", "data/seeds/"]


def test_drop_takes_back_an_entry_never_written(ws, capsys):
    """The agent gave a path it then did not write (a name typed wrong, a design it left): its check fails on the
    missing file until the entry is taken back."""
    plan_calc(ws)
    assert own(ws, capsys, "calc/src/typo.rs", NEW, "data/seeds/")[0] == 0
    write(ws, NEW, "pub fn e() {}\n")
    assert file_problems(ws, book(ws), allow_stubs=False) == ["[files] missing file calc/src/typo.rs",
                                                               "[files] missing file data/seeds/"]
    rc, got = own(ws, capsys, "target/calc/src/typo.rs", "data/seeds", drop=True)   # as tak reads the paths
    assert rc == 0 and got == {"ok": True, "unit": "CLI", "files": [NEW], "dropped": ["calc/src/typo.rs", "data/seeds/"]}
    assert book(ws) == [NEW] and who(ws, capsys, "calc/src/typo.rs") is None
    assert file_problems(ws, book(ws), allow_stubs=False) == []


def test_drop_refuses_a_written_file_a_plan_file_and_a_file_the_kit_gave(ws, capsys, monkeypatch):
    from tak.boundary import design
    from tak.units.ownbook import give_files
    plan_calc(ws)
    assert own(ws, capsys, "calc/src/typo.rs", NEW)[0] == 0
    write(ws, NEW, "pub fn e() {}\n")
    for f, why in ((NEW, "is there in the target"), (FILES["CLI"][0], "of CLI's plan"),
                   ("calc/src/nobody.rs", "not a file `tak own` gave CLI")):
        rc, got = own(ws, capsys, "calc/src/typo.rs", f, drop=True)                 # one refused: none dropped
        assert rc == REFUSED and why in got["error"], got
    assert book(ws) == [NEW, "calc/src/typo.rs"]
    assert own(ws, capsys, "calc/src/typo.rs", unit="Nobody", drop=True)[0] == REFUSED
    # a layer file the boundary-designer named, given to ROOT's integration unit by the kit: it must be written
    monkeypatch.setattr(design, "layer_files", lambda w: ["python/pkg/_native.py"])
    assert give_files(ws, ["python/pkg/_native.py"]) == "int.ROOT"
    rc, got = own(ws, capsys, "python/pkg/_native.py", unit="int.ROOT", drop=True)
    assert rc == REFUSED and "the target must have it" in got["error"]
    assert book(ws, "int.ROOT") == ["python/pkg/_native.py"]


def _put_book(ws, **files):
    d = ws.tak / "owners"
    for p in d.glob("*.json") if d.is_dir() else []:
        p.unlink()
    d.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (d / f"{name}.json").write_text(text)


SOUND = json.dumps({"unit": "CLI", "files": [NEW]})
BROKEN = {"no unit": (json.dumps({"files": ["calc/src/lost.rs"]}), 'has no "unit"'),
          "a unit that is no name": (json.dumps({"unit": 3, "files": ["calc/src/lost.rs"]}), 'has no "unit"'),
          "no object": ("[]", "is not a JSON object"),
          "no JSON": ("{not json", "is not JSON"),
          "no files": ('{"unit": "CLI"}', '"files" is not a list'),
          "files that are no list": (json.dumps({"unit": "CLI", "files": "calc/src/lost.rs"}), '"files" is not a list'),
          "gone": (None, "cannot be read")}


def _noted(ws) -> list[str]:
    """The owners book's line of the run's warnings book: its sentences."""
    from tak.run import trust
    return [e for x in trust.lines(ws) if (x["phase"], x["unit"]) == ("plan", "owners") for e in x["errors"]]


@pytest.mark.parametrize("how", BROKEN)
def test_a_broken_record_is_left_out_by_every_reader_and_named(ws, how):
    """An agent may write `.tak/owners` from the shell (seen in runs), so a record can be broken: no object, no
    unit, no list of files, no JSON, a file that went away. One rule for every reader of the book: the broken record
    is left out, the sound ones are read, and the run's warnings book names the broken file once. Before, who owns
    a file raised one error, the plan's units another, and `file_owners` swallowed that one and said "no plan":
    every file of the target then counted as placed, and a build error in a file no unit owns went to no one."""
    from tak.units import ownbook
    from tak.units import plan as uplan
    text, what = BROKEN[how]
    plan_calc(ws)
    tree = moduletree.tree(ws)
    _put_book(ws, b=SOUND, **({"a": text} if text is not None else {}))
    if text is None:
        (ws.tak / "owners" / "a.json").symlink_to(ws.tak / "owners" / "nowhere")   # a file that went away
    for strict in (True, False):
        owners = uplan.ownership(ws, tree, strict=strict)
        assert (owners if strict else owners[0])[NEW] == "CLI" and (strict or owners[1] == [])
    assert "calc/src/lost.rs" not in uplan.ownership(ws, tree)
    assert NEW in next(u for u in uplan.build_units(ws, tree) if u.id == "CLI").owned_files
    assert uplan.file_owners(ws)[NEW] == "CLI"                       # None before: the error was swallowed
    assert ownbook.by_file(ws) == {NEW: "CLI"}
    [said] = ownbook.problems(ws)
    assert str(ws.tak / "owners" / "a.json") in said and what in said and "tak own" in said
    assert _noted(ws) == [said]                                      # once, whatever the number of readers


def test_an_entry_that_is_no_path_is_left_out_alone(ws, monkeypatch):
    """A record whose list of files holds something that is no string keeps its other files: only that entry goes,
    and it is named."""
    from tak.boundary import design
    from tak.phases.common.briefing import _owns_layer
    from tak.units import ownbook
    from tak.units import plan as uplan
    plan_calc(ws)
    monkeypatch.setattr(design, "layer_files", lambda w: ["layer.py"])
    _put_book(ws, c=json.dumps({"unit": "int.ROOT", "files": ["layer.py", 3, ["x"]]}))
    assert ownbook.by_file(ws) == {"layer.py": "int.ROOT"} and uplan.ownership(ws, moduletree.tree(ws))["layer.py"] == "int.ROOT"
    assert _owns_layer(ws, "int.ROOT", []) and not _owns_layer(ws, "CLI", [])
    [said] = ownbook.problems(ws)
    assert "c.json" in said and "2 entries" in said and _noted(ws) == [said]


def test_a_sound_book_says_nothing(ws):
    from tak.units import ownbook
    from tak.units import plan as uplan
    plan_calc(ws)
    assert ownbook.problems(ws) == [] and ownbook.by_file(ws) == {}                  # no book at all
    _put_book(ws, a=SOUND, b='{"unit": "Nobody", "files": []}')                      # a unit the plan does not have
    assert uplan.ownership(ws, moduletree.tree(ws))[NEW] == "CLI" and uplan.file_owners(ws)[NEW] == "CLI"
    assert NEW in next(u for u in uplan.build_units(ws, moduletree.tree(ws)) if u.id == "CLI").owned_files
    assert ownbook.problems(ws) == [] and _noted(ws) == []


def test_the_plan_check_names_a_broken_record_and_tak_own_writes_it_again(ws, capsys):
    """`tak verify plan` gave a traceback (KeyError: 'unit') on a book with a broken record, and so did `tak own` and
    `tak who`: the agent that broke the book had no command left to mend it. Now the plan's check says which file
    and what it lacks, as advice, and `tak own` writes the unit's record again, keeping the paths it still lists."""
    plan_calc(ws)
    _put_book(ws, a="[]", CLI=json.dumps({"files": ["calc/src/kept.rs", 3]}))
    tak("verify", "plan", "ROOT", "--ws", str(ws.root))               # it returns
    lint = [x for x in ws.receipt("plan", "ROOT").get("lint") or [] if x["check"] == "plan.owners_book"]
    assert len(lint) == 2 and "CLI.json is left out" in lint[0]["text"] and "a.json is left out" in lint[1]["text"]
    assert who(ws, capsys, "calc/src/kept.rs") is None               # left out: no owner
    rc, got = own(ws, capsys, NEW)
    assert rc == 0 and got["files"] == [NEW, "calc/src/kept.rs"]
    assert read_json(ws.tak / "owners" / "CLI.json") == {"unit": "CLI", "files": [NEW, "calc/src/kept.rs"]}
    assert who(ws, capsys, "calc/src/kept.rs") == "CLI"
    _put_book(ws, CLI="{not json")
    rc, got = own(ws, capsys, NEW, drop=True)                        # nothing to take back, and no traceback
    assert rc == REFUSED and "is not a file `tak own` gave CLI" in got["error"]
    rc, got = own(ws, capsys, NEW)
    assert rc == 0 and book(ws) == [NEW]


@pytest.mark.parametrize("how", BROKEN)
def test_a_broken_file_of_the_book_that_is_no_units_goes_at_the_next_tak_own(ws, capsys, how):
    """A broken `<unit>.json` is mended by that unit's next `tak own` (above). A broken file with another name
    (`a.json`) is no unit's to mend, and agents may not write the book: it stayed, with its sentence in every plan
    check and its line in the warnings, for good. `tak own` now clears it and keeps what it listed in the warnings."""
    from tak.run import trust
    from tak.units import ownbook
    text, what = BROKEN[how]
    plan_calc(ws)
    _put_book(ws, Lexer=json.dumps({"files": ["calc/src/keep.rs"]}), **({"a": text} if text is not None else {}))
    a = ws.tak / "owners" / "a.json"
    if text is None:
        a.symlink_to(ws.tak / "owners" / "nowhere")
    rc, _ = own(ws, capsys, NEW)
    assert rc == 0 and not a.exists() and not a.is_symlink()
    assert (ws.tak / "owners" / "Lexer.json").exists()                # a unit's own broken record waits for its unit
    [said] = ownbook.problems(ws)
    assert "Lexer.json" in said
    [line] = [x for x in trust.lines(ws) if x["kind"] == "plan.owners_removed"]
    assert str(a) in line["errors"][0] and what in line["errors"][0]
    assert ("calc/src/lost.rs" in line["errors"][0]) == ("lost.rs" in (text or "") and "[" in (text or ""))
    rc, got = own(ws, capsys, "calc/src/more.rs", unit="Lexer")       # and that unit's `tak own` mends its own
    assert rc == 0 and got["files"] == ["calc/src/keep.rs", "calc/src/more.rs"] and ownbook.problems(ws) == []


# ---------------------------------------------------------------- who owns a file, from plans of any shape
ODD_UNITS = {
    "a unit with no id": [{"owned_files": ["calc/src/a.rs"]}],
    "a unit that is a text": ["Lexer__a"],
    "files that are a number": [{"id": "Lexer__a", "owned_files": 3}],
    "an id that is a list": [{"id": ["Lexer__a"], "owned_files": ["calc/src/a.rs"]}],
}


@pytest.mark.parametrize("how", sorted(ODD_UNITS))
def test_a_unit_entry_of_a_wrong_shape_in_one_plan_hides_no_other_units_files(ws, capsys, how):
    """A planner's sidecar is checked by the plan's own check (plan.units_shape), but it is read by others before
    and after: who owns a file, the build's "which unit is this error's", the delivery, `tak who`. They read each
    unit's `id` and `owned_files` bare: one odd entry in one node's plan raised in all of them, and `file_owners`
    turned that into "there is no plan", for the whole run."""
    from tak.units import plan as uplan
    plan_calc(ws)
    sc = read_json(ws.plan_json("Lexer"))
    write_json(ws.plan_json("Lexer"), {**sc, "units": ODD_UNITS[how]})
    units = {u.id for u in uplan.build_units(ws, moduletree.tree(ws))}
    assert "CLI" in units and "Parser" in units
    owners = uplan.file_owners(ws)
    assert owners and "CLI" in owners.values() and "Parser" in owners.values()
    f = next(f for f, u in owners.items() if u == "Parser")
    assert who(ws, capsys, f) == "Parser"
    assert uplan.find_unit(ws, moduletree.tree(ws), "Parser").id == "Parser"


def test_no_plan_is_said_only_when_there_is_no_tree_and_an_error_of_the_reader_shows(ws, monkeypatch):
    """`file_owners` answered None ("no plan yet") for any error at all, a fault of the kit included: every build
    error then counted as placed, and every product file read as "on no book" of the plan."""
    from tak.units import plan as uplan
    assert uplan.file_owners(ws) is None or isinstance(uplan.file_owners(ws), dict)       # docs, no plan yet
    plan_calc(ws)
    assert uplan.file_owners(ws)

    def boom(*a):
        raise RuntimeError("a fault of the reader")
    monkeypatch.setattr(uplan, "build_units", boom)
    with pytest.raises(RuntimeError):
        uplan.file_owners(ws)
    (ws.source_docs / "module_tree.json").unlink()
    assert uplan.file_owners(ws) is None                              # no docs: no plan, and no error


# ---------------------------------------------------------------- a file the agent of a fix loop moved
def _moved(ws, old=FILES["Lexer"][0], new="calc/src/lex/lexer.rs"):
    """The code is written and committed; then the agent of the test-fix loop moves `old` to `new`, and the next
    round commits it (tak/run/moved.py reads the move there)."""
    from tak.testing.target import tfiles
    plan_calc(ws)
    write(ws, old, "".join(f"pub fn lexer_{i}() {{ /* a line git can compare */ }}\n" for i in range(30)))
    ws.set_phase("testfix")
    tfiles.snapshot(ws, "tak: test round 0")
    (ws.target / new).parent.mkdir(parents=True, exist_ok=True)
    (ws.target / old).rename(ws.target / new)
    tfiles.snapshot(ws, "tak: test round 1")
    return old, new


def test_tak_who_answers_for_a_moved_file_by_both_its_paths(ws, capsys):
    """An error names a file by the path it has now, a plan by the path it was written with: `tak who` names the
    unit for both, and the unit's files are the ones that are there."""
    from tak.units import plan as uplan
    old, new = _moved(ws)
    assert who(ws, capsys, new) == "Lexer" and who(ws, capsys, old) == "Lexer"
    assert who(ws, capsys, f"target/{new}") == "Lexer"
    assert uplan.find_unit(ws, moduletree.tree(ws), "Lexer").owned_files == [new]
    assert file_problems(ws, [new], allow_stubs=True) == []


def test_a_moved_file_never_takes_a_path_another_unit_holds(ws, capsys):
    """What a book writes wins over where a file moved to. The agent gives the moved file to another unit with
    `tak own` (it may: the path is on no book as written); that unit then owns it, no reader says two units own
    one file, and the first unit keeps the path its plan wrote."""
    from tak.units import plan as uplan
    old, new = _moved(ws)
    rc, got = own(ws, capsys, new)                      # CLI takes the path the Lexer's file moved to
    assert rc == 0 and got["files"] == [new]
    tree = moduletree.tree(ws)
    owners, conflicts = uplan.ownership(ws, tree, strict=False)
    assert conflicts == [] and owners[new] == "CLI" and owners[old] == "Lexer"
    assert uplan.ownership(ws, tree)[new] == "CLI"      # the strict reader does not raise
    assert who(ws, capsys, new) == "CLI" and uplan.file_owners(ws)[new] == "CLI"
    assert uplan.find_unit(ws, tree, "Lexer").owned_files == [old]
    assert uplan.find_unit(ws, tree, "CLI").owned_files == sorted([*FILES["CLI"], new])
    # and a path the plans themselves give two units is still said, as before
    rc, got = own(ws, capsys, FILES["Parser"][0])
    assert rc == REFUSED and "already owned by other units" in got["error"]
