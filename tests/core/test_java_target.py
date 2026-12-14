"""Build and test Java using the JDK and the bundled JUnit-style runner; check lexical rules and dependencies."""

import json
import shutil
import subprocess

import pytest
import tomllib
from conftest import ROOT, configure, make_ws
from helpers.flow import put

JAVAC, JAVA = shutil.which("javac"), shutil.which("java")
needs_java = pytest.mark.skipif(not (JAVAC and JAVA), reason="no JDK on PATH (source ~/.local/opt/toolchains.env)")
# JDK 24 and later have no security manager: there the runner cannot turn a test's System.exit into a failure, and
# the exit ends the round (profiles/targets/java/target.toml says so), so the exit test is only run where it can be
EXIT_FAILS = bool(JAVA) and subprocess.run([JAVA, "-Djava.security.manager=allow", "-version"], capture_output=True,
                                           check=False).returncode == 0

MODULE = "module org.calc {\n    exports org.calc;\n}\n"
CALC_BAD = """package org.calc;

public final class Calc {
    private Calc() {
    }

    public static int add(int a, int b) {
        return a + b + undefinedThing;
    }

    public static int sub(int a, int b) {
        String s = 1;
        return a - b;
    }
}
"""
CALC_OK = """package org.calc;

public final class Calc {
    private Calc() {
    }

    public static int add(int a, int b) {
        return a + b;
    }

    static int secret() {
        return 7;
    }
}
"""
UTIL = "package org.calc;\n\nfinal class Util {\n    private Util() {\n    }\n\n    static int one() {\n        return 1;\n    }\n}\n"
CHECK = """package org.calc;

final class Check {
    private Check() {
    }

    static void eq(int want, int got, String what) {
        if (want != got) {
            throw new AssertionError(what + ": want " + want + ", got " + got);
        }
    }
}
"""
CALC_TEST = """package org.calc;

public class CalcTest {
    private int base;

    public void setUp() {
        base = 1;
    }

    public void testAdd() {
        Check.eq(3, Calc.add(base, 2), "1+2");
    }

    public void testSecret() {
        Check.eq(7, Calc.secret(), "package-private");
    }

    public void testBad() {
        Check.eq(3, Calc.add(1, 1), "want 3");
    }

    public void testBoom() {
        throw new IllegalStateException("boom");
    }

    public void testExit() {
        System.exit(3);
    }

    public void helper() {
        throw new AssertionError("not a test");
    }

    public static class EdgeTest {
        public void testZero() {
            Check.eq(0, Calc.add(0, 0), "0+0");
        }
    }
}
"""
BROKEN_TEST = "package org.calc;\n\npublic class BrokenTest {\n    public void testNo() {\n        Calc.nothere();\n    }\n}\n"


@pytest.fixture
def jws(tmp_path):
    """tiny-c to the kit's real Java target (profiles/, not the tests' fake ones)."""
    return make_ws(tmp_path, "tiny-c", "c-java", sets=(), kit_profiles=True, analyzed=False)


MAIN = "src/main/java/org/calc/"
TESTS = "src/test/java/org/calc/"


@needs_java
def test_a_javac_error_belongs_to_its_file(jws):
    from tak.testing.target.targetbuild import build
    put(jws, {"src/main/java/module-info.java": MODULE, MAIN + "Calc.java": CALC_BAD, MAIN + "Util.java": UTIL})
    bad = build(jws, files=[MAIN + "Calc.java"])
    assert not bad["ok"] and not bad["scope_ok"]
    assert len(bad["errors_in_scope"]) == 2 and any("undefinedThing" in e for e in bad["errors_in_scope"])
    other = build(jws, files=[MAIN + "Util.java"])          # a sibling's broken file does not block this unit
    assert other["scope_ok"] and other["errors_elsewhere"] == 2
    put(jws, {MAIN + "Calc.java": CALC_OK})
    assert build(jws)["ok"]
    put(jws, {TESTS + "BrokenTest.java": BROKEN_TEST})
    got = build(jws, files=[TESTS + "BrokenTest.java"])     # the check reads the tests too
    assert not got["ok"] and len(got["errors_in_scope"]) == 1 and "nothere" in got["errors_in_scope"][0]


