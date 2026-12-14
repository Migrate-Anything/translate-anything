"""The parser reader (tak/core/syntax.py): every language profile's queries compile, read the names, imports, test
cases and items the kit needs, and say the same as the old profile regexes on the kit's small repos
(tests/fixtures/tiny-*). Run with the real profiles, never the fake ones of conftest."""


import pytest
import tomllib
from conftest import FIX, ROOT
from helpers.core import lang_of_folder

from tak.core import syntax

pytest.importorskip("tree_sitter_language_pack")

LANGS_DIR = ROOT / "profiles" / "langs"
LANGS = sorted(p.parent.name for p in LANGS_DIR.glob("*/lang.toml") if not p.parent.name.startswith("_"))


def lang(name: str) -> syntax.Lang:
    return lang_of_folder(name, LANGS_DIR / name)


def source(name: str) -> dict:
    return tomllib.loads((LANGS_DIR / name / "lang.toml").read_text()).get("source", {})


@pytest.mark.parametrize("name", LANGS)
def test_every_language_has_a_parser_whose_queries_compile(name):
    lg = lang(name)
    assert lg.grammar, f"{name}: no [syntax] grammar"
    assert lg.text, f"{name}: no {syntax.FILE}"
    assert not lg.notes, lg.notes
    for g in {lg.grammar, *lg.by_ext.values()}:
        assert lg.query(g) is not None, (g, lg.notes)


def test_the_template_names_every_word():
    text = (LANGS_DIR / "_template" / syntax.FILE).read_text()
    assert not syntax.rule_problems(text)
    for w in ("@import.name", "@decl.symbol", "@decl.type", "@test.name", "@item.fn", "@body", "@main"):
        assert w in text, w


def test_a_predicate_tree_sitter_ignores_is_a_note():
    assert any("#not-any-of?" in p for p in syntax.rule_problems('((identifier) @name (#not-any-of? @name "a"))'))


def test_a_query_outside_the_words_is_a_note(tmp_path):
    (tmp_path / syntax.FILE).write_text('((identifier) @frob (#frob? @frob "x"))\n((identifier) @name '
                                        '(#set! colour "red"))\n')
    lg = syntax.load("x", tmp_path, {"grammar": "python"})
    assert not lg.ok
    assert any("@frob" in n for n in lg.notes) and any("#frob?" in n for n in lg.notes) \
        and any("colour" in n for n in lg.notes)
    assert not syntax.read(lg, "a = 1\n", "a.py").read


def test_no_grammar_no_file_reads_nothing(tmp_path):
    assert not syntax.load("x", tmp_path, {}).ok
    assert not syntax.load("x", tmp_path, {"grammar": "python"}).ok
    assert syntax.read(None, "x", "a.py").read is False


def test_without_tree_sitter_every_read_is_empty(monkeypatch, tmp_path):
    import builtins
    real_import = builtins.__import__

    def no_ts(name, *a, **k):
        if name.startswith("tree_sitter"):
            raise ImportError(name=name)
        return real_import(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_ts)
    ok, why = syntax.available()
    assert not ok and "pip install" in why
    (tmp_path / syntax.FILE).write_text("(identifier) @decl.symbol\n")
    lg = syntax.load("x-missing", tmp_path, {"grammar": "python"})
    assert not lg.ok and any("not installed" in n for n in lg.notes)
    assert syntax.read(lg, "a = 1\n", "a.py").read is False


# ---- the names a file declares for other code: the old regexes' cases (tests/profiles/test_profiles.py DECLS)
def _decls():
    import sys
    sys.path.insert(0, str(ROOT / "tests"))
    from profiles.test_profiles import DECLS
    return DECLS


@pytest.mark.parametrize("name", sorted(_decls()))
def test_the_parser_finds_the_names_a_file_declares(name):
    text, syms, types = _decls()[name]
    ext = (source(name).get("import_exts") or source(name)["exts"])[0]
    got = syntax.read(lang(name), text, "x" + ext).declared()
    assert {n for n, k in got.items() if k == "symbol"} == syms
    assert {n for n, k in got.items() if k == "type"} == types


# ---- a target's items: each target's probe files define the names its probe expects
TARGETS = sorted(p.parent.name for p in (ROOT / "profiles" / "targets").glob("*/target.toml"))


@pytest.mark.parametrize("name", TARGETS)
def test_the_parser_finds_a_targets_probe_items(name):
    probe = tomllib.loads((ROOT / "profiles" / "targets" / name / "target.toml").read_text()).get("probe", {})
    lg = lang(name)
    for f, names in (probe.get("defs") or {}).items():
        items = syntax.read(lg, probe["files"][f], f).items
        have = {it["name"] for it in items}
        assert set(names) <= have, (f, sorted(set(names) - have))
        assert "NoSuchItemTak" not in have


# ---- imports: what the parser reads on the kit's small repos (tests/fixtures/tiny-*). The golden file holds what the
# old profile regexes read there (they agreed file by file when the parser came in); regenerate
# with TAK_GOLDEN=1 after a deliberate change of a syntax.scm.
GOLDEN = ROOT / "tests" / "golden" / "syntax_imports.json"


