"""A source language the kit has no profile for: the run drafts its profile and bridge rules (hints: tak checks only
that the next step can read them; its look at each field on the repo is advice), and they can be promoted into the
kit (no LLM). A draft that never passes is dropped, and the run goes on with no hints."""

import shutil

import pytest
from helpers.analyze import nxt, units_of

from tak.cli import main
from tak.core.util import write_json
from tak.phases.analyze import drafts, gaps
from tak.phases.table import brief
from tak.profiles import folder, pairs
from tak.run import modulesjson
from tak.run.ws import Workspace
from tak.source import analyze

ROLES = [{"path": "lib/", "role": "migrate"}, {"path": "test/", "role": "test"}, {"path": "Gemfile", "role": "build"}]
SUITES = [{"path": "test/", "lang": "toy", "drives": "api", "strategy": "translate", "reason": "t",
           "confidence": "high"}]
REPO = {"lib/calc.rb": "require 'json'\nrequire_relative './util'\n\nmodule Calc\n  def self.add(a, b) = a + b\nend\n",
        "lib/util.rb": "require 'set'\n\nmodule Util\n  def self.twice(x) = x * 2\nend\n",
        "test/calc_test.rb": "require 'minitest/autorun'\nrequire_relative '../lib/calc'\n\nclass CalcTest < Minitest::Test\n"
                             "  def test_add = assert_equal(3, Calc.add(1, 2))\nend\n",
        "Gemfile": "source 'https://rubygems.org'\ngem 'minitest', group: :test\n"}
# the parser of the toy language: Ruby's grammar and a syntax.scm next to the draft (_scm); the [syntax] table first,
# so that a field appended below lands in [source]
GOOD = '''[syntax]
grammar = "ruby"

[source]
lang = "toy"
exts = [".rb"]
keywords = ["def", "module", "class", "end", "if", "require"]
tests = ["test/**/*_test.rb"]
tools = ["sh"]
import_scanner = "syntax"
import_local = '^\\\\.'
stdlib_regex = '^(json|set|minitest/autorun)$'
coverage = "simplecov: start it in each program, print the lines that ran"
error_kind = "e.class.name"
idiom = "classes and blocks; errors are raised exceptions"
'''
RUBY_SCM = ("((call method: (identifier) @_m arguments: (argument_list . (string (string_content) @import.name))) @import\n"
            " (#any-of? @_m \"require\" \"require_relative\"))\n"
            "(method name: (identifier) @decl.symbol)\n(singleton_method name: (identifier) @decl.symbol)\n"
            "(module name: (constant) @decl.type)\n(class name: (constant) @decl.type)\n")
NO_IMPORT_SCM = "(method name: (identifier) @decl.symbol)\n(singleton_method name: (identifier) @decl.symbol)\n"
NO_DECL_SCM = ("((call method: (identifier) @_m arguments: (argument_list . (string (string_content) @import.name))) @import\n"
               " (#any-of? @_m \"require\" \"require_relative\"))\n")
# the program-wide questions every profile answers (tak/units/decisions.py COMMON): the language's own facts
DECISIONS = "".join(f'[[decisions]]\nid = "{i}"\nask = "a question on {i}"\nfact = "toy says this on {i}"\n'
                    f'look = "what to grep for"\n' for i in ("text", "alloc", "ownership", "errors", "globals",
                                                               "threads", "absent"))


@pytest.fixture
def tws(tmp_path):
    src = tmp_path / "toy"
    for rel, text in REPO.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(text)
    import subprocess
    subprocess.run(["git", "init", "-q"], cwd=src, check=True)
    subprocess.run(["git", "add", "-A"], cwd=src, check=True)
    assert main(["init", str(src), "--source-lang", "toy", "--target", "rust", "--out", str(tmp_path / "out")]) == 0
    return Workspace(tmp_path / "out")