@needs_java
def test_a_runner_round_reads_each_test_and_a_file_that_does_not_compile(jws):
    from tak.testing.translated.tests import run_tests
    exit_test = "    public void testExit() {\n        System.exit(3);\n    }\n\n"
    assert exit_test in CALC_TEST
    put(jws, {"src/main/java/module-info.java": MODULE, MAIN + "Calc.java": CALC_OK,
              TESTS + "Check.java": CHECK, TESTS + "CalcTest.java": CALC_TEST if EXIT_FAILS else
              CALC_TEST.replace(exit_test, "")})
    (jws.tak / "tests").mkdir(parents=True, exist_ok=True)
    d = run_tests(jws, 0)
    got = {t["name"]: t for t in d["tests"]}
    exits = {"testExit"} if EXIT_FAILS else set()
    assert set(got) == {"testAdd", "testSecret", "testBad", "testBoom", "EdgeTest > testZero"} | exits
    assert {t["path"] for t in d["tests"]} == {TESTS + "CalcTest.java"}      # the file the agents edit
    assert sorted(n for n, t in got.items() if t["status"] == "pass") == ["EdgeTest > testZero", "testAdd",
                                                                        "testSecret"]
    assert "want 3" in got["testBad"]["stdout"] and "boom" in got["testBoom"]["stdout"]
    if EXIT_FAILS:
        assert got["testExit"]["status"] == "fail"       # System.exit fails the test, the round goes on
    assert (d["total"], d["passed"], d["failed"]) == (5 + len(exits), 3, 2 + len(exits)) and "build_error" not in d
    # a test file that does not compile: the round says so, the other file's tests still count
    put(jws, {TESTS + "BrokenTest.java": BROKEN_TEST})
    d = run_tests(jws, 1)
    assert "BrokenTest.java" in d["build_error"] and "nothere" in d["build_error"] and d["total"] == 5 + len(exits)
    # the program does not compile: no test runs, the round has a build error
    put(jws, {MAIN + "Calc.java": CALC_BAD})
    d = run_tests(jws, 2)
    assert d["total"] == 0 and "undefinedThing" in d["build_error"]


@needs_java
def test_the_runner_stops_a_test_that_hangs(tmp_path):
    import subprocess
    t = tmp_path / "t"
    (t / "src/test/java").mkdir(parents=True)
    (t / "main").mkdir()
    (t / "src/test/java/SlowTest.java").write_text(
        "public class SlowTest {\n    public void testSlow() throws Exception {\n        Thread.sleep(60000);\n"
        "    }\n\n    public void testFast() {\n    }\n}\n")
    r = subprocess.run([JAVA, str(ROOT / "profiles/targets/java/runner/TakTest.java"), "--classes", "main",
                        "--tests", "src/test/java", "--out", "out", "--timeout", "1"], cwd=t, capture_output=True,
                       text=True, timeout=120, check=False)
    from tak.testing.translated.junit import parse_junit
    d = parse_junit(r.stdout)
    got = {x["name"]: x["status"] for x in d["tests"]}
    assert got == {"testSlow": "fail", "testFast": "pass"} and "longer than 1 s" in r.stdout


def test_std_only_finds_java_modules_and_jars_from_outside(jws):
    from tak.run import targetpkgs
    put(jws, {"src/main/java/module-info.java": "module org.calc {\n    requires java.logging;\n"
                                                 "    requires static jdk.unsupported; // requires com.fake;\n"
                                                 "    exports org.calc;\n}\n",
              MAIN + "Calc.java": CALC_OK, ".tak-build/classes/x.jar": "", ".tak-test/y.jar": ""})
    assert targetpkgs.foreign_packages(jws, jws.target) == []
    put(jws, {"src/main/java/module-info.java": "module org.calc {\n    requires transitive com.google.gson;\n"
                                                 "    requires java.base;\n    exports org.calc;\n}\n",
              "lib/guava.jar": "", "tools/m/x.jmod": ""})
    got = targetpkgs.foreign_packages(jws, jws.target)
    assert any("module-info.java depends on `com.google.gson`" in g for g in got), got
    assert any(g.startswith("lib/guava.jar") for g in got) and any(g.startswith("tools/m/x.jmod") for g in got)
    assert not any("java.base" in g or ".tak-" in g for g in got)
    # a unit's own manifest (by its name, in any folder) is read by the allowed-packages check
    from tak.phases.build.verify import dep_problems, with_advice
    from tak.units.plan import Unit
    configure(jws, std_only=True)
    u = Unit(id="calc", kind="impl", node="calc", owned_files=["src/main/java/module-info.java"])
    assert any("com.google.gson" in p for p in with_advice(dep_problems, jws, u))   # advice: the user's contract


