"""Every profile field is a hint: the loader never stops a run. A key it does not know or a
field that fails its check is left out with a note, which goes to the run's warnings; a language with no comment
table has nothing read as a comment, and one with no import scanner is not scanned (no guess from its endings)."""

import shutil

from conftest import profiles_at

from tak.core import lexical
from tak.profiles import folder, pairs
from tak.run import trust


def _profiles(tmp_path, lang_toml: str):
    """The test profiles with one more language, `odd`, and its bridge to rust."""
    root = tmp_path / "profiles"
    shutil.copytree(folder.profiles_dir(), root)
    (root / "langs" / "odd").mkdir()
    (root / "langs" / "odd" / "lang.toml").write_text(lang_toml)
    (root / "bridges" / "odd-rust").mkdir()
    (root / "bridges" / "odd-rust" / "RULES.md").write_text("# odd -> rust\n")
    profiles_at(root)
    return root


ODD = '''[source]
lang = "odd"
exts = [".odd"]
keywords = ["if"]
no_such_field = 1
comments = ["#"]
stdlib_regex = "(unclosed"
skip_dirs = "build"
'''


def test_a_key_the_kit_does_not_know_or_a_broken_field_is_left_out_with_a_note(tmp_path):
    _profiles(tmp_path, ODD)
    p = pairs.load_profile("odd", "rust")
    s = p.source
    assert s.lang == "odd" and s.exts == [".odd"] and s.keywords == ["if"]          # what is right is read
    assert s.stdlib_regex == "" and s.skip_dirs == []                               # what is broken is empty
    said = "\n".join(p.notes)
    assert "`no_such_field` is no field of a profile: left out" in said
    assert "`comments` is no field of a profile: left out" in said                 # the `lexical` table now
    assert "stdlib_regex '(unclosed' is not a regex" in said and "(the field is read as empty)" in said
    assert "skip_dirs is a list of words" in said


def test_a_regex_the_run_compiles_later_is_checked_when_the_profile_loads(tmp_path):
    """`entry_hints[].regex` and `test_list.only` are compiled where they are used, in the middle of a run (the
    acceptance brief, the listing of the source tests): one that does not compile stopped tak there with re.error.
    Like every other regex of a profile they are checked at the load, and the field is read as empty."""
    _profiles(tmp_path, ODD.replace("stdlib_regex = \"(unclosed\"\n", "") + (
        'entry_hints = [{glob = "**/*.odd", regex = "("}]\n'
        'test_list = {cmd = "run {files}", parser = "junit_list", only = "[a-"}\n'))
    p = pairs.load_profile("odd", "rust")
    assert p.source.entry_hints == [] and p.source.test_list == {}
    for what in ("entry_hints[0].regex '(' is not a regex", "test_list.only '[a-' is not a regex"):
        assert [n for n in p.notes if what in n and n.endswith("(the field is read as empty)")], (what, p.notes)


def test_a_regex_that_compiles_and_a_hint_with_none_are_kept(tmp_path):
    _profiles(tmp_path, ODD.replace("stdlib_regex = \"(unclosed\"\n", "") + (
        'entry_hints = [{glob = "**/*.odd"}, {glob = "x", regex = "main"}]\n'
        'test_list = {cmd = "run {files}", parser = "junit_list", only = "^test"}\n'))
    p = pairs.load_profile("odd", "rust")
    assert len(p.source.entry_hints) == 2 and p.source.test_list["only"] == "^test"
    assert not any("entry_hints" in n or "test_list" in n for n in p.notes)


def test_a_draft_that_is_no_toml_reads_as_no_profile(tmp_path):
    _profiles(tmp_path, "[source\nlang = ")
    p = pairs.load_profile("odd", "rust")
    assert p.pending and p.source.lang == "odd" and any("read as no profile" in n for n in p.notes)


def test_the_notes_are_lines_of_the_runs_warnings_once(ws, tmp_path):
    root = _profiles(tmp_path, ODD)
    f = root / "langs" / "fake" / "lang.toml"
    f.write_text(f.read_text().replace("[source]\n", "[source]\nno_such_field = 1\n", 1))
    assert ws.profile.notes                     # read twice: one line in the warnings
    assert ws.profile.notes
    [line] = [x for x in trust.lines(ws) if x["unit"] == "profile"]
    assert line["action"] == "gone_on" and any("no_such_field" in e for e in line["errors"])
    assert sum(1 for raw in trust.path(ws).read_text().splitlines() if '"unit": "profile"' in raw) == 1


def test_no_comment_table_reads_nothing_as_a_comment():
    side = pairs.Side(lang="odd")
    assert lexical.table(side) is lexical.NONE and lexical.table({}) is lexical.NONE
    text = 'a = "x" // y /* z */'
    assert lexical.strip(text, side) == text and lexical.noise(text, side) == text


def test_no_scanner_and_no_regex_reads_no_import(tmp_path):
    from tak.source.depscan import build_inventory
    (tmp_path / "a.odd").write_text('#include "b.h"\nimport x\nrequire("y")\n')
    side = pairs.Side(lang="odd", exts=[".odd"])
    assert pairs.scanner_of(side) == ""
    inv = build_inventory(tmp_path, side, "now")
    assert inv["packages"] == [] and inv["scanner"] == ""
    assert pairs.scanner_of(pairs.Side(lang="odd", syntax={"grammar": "odd"})) == "syntax"
    assert pairs.scanner_of(pairs.Side(lang="odd", import_scanner="c_include")) == "c_include"


def test_a_regex_field_that_is_a_list_is_read_as_empty_with_a_note(tmp_path):
    """Each regex field of [source] is one string. The loader's check took a list or a table as "several regexes" and
    said nothing when each compiled: the list was kept, and the first step that compiled the field in a run
    (`re.compile` of a list) stopped tak there with TypeError."""
    _profiles(tmp_path, ODD.replace('stdlib_regex = "(unclosed"', 'stdlib_regex = ["^a$"]')
              + 'import_local = {a = "^x"}\n')
    p = pairs.load_profile("odd", "rust")
    assert p.source.stdlib_regex == "" and p.source.import_local == ""
    for what in ("stdlib_regex must be a string (a regex)", "import_local must be a string (a regex)"):
        assert [n for n in p.notes if what in n and n.endswith("(the field is read as empty)")], (what, p.notes)