def bridge_text(fill=True):
    heads = drafts.template_headings()
    return "# Bridge rules: toy -> rust\n\n" + "".join(f"## {h}\n{'- a rule' if fill else ''}\n\n" for h in heads)


def _scm(tws, text: str | None = None) -> None:
    """The draft's syntax.scm: a small one for Ruby's grammar, or `text`."""
    (drafts.lang_path(tws).parent / "syntax.scm").write_text(RUBY_SCM if text is None else text)


def lint(tws, uid="profile.toy") -> list[str]:
    """The advice of the unit's receipt (lint checks: never an error)."""
    return [x["text"] for x in tws.receipt("analyze", uid).get("lint") or []]


def answer_roles(tws, langs=True):
    write_json(analyze.base.roles_path(tws), {"found": [], "entries": [{"reason": "t", "confidence": "high", **e}
                                                                       for e in ROLES],
                                              **({"langs": {".rb": "toy"}} if langs else {})})
    write_json(analyze.base.tests_path(tws), {"suites": SUITES})
    write_json(analyze.base.libraries_path(tws), {"libraries": []})


def test_a_language_with_no_profile_is_drafted(tws):
    root = str(tws.root)
    assert tws.profile.pending and tws.state["pair"] == "toy-rust"
    main(["analyze", "facts", "--ws", root])
    nxt(tws)
    answer_roles(tws, langs=False)                   # no profile claims `.rb`: the analyst says its language
    assert main(["verify", "analyze", "--ws", root]) == 1
    assert any("[analyze.lang_missing]" in e for e in tws.receipt("analyze", "analyze")["errors"])
    answer_roles(tws)
    assert main(["verify", "analyze", "--ws", root]) == 0
    a = nxt(tws)
    assert sorted((u["id"], u["agent"]) for u in units_of(a)) == [("bridge.toy", "bridge-writer"),
                                                                   ("profile.toy", "lang-profiler")]
    b = brief(tws, "analyze", "profile.toy")
    assert "no hand-written profile for **toy**" in b and "lib/calc.rb" in b and "leave a field empty" in b
    bb, bh = brief(tws, "analyze", "bridge.toy").split("\n## Hints\n")
    assert "is not yours to decide" in bb and "The boundary layer" in bb     # the job's scope, in the brief itself
    assert "### `bridge.sections`" in bh and "its own allocator" not in bb     # the kit's advice: a hint
    assert "## Memory & ownership" in folder.profiles_dir().joinpath("bridges/_template/RULES.md").read_text()
    drafts.lang_path(tws).parent.mkdir(parents=True)
    drafts.lang_path(tws).write_text("[source\nlang = ")              # no TOML: the loader cannot read it
    assert main(["verify", "profile", "--ws", root]) == 1
    assert "[profile.reads]" in tws.receipt("analyze", "profile.toy")["errors"][0]
    _scm(tws)
    drafts.lang_path(tws).write_text(GOOD.replace('lang = "toy"', 'lang = "ruby"'))
    assert main(["verify", "profile", "--ws", root]) == 1
    # every look at a field on the repo is advice (profile.field, lint): the receipt passes, the lines say it
    drafts.lang_path(tws).write_text(GOOD.replace('exts = [".rb"]', 'exts = [".rbx"]')
                                       .replace('tests = ["test/**/*_test.rb"]', 'tests = ["**/*.rb"]'))
    assert main(["verify", "profile", "--ws", root]) == 0
    assert any("miss 2 files of the code" in e for e in lint(tws)) and any("also match code" in e for e in lint(tws))
    for text, said, scm in ((GOOD, "finds no import", NO_IMPORT_SCM),
                            (GOOD, "finds no name in the code's interface files", NO_DECL_SCM),
                            (GOOD.replace('grammar = "ruby"', 'grammar = "no-such-grammar"'), "[syntax]", None),
                            (GOOD.replace("keywords = ", "# keywords = "), "keywords must list", None),
                            (GOOD.replace("stdlib_regex = ", "# stdlib_regex = "),
                             "stdlib (or stdlib_regex) must list", None),
                            (GOOD + 'probe_run = "ruby {file}"\n' + DECISIONS,
                             "probe_run is set but setup_error is empty", None),
                            (GOOD + 'probe_run = "ruby {file}"\nsetup_error = \'(cannot load\'\n' + DECISIONS,
                             "setup_error '(cannot load' is not a regex", None),
                            # a regex field of another type: the check raised TypeError (no receipt at all)
                            (GOOD.replace("import_local = '^\\\\.'", 'import_local = ["^x"]'),
                             "import_local must be a string (a regex)", None),
                            (GOOD + 'write_call = "(unclosed"\n', "write_call '(unclosed' is not a regex", None),
                            (GOOD + 'manifest_deps = [{glob = "Gemfile", regex = "gem (\\\\w+)", block = "[a-"}]\n'
                             'skip_dirs = ["vendor"]\n', "manifest_deps[0].block '[a-' is not a regex", None),
                            (GOOD + 'local_names_from = [{glob = "*.gemspec", regex = ["x"]}]\n',
                             "local_names_from[0].regex must be a string (a regex)", None),
                            (GOOD + 'test_list = {cmd = "run {files}", parser = "junit_list", only = ["a"]}\n',
                             "test_list.only must be a string (a regex)", None)):
        _scm(tws, scm)
        drafts.lang_path(tws).write_text(text)
        assert main(["verify", "profile", "--ws", root]) == 0
        assert any(said in e and e.startswith("[profile.field]") for e in lint(tws)), (said, lint(tws))
    _scm(tws)
    drafts.lang_path(tws).write_text(GOOD.replace('coverage = ', '# coverage = ') + DECISIONS)   # 's facts
    assert main(["verify", "profile", "--ws", root]) == 0
    assert any("`coverage` is empty" in e for e in lint(tws)), lint(tws)
    drafts.lang_path(tws).write_text(GOOD.replace('idiom = ', '# idiom = ') + DECISIONS)         # 's hint
    assert main(["verify", "profile", "--ws", root]) == 0
    assert any("`idiom` is empty" in e for e in lint(tws)), lint(tws)
    drafts.lang_path(tws).write_text(GOOD + DECISIONS.replace('fact = "toy says this on alloc"', 'fact = ""')
                                     .split('[[decisions]]\nid = "threads"')[0])
    assert main(["verify", "profile", "--ws", root]) == 0
    assert any("[[decisions]]: no `threads` (copy it from the template and fill fact and look)" in e
               for e in lint(tws)) and any("[[decisions]] `alloc`: `fact` is empty" in e for e in lint(tws))
    drafts.lang_path(tws).write_text(GOOD + DECISIONS)
    assert main(["verify", "profile", "--ws", root]) == 0 and lint(tws) == []
    assert main(["verify", "bridge", "--ws", root]) == 1                # no RULES.md: the briefs cannot read it
    assert "[bridge.file]" in tws.receipt("analyze", "bridge.toy")["errors"][0]
    drafts.bridge_dir(tws).mkdir(parents=True)
    (drafts.bridge_dir(tws) / "RULES.md").write_text(bridge_text(fill=False))
    assert main(["verify", "bridge", "--ws", root]) == 0                # empty sections: advice
    assert any("[bridge.form]" in e and "empty" in e for e in lint(tws, "bridge.toy"))
    (drafts.bridge_dir(tws) / "RULES.md").write_text(bridge_text())
    assert main(["verify", "bridge", "--ws", root]) == 0 and lint(tws, "bridge.toy") == []
    tws._state = None
    prof = tws.profile
    assert not prof.pending and prof.drafted == ["toy"] and prof.source.exts == [".rb"]
    assert [d["id"] for d in prof.decisions][:2] == ["text", "alloc"] and prof.decisions[0]["fact"] == "toy says this on text"
    assert any(".tak/rules/bridges/toy-rust" in str(f) for f in prof.rule_files)
    a = nxt(tws)
    assert a["action"] == "review" and modulesjson.modules(tws)["modules"][0]["langs"] == ["toy"]
    assert gaps.gaps(tws) == []
    assert any("drafted in this run" in n["msg"] for n in tws.state["notes"])
    assert main(["rules", "promote", "--ws", root]) == 0
    try:
        assert pairs.has_profile("toy") and not pairs.load_profile("toy", "rust", drafts=tws.drafts).drafted
        assert main(["rules", "promote", "--ws", root]) == 2         # the kit has one now
    finally:
        shutil.rmtree(folder.profiles_dir() / "langs" / "toy")
        shutil.rmtree(folder.profiles_dir() / "bridges" / "toy-rust")