def test_c_go_and_java_comments_end_at_the_first_close_rust_nests():
    from tak.core.lexical import strip
    from tak.profiles.pairs import Side, target_of
    t = {n: target_of(tomllib.loads((ROOT / f"profiles/targets/{n}/target.toml").read_text()),
                      ROOT / f"profiles/targets/{n}/target.toml") for n in ("rust", "go", "java")}
    code = "/* files in dir/* */ int x = 1;\nthrow null;"
    c = tomllib.loads((ROOT / "profiles/langs/c/lang.toml").read_text())["source"]
    for side in (t["go"], t["java"], Side(lang="c", exts=[".c"], lexical=c["lexical"])):
        assert strip(code, side) == "  int x = 1;\nthrow null;".replace("  int", " int")
    assert strip("a /* x /* y */ z */ b", t["rust"]) == "a  b"
    # a Java text block: its quotes and slashes are text, the code after it is code
    tb = 'String s = """\n  "quoted" // not a comment\n  throw null;\n  """;\nthrow null;'
    got = strip(tb, t["java"])
    assert got.count("throw null") == 1 and "quoted" not in got and got.count("\n") == 4
    # names.py reads the declarations of Java sources the same way
    from tak.core import lexical
    assert "quoted" not in lexical.noise(tb, t["java"])
    assert not t["java"].lexical["nested"] if "nested" in t["java"].lexical else True
    assert t["rust"].lexical["nested"]


def test_build_output_and_tests_are_not_code_and_the_descriptor_has_no_metadata(jws):
    from tak.run.codefiles import production_files
    from tak.source import materials
    put(jws, {"src/main/java/module-info.java": MODULE, MAIN + "Calc.java": CALC_OK,
              "src/drivers/java/org/calc/tool/Main.java": "x\n", ".tak-build/gen/G.java": "x\n",
              ".tak-test/main/T.java": "x\n", TESTS + "CalcTest.java": "x\n"})
    got = sorted(str(p.relative_to(jws.target)) for p in production_files(jws))
    assert got == ["src/drivers/java/org/calc/tool/Main.java", "src/main/java/module-info.java", MAIN + "Calc.java"]
    assert not materials.has_manifest(jws)          # no unit copies a description into module-info.java


def test_a_kept_c_suite_for_java_passes_and_the_cards_are_a_hint(jws):
    """Treat missing boundary cards as advice; allow the boundary designer to choose an implementation."""
    from helpers.analyze import ROLES, SUITES, answer

    from tak.cli import main
    from tak.source import analyze
    jws.state["analyze"] = {}
    jws.state["phase"] = "analyze"
    jws.save()
    jws._state = None
    kept = {"suites": [{**SUITES["suites"][0], "strategy": "keep", "runner": ["cc"]}]}
    answer(jws, ROLES, kept)
    rc = jws.receipt("analyze", analyze.base.UID)
    assert rc["ok"] and not rc["errors"]
    assert main(["brief", "analyze", "analyze", "--ws", str(jws.root)]) == 0
    hint = (jws.tak / "hints" / "analyze" / "analyze.json").read_text()
    assert "analyze.boundary_cards" in hint and "no notes for java" in hint