def _fixture_files():
    out = []
    exts = {e: n for n in LANGS for e in source(n).get("exts", []) if source(n).get("import_scanner") != "python_ast"}
    for fx in sorted(FIX.glob("tiny-*")):
        for f in sorted(fx.rglob("*")):
            if f.is_file() and f.suffix in exts:
                out.append((exts[f.suffix], f))
    return out


def _read_imports() -> dict:
    return {str(f.relative_to(FIX)): sorted([x.name, x.full] for x in syntax.read(lang(n), f.read_text(errors="replace"),
                                                                                  f.name).imports)
            for n, f in _fixture_files()}


def test_the_parser_reads_the_imports_the_kit_knows_on_its_small_repos():
    import json
    import os
    got = _read_imports()
    if os.environ.get("TAK_GOLDEN"):
        GOLDEN.write_text(json.dumps(got, indent=1, sort_keys=True) + "\n")
    want = json.loads(GOLDEN.read_text())
    assert got == want


def test_a_python_file_ast_cannot_parse_is_read_by_the_parser():
    f = syntax.read(lang("python"), "print 'x'\nimport a.b\nfrom ..c import d\n", "x.py")
    assert [(i.name, i.form) for i in f.imports] == [("a.b", ""), ("..c", "r")]


# ---- test cases: the parser finds the cases (the old test_case regex found the same ones)
TESTS = {   # lang -> (a test file, the names of its cases)
    "python": (("import unittest\n\nclass T(unittest.TestCase):\n    def test_add(self):\n        pass\n\n"
               "    def helper(self):\n        pass\n\nasync def test_async():\n    pass\n"), ["test_add", "test_async"]),
    "c": (("#include <check.h>\nSTART_TEST(test_parse) { ck_assert(1); } END_TEST\n\nvoid test_load(void) {}\n"
          "static int helper(void) { return 0; }\n"), ["test_parse", "test_load"]),
    "java": (("import org.junit.jupiter.api.Test;\n\nclass CalcTest {\n    @Test\n    void addsTwo() {}\n\n"
             "    @ParameterizedTest\n    @ValueSource(ints = {1, 2})\n    public void takesInts(int x) {}\n\n"
             "    public void testLegacy() {}\n\n    void helper() {}\n}\n"), ["addsTwo", "takesInts", "testLegacy"]),
    "kotlin": (("import kotlin.test.Test\n\nclass CalcTest {\n    @Test\n    fun `sums a list`() {}\n\n"
               "    @Test(timeout = 1)\n    fun parses() {}\n\n    fun helper() {}\n}\n"), ["sums a list", "parses"]),
    "scala": (("class CalcSuite extends munit.FunSuite:\n  test(\"sums a list\") {\n    assert(true)\n  }\n\n"
              "  property(\"never negative\") = true\n\n  def helper() = test\n"), ["sums a list", "never negative"]),
    "csharp": (("using Xunit;\n\npublic class CalcTests\n{\n    [Fact]\n    public void AddsTwo() { }\n\n"
               "    [Theory]\n    [InlineData(1)]\n    public void TakesOne(int x) { }\n\n"
               "    [TestCase(1)]\n    [TestCase(2)]\n    public async Task Twice(int x) { }\n\n"
               "    public void Helper() { }\n}\n"), ["AddsTwo", "TakesOne", "Twice"]),
    "dart": (("import 'package:test/test.dart';\n\nvoid main() {\n  test('sums a list', () {\n    expect(1, 1);\n  });\n\n"
             "  group('parse', () {\n    test(\"a bad number throws\", () {});\n  });\n}\n"),
             ["sums a list", "a bad number throws"]),
    "cpp": (("#include <gtest/gtest.h>\n\nTEST(Calc, Adds) { EXPECT_EQ(2, 1 + 1); }\n\nTEST_F(CalcFixture, Subtracts) {}\n\n"
            "TEST_CASE(\"sums a list\", \"[calc]\") {\n  REQUIRE(1 == 1);\n}\n\nBOOST_AUTO_TEST_CASE(parses_input) {}\n\n"
            "void test_load() {}\nstatic int helper() { return 0; }\n"),
            ["Calc, Adds", "CalcFixture, Subtracts", "sums a list", "parses_input", "test_load"]),
    "go": (("package calc\n\nimport \"testing\"\n\nfunc TestAdd(t *testing.T) {}\n\nfunc helper(t *testing.T) {}\n\n"
           "func FuzzParse(f *testing.F) {}\n\nfunc TestMain(m *testing.M) {}\n"), ["TestAdd", "FuzzParse"]),
    "rust": (("#[cfg(test)]\nmod tests {\n    #[test]\n    fn sums_a_list() {}\n\n    fn helper() {}\n\n"
             "    #[tokio::test]\n    #[ignore]\n    async fn waits() {}\n}\n"), ["sums_a_list", "waits"]),
    "zig": (("const std = @import(\"std\");\n\ntest \"sums a list\" {\n    try std.testing.expect(true);\n}\n\n"
            "fn helper() void {}\n\ntest helper {\n    helper();\n}\n"), ["sums a list", "helper"]),
    "js": (("const { test, describe, it } = require('node:test')\n\ndescribe('calc', () => {\n"
           "  it('adds', () => {})\n  it.only(\"subtracts\", () => {})\n})\ntest.each([1, 2])('n is %s', (n) => {})\n"
           "test(`template`, () => {})\nconst ok = /x/.test(s)\n"),
           ["adds", "subtracts", "n is %s", "template"]),
    "ts": (("import { test, it } from 'vitest'\n\nit('parses', () => {})\ntest.skip('later', () => {})\n"
           "specify('works', async (): Promise<void> => {})\nconst re: RegExp = /a/\nre.test(name)\n"),
           ["parses", "later", "works"]),
    "php": (("<?php\nuse PHPUnit\\Framework\\TestCase;\nuse PHPUnit\\Framework\\Attributes\\Test;\n\n"
            "final class CalcTest extends TestCase\n{\n    public function testAdds(): void {}\n\n"
            "    #[Test]\n    public function subtracts(): void {}\n\n    private function testHelper(): void {}\n"
            "    public static function provider(): array { return []; }\n}\n"),
            ["testAdds", "subtracts"]),
    "ruby": (("require \"minitest/autorun\"\n\nclass CalcTest < Minitest::Test\n  def test_adds\n    assert true\n  end\n\n"
             "  def helper; end\nend\n\ndescribe Calc do\n  it \"subtracts\" do\n  end\n  specify('works') { }\nend\n"),
             ["test_adds", "subtracts", "works"]),
}


