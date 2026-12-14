"""The kit's own language profiles (profiles/langs/, profiles/bridges/): each loads, its regexes work on a small repo of that
language (tests/fixtures/tiny-<lang>), and its import facts sort local, standard-library and third-party code."""

import re

import pytest
from conftest import FIX, ROOT, profiles_at
from helpers.fixtures import FIXTURES

from tak.core.paths import glob_path
from tak.core.util import TakError
from tak.phases.analyze import drafts
from tak.profiles import folder, pairs
from tak.source import depscan


def _translates(lang: str) -> bool:
    """A language the kit translates: it has a hand-written bridge to Rust, or its card and Rust's make one in the
    run (any pair with two whole [semantics] cards)."""
    import tomllib
    if (ROOT / "profiles" / "bridges" / f"{lang}-rust").is_dir():
        return True
    card = tomllib.loads((ROOT / "profiles" / "langs" / lang / "lang.toml").read_text()).get("semantics") or {}
    return bool(card) and not pairs.semantics_problems(card)


LANGS = sorted(p.parent.name for p in (ROOT / "profiles" / "langs").glob("*/lang.toml")
               if not p.parent.name.startswith("_") and _translates(p.parent.name))
# profiles with no bridge: the kit reads the code but never translates it (it stays native: role boundary)
NATIVE_ONLY = sorted(p.parent.name for p in (ROOT / "profiles" / "langs").glob("*/lang.toml")
                     if not p.parent.name.startswith("_") and p.parent.name not in LANGS)
# every bridge has the template's headings, in order (a hand-written one may add its own after them: c-rust's export
# layer, grammar files, code generators)
TEMPLATE = re.findall(r"(?m)^## (.+)$", (ROOT / "profiles" / "bridges" / "_template" / "RULES.md").read_text())


@pytest.fixture
def real():
    profiles_at(ROOT / "profiles")
    return lambda lang: pairs.load_profile(lang, "rust")


@pytest.mark.parametrize("lang", LANGS)
def test_profile_loads_and_regexes_compile(lang, real):
    s = real(lang).source
    for rx in (s.import_local, s.stdlib_regex, s.package_regex,
               *[x["regex"] for x in s.local_names_from + s.manifest_deps + s.entry_hints if x.get("regex")]):
        re.compile(rx)
    assert s.exts and s.tests and s.tools and s.import_scanner in ("python_ast", "c_include", "syntax")
    assert s.syntax.get("grammar")                      # the parser reads its code (tak/core/syntax.py)
    assert s.import_form in ("dotted", "basename", "path", "dir")
    # tak fills these with str.format: any other brace in them breaks the run
    s.env_setup.format(env="E", src="S", kit="K")
    s.env_refresh.format(env="E", src="S", kit="K")
    re.compile(s.setup_error)
    s.probe_run.format(env="E", file="F", tmp="T", flags="")
    s.dependents.format(pkg="P", kit="K")
    bridge = ROOT / "profiles" / "bridges" / f"{lang}-rust" / "RULES.md"
    if bridge.is_file():                    # else composed in the run from the two cards
        heads = re.findall(r"(?m)^## (.+)$", bridge.read_text())
        assert heads[:len(TEMPLATE)] == TEMPLATE, lang


TARGETS = sorted(p.parent.name for p in (ROOT / "profiles" / "targets").glob("*/target.toml"))
BRIDGES = sorted(d.name for d in (ROOT / "profiles" / "bridges").iterdir()
                 if d.is_dir() and not d.name.startswith("_") and d.name.rpartition("-")[2] in TARGETS)


@pytest.mark.parametrize("target", TARGETS)
def test_every_target_loads_with_readers_tak_has(target):
    """a target's diagnostics, test and dependency readers are ones tak has, its regexes compile, and its
    rulebook and phase notes exist (a target with an unknown reader would read nothing from any build or test)."""
    import tomllib
    tf = ROOT / "profiles" / "targets" / target / "target.toml"
    t = pairs.target_of(tomllib.loads(tf.read_text()), tf)
    assert t.exts and t.manifest and t.check and t.test and t.stub_markers and t.test_list and t.out_dir
    assert (tf.parent / "RULEBOOK.md").is_file()
    assert {p.stem for p in (tf.parent / "prompts").glob("*.md")} >= {"plan", "scaffold", "implement", "fix",
                                                                      "test_translate"}