def test_a_draft_that_never_passes_is_dropped_and_the_run_goes_on_with_no_hints(tws):
    """a drafted profile the loader cannot read after every try is dropped (the run reads the language with
    no hints); a bridge never written: the run goes on with no bridge rules. Neither stops the run."""
    from tak.run import trust
    root = str(tws.root)
    main(["analyze", "facts", "--ws", root])
    nxt(tws)
    answer_roles(tws)
    assert main(["verify", "analyze", "--ws", root]) == 0
    nxt(tws)
    drafts.lang_path(tws).parent.mkdir(parents=True)
    drafts.lang_path(tws).write_text("[source\nlang = ")
    for uid in ("profile.toy", "bridge.toy"):
        for _ in range(tws.config["max_attempts"]):
            tws.bump_attempt("analyze", uid)
        assert main(["verify", "profile" if uid.startswith("profile") else "bridge", "--ws", root]) == 1
    a = nxt(tws)
    assert a["action"] != "stop", a
    assert not drafts.lang_path(tws).exists()               # the broken draft is gone: no profile, no hints
    tws._state = None
    prof = tws.profile
    assert prof.pending and prof.source.lang == "toy" and prof.source.exts == [".rb"] and prof.rule_notes == [
        prof.target_dir / "RULEBOOK.md"]
    how = {x["unit"]: x["action"] for x in trust.lines(tws)}
    assert how["profile.toy"] == "draft" and how["bridge.toy"] == "dropped"