@pytest.mark.parametrize("name", sorted(TESTS))
def test_the_parser_finds_test_cases(name):
    text, names = TESTS[name]
    got = syntax.read(lang(name), text, "t" + source(name)["exts"][0]).tests
    assert [n for _, n in got] == names


def test_items_have_their_parent_and_body():
    f = syntax.read(lang("python"), "class Q:\n    k = 1\n\n    def run(self):\n        return 1\n\n\n"
                                    "def top():\n    pass\n", "q.py")
    rows = {it["name"]: it for it in f.items}
    assert rows["run"]["parent"] == "Q" and rows["run"]["kind"] == "fn" and rows["run"]["body"] == [5, 9, 5, 17]
    assert rows["k"]["kind"] == "field" and rows["k"]["parent"] == "Q"
    assert rows["top"]["parent"] == "" and rows["Q"]["kind"] == "type"


def test_columns_count_characters_not_bytes():
    f = syntax.read(lang("python"), "é = 1\ndef ünï(): pass\n", "u.py")
    row = next(it for it in f.items if it["name"] == "ünï")
    assert (row["col"], row["end_col"]) == (1, 16)


def test_php_says_which_required_string_is_joined_to_a_computed_folder():
    """`__DIR__ . '/x.php'` is a string joined to a folder the code computes (form "j": its `/` only joins it);
    a string on its own, or one that starts the path, is written as it is."""
    f = syntax.read(lang("php"), "<?php\nrequire __DIR__ . '/a.php';\nrequire_once(dirname(__DIR__) . '/b.php');\n"
                    "include $root . 'lib/' . 'c.inc';\nrequire '/d.php';\nrequire 'lib/' . $name . '.php';\n",
                    "x.php")
    assert [(i.name, i.form) for i in f.imports] == [("/a.php", "j"), ("/b.php", "j"), ("lib/", "j"), ("/d.php", ""),
                                                     ("lib/", "")]


def test_rust_says_a_mod_line_is_a_file_beside_it():
    f = syntax.read(lang("rust"), "mod fmt;\nuse tiny_calc::fmt::show;\nmod inline { fn f() {} }\n", "lib.rs")
    assert [(i.name, i.form) for i in f.imports] == [("fmt", "r"), ("tiny_calc", "")]


def test_dart_says_a_path_with_no_scheme_is_a_file_beside_it():
    f = syntax.read(lang("dart"), "import 'dart:io';\nimport 'package:foo/x.dart' as x;\nimport 'src/fmt.dart';\n"
                    "export \"src/a.dart\" show a;\nexport 'package:foo/b.dart';\npart 'c.g.dart';\n", "a.dart")
    assert [(i.name, i.form) for i in f.imports] == [("dart:io", ""), ("foo/x.dart", ""), ("src/fmt.dart", "r"),
                                                     ("src/a.dart", "r"), ("foo/b.dart", ""), ("c.g.dart", "r")]


def test_c_mains_and_include_forms():
    f = syntax.read(lang("c"), '#include "a.h"\n#include <sys/x.h>\nint main(void) { return 0; }\n', "m.c")
    assert [(i.name, i.form) for i in f.imports] == [("a.h", "q"), ("sys/x.h", "a")]
    assert f.mains == [3]