def test_no_implement_note_forbids_the_tests_the_brief_allows():
    """The implement brief says "You may add tests" and `tak verify` runs the ones a unit lists; a profile note that
    says the opposite makes two rules for one agent (a zig run lost time on it)."""
    notes = sorted((ROOT / "profiles").glob("*/*/prompts/implement.md"))
    assert len(notes) >= len(TARGETS)
    assert [str(p.relative_to(ROOT)) for p in notes if re.search(r"(?i)\b(do not|don't|never|no) add(ing)? tests?\b",
                                                                 p.read_text())] == []


@pytest.mark.parametrize("bridge", BRIDGES)
def test_every_bridge_of_every_target_loads_with_the_template_headings(bridge):
    lang, _, target = bridge.rpartition("-")
    profiles_at(ROOT / "profiles")
    p = pairs.load_profile(lang, target)
    assert p.name == bridge
    heads = re.findall(r"(?m)^## (.+)$", (ROOT / "profiles" / "bridges" / bridge / "RULES.md").read_text())
    assert heads[:len(TEMPLATE)] == TEMPLATE, bridge


@pytest.mark.parametrize("lang", LANGS + NATIVE_ONLY)
def test_every_language_says_what_it_is_on_the_program_wide_questions(lang):
    """Provide source-language decision questions to ROOT's planner for program-wide answers."""
    import tomllib
    ds = tomllib.loads((ROOT / "profiles" / "langs" / lang / "lang.toml").read_text())["decisions"]
    assert drafts.decision_problems(ds) == []
    tmpl = tomllib.loads((ROOT / "profiles" / "langs" / "_template" / "lang.toml").read_text())["decisions"]
    assert [d["id"] for d in ds] == [d["id"] for d in tmpl]


@pytest.mark.parametrize("lang", NATIVE_ONLY)
def test_a_language_the_kit_never_translates_says_how_it_stays(lang, real):
    import tomllib
    src = tomllib.loads((ROOT / "profiles" / "langs" / lang / "lang.toml").read_text())["source"]
    assert src["exts"] and src["native_build"] and not pairs.has_bridge(lang, "rust")
    p = real(lang)                       # no bridge: loaded with no bridge rules (a hint the run goes without)
    assert not (p.bridge_dir / "RULES.md").exists() and not p.bridge_pending and not p.notes


def test_each_generator_a_language_embeds_code_in_has_a_card_and_a_target_tool_of_its_kind(real):
    """C's grammar files: re2c and bison have a card, and Rust lists a tool of each kind (re2c, grmtools); flex
    and DynASM have no card yet (the run stops on a `migrate` one; DynASM's .dasc stays C, a native group). One
    card a tool, not one a pair: Go lists re2c too, TS and Java no tool."""
    from tak.profiles.cards import load_grammar_tool
    from tak.profiles.pairs import load_profile
    p = real("c")
    assert {e["tool"] for e in p.source.embedded} == {"re2c", "bison", "flex", "dynasm"}
    have = {t for t in ("re2c", "bison", "flex", "dynasm") if (folder.profiles_dir() / "grammars" / t / "tool.toml").exists()}
    assert have == {"re2c", "bison"} and p.source.native_build == "cc"
    kinds = {t: load_grammar_tool(t).kind for t in p.target.grammar_tools}
    assert kinds == {"re2c": "lexer", "grmtools": "lr", "lalrpop": "lr"}
    assert load_grammar_tool("bison").kind == "lr" and load_grammar_tool("re2c").kind == "lexer"
    assert load_profile("python", "go").target.grammar_tools == ["re2c", "goyacc"]
    assert load_profile("js", "ts").target.grammar_tools == []
    assert [load_profile(*x).target.gen_out_ext for x in (("c", "rust"), ("python", "go"), ("js", "ts"),
                                                          ("c", "java"))] == ["rs", "go", "ts", "java"]