@needs_java
def test_the_parser_reads_real_java(tmp_path):
    """The definitions and empty bodies the plan and review checks look for, on code javac accepts."""
    import re
    import subprocess

    from helpers.core import parsed
    t = tomllib.loads((ROOT / "profiles/targets/java/target.toml").read_text())["target"]
    code = """package org.calc;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

public abstract class ZStream {
    public byte[] nextIn;
    public int availIn, availOut = 0, totalIn;
    public String msg = null;
    protected long adler;
    private static final int[] TABLE = new int[256];
    Map<String, List<Integer>> cache = new HashMap<>();

    public static <T extends Comparable<T>> T max(T a, T b) {
        return a.compareTo(b) >= 0 ? a : b;
    }

    @Deprecated
    public synchronized int deflate(int flush) throws java.io.IOException {
        int n = compute(flush);
        foo(n,
            flush);
        return n;
    }

    private int compute(int f) {
        return f;
    }

    private void foo(int a, int b) {
    }

    ZStream() {
    }

    void noop() {}

    public enum Strategy {
        FILTERED,
        HUFFMAN_ONLY(2),
        RLE;

        Strategy() {
        }

        Strategy(int x) {
        }
    }

    record Pair(int a, int b) {}
}
"""
    p = tmp_path / "org/calc/ZStream.java"
    p.parent.mkdir(parents=True)
    p.write_text(code)
    r = subprocess.run([JAVAC, "-d", str(tmp_path / "out"), str(p)], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    items = parsed("java", code, "ZStream.java")
    assert {"ZStream", "nextIn", "availIn", "availOut", "totalIn", "msg", "adler", "TABLE", "cache", "max",
            "deflate", "compute", "noop", "Strategy", "FILTERED", "HUFFMAN_ONLY", "RLE", "Pair"} <= set(items)
    assert "flush" not in items                  # a call's argument: no definition
    empty = {n for n in ["noop", "foo", "ZStream", "deflate", "max", "compute"]
             if any(it["empty"] for it in items.get(n, []) if it["kind"] == "fn")}
    assert empty == {"noop", "foo", "ZStream"}
    diag = re.compile(t["diag_regex"], re.MULTILINE)
    m = diag.search("src/main/java/org/calc/A.java:12: error: cannot find symbol\n")
    assert m and m["file"] == "src/main/java/org/calc/A.java" and m["line"] == "12" and m["text"] == "cannot find symbol"
    assert json.loads(json.dumps(t["test_filter"]))["one"] == "{path}#{name}"


# ----: what Java code defines, asked of the JDK's parser (profiles/targets/java/symbols/)

JAVA_ITEMS = """package org.calc;

public class Items {
    int a, b;

    public Items() {
        a = 1;
    }

    static class A {
        String fmt() {
            String s = "a";
            return s + "b";
        }
    }

    static class B {
        void fmt() {
            // nothing yet
        }
    }

    int calls() {
        int total = helper(1,
            2);
        return total;
    }

    static int apply(int x) {
        return apply(x, false);
    }

    static int apply(int x, boolean strict) {
        int y = x;
        if (strict) {
            y = -y;
        }
        return y;
    }

    void put(int x) {
        a = x;
    }

    void put(String s) {
    }

    enum Color { RED, GREEN { int v() { return 1; } } }
}
"""


@needs_java
def test_java_items_come_from_the_jdks_parser_not_the_regex(jws):
    """The regex took a local variable (`int total = ..`) for a definition, and one `fmt` of two classes for both; javac's parser gives each item with its class, a constructor under its class's name,
    each field of `int a, b;`, enum constants. Overloads keep today's rule: an empty one counts as empty, the
    longest is the size. A file that does not parse reads the regexes."""

    from tak.testing.target import symbols
    from tak.testing.target.review import fn_body_lines
    from tak.testing.target.symbols import Defs, defines
    symbols._MEMO.clear()
    f = MAIN + "Items.java"
    put(jws, {f: JAVA_ITEMS, TESTS + "ItemsTest.java": "package org.calc;\n\npublic class ItemsTest {\n"
              "    public void testCalls() {\n        new Items().calls();\n    }\n}\n",
              MAIN + "Bad.java": "package org.calc;\n\nclass Bad {\n    void broken( {\n}\n"})
    d = Defs(jws)
    assert d.by == "symbols", d.by
    assert not defines(jws, f, "total", d) and defines(jws, f, "calls", d)
    a, = d.items(f, "A::fmt")
    b, = d.items(f, "B.fmt")
    assert (a["parent"], b["parent"]) == ("A", "B")
    assert d.body(b) == (2, True) and d.body(a) == (4, False)
    assert fn_body_lines(jws, f, "B::fmt", d) == 2 and fn_body_lines(jws, f, "fmt", d) == 4
    # a constructor is a fn named after its class; both fields of one declaration; enum constants
    assert [it["kind"] for it in d.items(f, "Items::Items")] == ["fn"]
    assert sorted(it["kind"] for it in d.items(f, "Items")) == ["fn", "type"]
    assert {it["parent"] for it in d.items(f, "b")} == {"Items"}
    assert {(it["kind"], it["parent"]) for n in ("RED", "GREEN") for it in d.items(f, n)} == {("variant", "Color")}
    # overloads: the size is the longest; an empty one is empty
    assert fn_body_lines(jws, f, "apply", d) == 7
    assert [d.body(x)[1] for x in d.items(f, "put", kind="fn")] == [False, True]
    # a test file is read; a file that does not parse reads the parser
    assert defines(jws, TESTS + "ItemsTest.java", "testCalls", d)
    assert not d.covered(MAIN + "Bad.java") and defines(jws, MAIN + "Bad.java", "Bad", d)
    assert d.receipt()["defs_by_syntax"] == [MAIN + "Bad.java"]