def test_a_run_never_tries_the_target_profile(tws, monkeypatch):
    """The target's profile is the recipe's draft: a run does not run the kit's check of it (`tak verify target`) nor
    send an agent to fix it; the recipe's own check runs its commands on this machine."""
    import json
    import shutil

    from tak.cli import targetcheck
    from tak.run import runcopy
    root = str(tws.root)
    main(["analyze", "facts", "--ws", root])
    answer_roles(tws)
    f = runcopy.copy_dir(tws) / "langs" / "toy" / "lang.toml"          # the source has a profile: nothing to draft
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(GOOD + DECISIONS)
    (f.parent / "syntax.scm").write_text(RUBY_SCM)
    shutil.copytree(runcopy.copy_dir(tws) / "bridges" / "fake-rust", runcopy.copy_dir(tws) / "bridges" / "toy-rust")
    t = runcopy.copy_dir(tws) / "targets" / "rust" / "target.toml"
    t.write_text(t.read_text() + "\n[sample]\nx = 1\n")
    runcopy.manifest_path(tws).write_text(json.dumps({"from": "kit", "files": runcopy._hashes(runcopy.copy_dir(tws))}))

    def tried(*a, **k):
        raise AssertionError("a run tried the target's profile")
    monkeypatch.setattr(targetcheck, "verify_target", tried)
    with runcopy.active(root):
        assert main(["verify", "analyze", "--ws", root]) == 0
        a = nxt(tws)
    sent = units_of(a) if a.get("action") == "workflow" else []
    assert not [u["id"] for u in sent if u["id"].startswith("profile.")], a
    assert tws.receipt("analyze", "profile.target.rust") is None