DECLS = {   # lang -> (a small interface file, the names its profile must find: symbols, types)
    "c": (("int api(void);\nextern int api_count;\nAPI_EXPORT extern const api_t api_flag;\nstatic int helper(void);\n"
          "#define API_MAX 3\ntypedef struct api_s { int x; } api_t;\n/* int not_this(void); */\n"),
          {"api", "api_count", "api_flag"}, {"helper", "API_MAX", "api_t", "api_s"}),
    "cpp": ("namespace n {\nint api(int x);\nstruct Point { int x; };\n}\nAPI_EXPORT extern int api_flag;\n",
            {"api", "api_flag"}, {"Point"}),
    "python": (("import os\nLIMIT = 3\n\ndef parse(x):\n    y = 1\n    def inner(): pass\n\nclass Query:\n"
               "    def run(self): pass\n# def not_this(): pass\n"), {"LIMIT", "parse"}, {"Query"}),
    "java": (("public class Semver {\n  public static final int MAX = 3;\n  private int hidden;\n"
             "  public boolean isStable() { return true; }\n  private void secret() {}\n}\n"
             "interface Shape {}\n"), {"MAX", "isStable"}, {"Semver", "Shape"}),
    "go": (("package g\n\nfunc Get(json, path string) Result {}\nfunc (t Result) String() string {}\n"
           "func helper() {}\nvar DisableEscapeHTML = false\ntype Result struct {}\ntype inner int\n"),
           {"Get", "String", "DisableEscapeHTML"}, {"Result"}),
    "js": (("const LRU = require('lru')\nconst cache = new LRU()\nexport function parse(x) {}\n"
           "export const VERSION = '1'\nfunction local() {}\nmodule.exports.clean = clean\n"
           "export interface Options {}\nclass Range {}\n"),
           {"cache", "parse", "VERSION", "local", "clean"}, {"Options", "Range"}),
    "kotlin": (("package p\n\nfun parse(x: String): Int = 1\nprivate fun helper() {}\nval LIMIT = 3\nclass Range\n"
                "interface Shape\nobject Calc {\n    fun sum(): Int = 0\n    private fun hidden() {}\n}\n"),
               {"parse", "LIMIT", "sum"}, {"Range", "Shape", "Calc"}),
    "scala": (("package p\n\nobject Calc:\n  def sum(list: String): Long = 0\n  private def helper(): Unit = ()\n"
               "  val Limit = 3\n  def f(): Int =\n    val local = 1\n    local\nclass Range\ntrait Shape\n"
               "case class Point(x: Int)\nenum Color:\n  case Red\n"),
              {"sum", "Limit", "f"}, {"Calc", "Range", "Shape", "Point", "Color"}),
    "php": (("<?php\nnamespace A;\nfinal class Calc {\n    public const MAX = 3;\n    private const MIN = 0;\n"
             "    public function sum(string $l): int { return 0; }\n    private function helper(): void {}\n}\n"
             "interface Shape {}\nfunction parse($x) {}\n"), {"MAX", "sum", "parse"}, {"Calc", "Shape"}),
    "ruby": (("module Calc\n  LIMIT = 3\n  def self.sum(list) = 0\n  def valid?(x)\n  end\n  class Range\n  end\nend\n"
              "# def not_this\n"), {"LIMIT", "sum", "valid?"}, {"Calc", "Range"}),
    "dart": (("int sum(String list) => 0;\nString _helper() => '';\nconst limit = 3;\nclass Range {\n"
              "  bool contains(int x) {\n    return true;\n  }\n}\nabstract class Shape {}\nenum Kind { a }\n"),
             {"sum", "limit", "contains"}, {"Range", "Shape", "Kind"}),
    "zig": (("pub fn sum(list: []const u8) !i64 {}\nfn helper() void {}\npub const limit = 3;\n"
             "pub const Error = error{Bad};\npub const Range = struct { a: u8 };\nconst hidden = 1;\n"),
            {"sum", "limit"}, {"Error", "Range"}),
    "rust": (("pub fn sum(list: &str) -> i64 { 0 }\nfn helper() {}\npub const LIMIT: u32 = 3;\n"
              "pub const fn make() -> u8 { 1 }\npub struct Range;\npub enum Kind { A }\npub trait Shape {}\n"
              "struct Private;\n"), {"sum", "LIMIT", "make"}, {"Range", "Kind", "Shape"}),
    "ts": (("export function parse(x: string): number { return 1 }\nexport const VERSION = '1'\n"
            "export interface Options {}\nexport type Kind = 'a' | 'b'\nclass Range {}\n"),
           {"parse", "VERSION"}, {"Options", "Kind", "Range"}),
    "csharp": (("public sealed class SemVersion {\n  public int Major { get; }\n  private int hidden;\n"
               "  public static SemVersion Parse(string s) { }\n  public static bool operator ==(SemVersion a, "
               "SemVersion b) { }\n}\npublic record struct Range;\n"),
               {"Major", "Parse"}, {"SemVersion", "Range"}),
}


@pytest.mark.parametrize("lang", sorted(DECLS))
def test_a_profile_finds_the_names_a_file_declares(lang, real):
    """The parser's @decl.symbol / @decl.type: the names a link between modules carries
    (tak/source/analyze/names.py _declared)."""
    from tak.source import analyze
    s = real(lang).source
    r = analyze.names.side_rule(s)
    assert not r["raw"], lang
    text, syms, types = DECLS[lang]
    got = analyze.names._declared(text, r, "x" + (s.import_exts or s.exts)[0])
    assert {n for n, k in got.items() if k == "symbol"} == syms
    assert {n for n, k in got.items() if k == "type"} == types


def test_every_profile_that_migrates_finds_names():
    """Every language the kit translates names what its files declare (else a link's cost is counted roughly)."""
    assert set(LANGS) <= set(DECLS)


@pytest.mark.parametrize("fixture", sorted(FIXTURES))
def test_profile_on_its_fixture(fixture):
    """Each language of the small repo read by its own profile (a repo of two languages: each side's scan, joined
    as the deps phase joins them, tak/source/deps.py _inventory)."""
    profiles_at(ROOT / "profiles")
    x = FIXTURES[fixture]
    p = pairs.load_profile(x["lang"], "rust", also=x.get("also", ()))
    root = FIX / fixture
    assert any(glob_path(x["test_file"], g) for g in p.source.tests)
    pk, local, std = {}, set(), set()
    exts = [e for s in p.sides for e in s.exts]
    assert len(exts) == len(set(exts))                  # each file is read by one side only
    for s in p.sides:
        inv = depscan.build_inventory(root, s, "now")
        for e in inv["packages"]:
            pk.setdefault(e["name"], e)
        local |= set(inv["local"])
        std |= set(inv["stdlib"])
    assert set(pk) == x["packages"]
    assert {n for n, e in pk.items() if e["test_only"] or e["dev"]} == x["test_only"]
    assert x["local"] <= local and x["stdlib"] <= std


def test_the_repos_own_includes_are_its_own(real, tmp_path):
    """Resolve includes consistently across dependency scans and analysis: both forms of #include are read (the
    parser), adjacent files first; a unique basename match is tentative (guessed) unless a manifest names it."""
    import shutil
    s = real("c").source
    root = tmp_path / "tiny-c"
    shutil.copytree(FIX / "tiny-c", root)
    (root / "tests" / "test_more.c").write_text('#include "parser.h"\nint main(void) { return 0; }\n')
    inv = depscan.build_inventory(root, s, "now")
    assert not inv["packages"] and "parser.h" in inv["guessed"]


def test_provider_cards_are_read_together_and_a_bad_key_is_refused():
    from tak.profiles.cards import provider_rules
    r = provider_rules()
    assert "output token maximum" in r["own_fault"] and "context window" in r["context"] and 401 in r["refused_status"]
    assert "attention required" in r["down"]
    assert "model is not supported" in r["refused"]                          # a refusal said in words, no status
    assert "teapot" in provider_rules({"limit": ["Teapot"]})["limit"]
    assert any(p.startswith("API Error:") for p in r["api_error"])           # a pattern keeps its case
    assert r"Error code:\s*(\d{3})" in provider_rules({"api_error": [r"Error code:\s*(\d{3})"]})["api_error"]
    for bad in ({"nope": ["x"]}, {"limit": []}, {"refused_status": ["401"]}, {"context": [""]}, {"refused": []},
                {"api_error": ["(unclosed"]}):
        with pytest.raises(TakError):
            provider_rules(bad)
