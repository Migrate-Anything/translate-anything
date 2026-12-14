"""Read TypeScript diagnostics, Node test results, lexical constructs, dependencies, and forbidden directives."""

import json
import shutil
import subprocess

import pytest
from conftest import make_ws
from helpers.core import lex
from helpers.flow import put

TSC, NODE = shutil.which("tsc"), shutil.which("node")
needs_tsc = pytest.mark.skipif(not (TSC and NODE), reason="no `tsc`/`node` on PATH (source ~/.local/opt/toolchains.env)")

PKG = '{"name": "calc", "version": "1.0.0", "private": true, "main": "dist/calc.js"}\n'
TSCONFIG = json.dumps({"compilerOptions": {"strict": True, "noEmitOnError": True, "declaration": True,
                                           "target": "ES2022", "module": "commonjs", "rootDir": "src",
                                           "outDir": "dist", "types": []}, "include": ["src"]})
TSCONFIG_TEST = json.dumps({"extends": "./tsconfig.json",
                            "compilerOptions": {"rootDir": ".", "noEmit": True, "declaration": False},
                            "include": ["src", "test/**/*.ts", "**/*.test.ts"]})
CALC_BAD = """export function add(a: number, b: number): number {
  return a + b + undefinedThing;
}

export function sub(a: number, b: number): number {
  const s: string = 1;
  return a - b;
}
"""
CALC_OK = "export function add(a: number, b: number): number {\n  return a + b;\n}\n"
UTIL = "export function f(): number {\n  return 1;\n}\n"
# a std_only run has no @types/node: the tests declare what they use of Node, by hand
NODE_TEST_DTS = """declare module "node:test" {
  export function test(name: string, a: unknown, b?: unknown): void;
  export function describe(name: string, fn: () => void): void;
  export function it(name: string, fn: () => unknown): void;
}
declare module "node:assert/strict" {
  const assert: { equal(a: unknown, b: unknown, msg?: string): void };
  export = assert;
}
"""
CALC_TEST = """import { test, describe, it } from "node:test";
import assert = require("node:assert/strict");
import { f } from "../src/util";

test("f is one", () => { assert.equal(f(), 1); });
test("bad", () => { assert.equal(f(), 2, "want 2"); });
describe("grp", () => {
  it("inner", () => {});
  it("inner two", () => { throw new Error("inner broke"); });
});
test("skip me", { skip: true }, () => {});
test("later", { todo: true }, () => { throw new Error("not yet"); });
"""
CRASH_TEST = 'throw new Error("load boom");\nexport {};\n'


@pytest.fixture
def tsws(tmp_path):
    """tiny-js to the kit's real TypeScript target (profiles/, not the tests' fake ones)."""
    return make_ws(tmp_path, "tiny-js", "js-ts", sets=(), docs=None, kit_profiles=True, analyzed=False)


@needs_tsc
def test_a_tsc_error_belongs_to_its_file(tsws):
    from tak.testing.target.targetbuild import build
    put(tsws, {"package.json": PKG, "tsconfig.json": TSCONFIG, "src/calc.ts": CALC_BAD, "src/util.ts": UTIL})
    bad = build(tsws, files=["src/calc.ts"])
    assert not bad["ok"] and not bad["scope_ok"]
    assert len(bad["errors_in_scope"]) == 2 and any("TS2304" in e and "undefinedThing" in e
                                                    for e in bad["errors_in_scope"])
    other = build(tsws, files=["src/util.ts"])           # a sibling's broken file does not block this unit
    assert other["scope_ok"] and other["errors_elsewhere"] == 2
    put(tsws, {"src/calc.ts": CALC_OK})
    assert build(tsws)["ok"]
    put(tsws, {"tsconfig.test.json": TSCONFIG_TEST, "test/t.test.ts": 'const n: number = "x";\nexport {};\n'})
    got = build(tsws, files=["test/t.test.ts"])         # the check reads the tests too
    assert not got["ok"] and len(got["errors_in_scope"]) == 1


@needs_tsc
def test_a_node_test_round_reads_each_test_and_a_file_that_does_not_load(tsws):
    from tak.testing.translated.tests import run_tests
    put(tsws, {"package.json": PKG, "tsconfig.json": TSCONFIG, "tsconfig.test.json": TSCONFIG_TEST,
               "src/util.ts": UTIL, "test/node-test.d.ts": NODE_TEST_DTS, "test/calc.test.ts": CALC_TEST})
    (tsws.tak / "tests").mkdir(parents=True, exist_ok=True)
    d = run_tests(tsws, 0)
    got = {t["name"]: t for t in d["tests"]}
    assert set(got) == {"f is one", "bad", "grp > inner", "grp > inner two"}
    assert {t["path"] for t in d["tests"]} == {"test/calc.test.ts"}     # the file the agents edit, not .tak-test/
    assert got["f is one"]["status"] == "pass" and got["grp > inner"]["status"] == "pass"
    assert got["bad"]["status"] == "fail" and "want 2" in got["bad"]["stdout"]
    assert got["grp > inner two"]["status"] == "fail" and "inner broke" in got["grp > inner two"]["stdout"]
    assert (d["total"], d["passed"], d["failed"]) == (6, 2, 2)     # a skip and a todo: not explained, not passed
    assert sorted(d["ignored_unexplained"]) == ["later", "skip me"] and "build_error" not in d
    # a test file that throws when it loads: the round says so, the other file's tests still count
    put(tsws, {"test/crash.test.ts": CRASH_TEST})
    d = run_tests(tsws, 1)
    assert "crash.test" in d["build_error"] and "load boom" in d["build_error"] and len(d["tests"]) == 4


def test_junit_of_other_runners_and_cut_reports():
    """The reader is JUnit's, not Node's: Maven Surefire's class-per-suite form reads the same way; a report cut
    short keeps the cases it got; failures the cases do not name (Node's summary) still fail the round."""
    from tak.testing.translated.junit import parse_junit
    maven = """<?xml version="1.0"?>
<testsuite name="com.x.CalcTest" tests="4" failures="1" errors="1" skipped="1">
  <testcase name="adds" classname="com.x.CalcTest" time="0.01"/>
  <testcase name="subs" classname="com.x.CalcTest"><failure message="expected 1">trace</failure></testcase>
  <testcase name="divs" classname="com.x.CalcTest"><error type="ArithmeticException">by zero</error>
    <system-out>dividing</system-out></testcase>
  <testcase name="later" classname="com.x.CalcTest"><skipped/></testcase>
</testsuite>"""
    d = parse_junit(maven)
    got = {t["name"]: t for t in d["tests"]}
    assert set(got) == {"adds", "subs", "divs"} and got["adds"]["path"] == "com.x.CalcTest"
    assert got["subs"]["status"] == "fail" and "expected 1" in got["subs"]["stdout"]
    assert got["divs"]["status"] == "fail" and "by zero" in got["divs"]["stdout"] and "dividing" in got["divs"]["stdout"]
    assert d["ignored_names"] == ["later"] and (d["total"], d["passed"]) == (3, 1)
    cut = maven[:maven.index('<testcase name="divs"')]
    assert {t["name"] for t in parse_junit(cut)["tests"]} == {"adds", "subs"}
    node = ('<testsuites>\n<testsuite name="parent" tests="1" failures="0"><testcase name="sub" classname="test" '
            'file="/r/a.test.js"/></testsuite>\n<!-- fail 1 -->\n<!-- cancelled 0 -->\n</testsuites>')
    d = parse_junit(node)
    assert d["tests"][0]["name"] == "parent > sub" and d["failed"] == 1 and d["total"] == 2
    assert parse_junit("no tests here")["total"] == 0


def test_the_js_stripper_reads_strings_regexes_and_templates():
    from tak.core import lexical
    code = ("const url = 'http://x/y'; const a = 1;\n"
            "const q = s.split(/\"/); const b = 2;\n"
            "const t = `text // ${throw null} more`;\n"
            "const c = x / y / z; // throw null\n"
            "function f() { return /a\\/b[/]/g.test(s); }\n"
            "const msg = \"throw null\" + 'throw null';\n"
            "/* throw null\n   still */ const d = 3;\n"
            "const n = `a ${`b ${c} d`} e ${ {k: 1}.k }`; const e = 4;\n")
    out = lexical.strip(code, lex("js"))
    assert out.count("\n") == code.count("\n")
    for kept in ["const a = 1", "const b = 2", "const c = x / y / z", "return / /.test(s)", "const d = 3",
                 "const e = 4", "${throw null}", "${c}", "{k: 1}.k"]:
        assert kept in out, (kept, out)
    assert out.count("throw null") == 1                 # the template's code only: not the strings, not comments
    assert "http" not in out and "text" not in out


def test_ts_forbidden_comments_and_stubs(tsws):
    from tak.phases.build.verify import file_problems, with_advice
    put(tsws, {"src/a.ts": "// @ts-nocheck\nexport const a = 1;\n",
               "src/b.ts": "// @ts-expect-error: the source passes a string here\nexport const b: number = f('x');\n",
               "src/c.ts": "export function c(): number {\n  throw null; // tak: todo\n}\n",
               "src/d.ts": "export const d = 'throw null';\n"})
    probs = with_advice(file_problems, tsws, ["src/a.ts", "src/b.ts", "src/c.ts", "src/d.ts"], allow_stubs=False)
    assert any("src/a.ts" in p and "@ts-nocheck" in p for p in probs)
    assert any("src/c.ts" in p and "stub marker" in p for p in probs)
    assert not any("src/b.ts" in p or "src/d.ts" in p for p in probs)


def test_installed_packages_and_build_output_are_not_code(tsws):
    from tak.run.codefiles import production_files
    put(tsws, {"src/a.ts": "export const a = 1;\n", "src/lib/b.mts": "export const b = 1;\n",
               "node_modules/x/index.d.ts": "export {};\n", "packages/p/node_modules/y/y.ts": "export {};\n",
               "dist/a.d.ts": "export {};\n", ".tak-test/test/t.test.ts": "x\n", "test/t.test.ts": "x\n",
               "test/helper.ts": "x\n", "src/a.test.ts": "x\n"})
    got = sorted(str(p.relative_to(tsws.target)) for p in production_files(tsws))
    assert got == ["src/a.ts", "src/lib/b.mts"]


def test_std_only_finds_npm_packages(tsws):
    from tak.run import targetpkgs
    put(tsws, {"package.json": '{"name": "x", "dependencies": {}, "devDependencies": {}}\n', "src/a.ts": "x\n"})
    assert targetpkgs.foreign_packages(tsws, tsws.target) == []
    put(tsws, {"package.json": json.dumps({"name": "x", "dependencies": {"chalk": "^5.0.0", "own": "file:./own"},
                                           "devDependencies": {"@types/node": "^22.0.0", "ws": "workspace:*"},
                                           "peerDependencies": {"react": "*"}}),
               "package-lock.json": json.dumps({"lockfileVersion": 3, "packages": {
                   "": {"name": "x"}, "node_modules/chalk": {"version": "5.3.0"},
                   "node_modules/own": {"link": True}, "node_modules/a/node_modules/@s/b": {"version": "1.0.0"}}}),
               "yarn.lock": "# yarn lockfile v1\n\nchalk@^5.0.0:\n  version \"5.3.0\"\n",
               "node_modules/chalk/package.json": "{}\n", "node_modules/.package-lock.json": "{}\n"})
    got = targetpkgs.foreign_packages(tsws, tsws.target)
    for want in ["package.json depends on `chalk`", "package.json depends on `@types/node`",
                 "package.json depends on `react`", "package-lock.json pins `chalk` 5.3.0",
                 "package-lock.json pins `@s/b` 1.0.0", "yarn.lock pins packages"]:
        assert any(want in g for g in got), (want, got)
    assert not any("`own`" in g or "`ws`" in g for g in got)            # the repo's own packages
    assert sum("node_modules/ holds installed packages: ['chalk']" in g for g in got) == 1


def test_the_spike_template_is_a_package_json(tsws):
    # the template is a hint the brief shows (the agent writes the whole spike): still a valid package.json
    man = tsws.profile.target.spike_template.format(name="s", deps='    "@a/c": "~2.0",\n    "b": "^1"')
    assert json.loads(man)["dependencies"] == {"@a/c": "~2.0", "b": "^1"}



def test_the_deps_text_names_the_targets_packages(tsws):
    """DEPS.md and the deps checks call a TS run's packages npm packages, not crates (the profile's pkg_word)."""
    from tak.phases.deps import depsmd
    from tak.source import deps
    lock = {"packages": {}, "facade_packages": {}, "mode": "review", "std_only": True,
            "target_packages": {"chalk": {"version": "^5", "features": [], "default_features": True, "used_by": ["x"]}}}
    md = depsmd.render(tsws, lock, False)
    assert "1 npm packages" in md and "allows no npm package at all" in md and "## Allowed npm packages" in md
    assert "crate" not in md.lower()
    errs = deps.validate_decision({"dep": "x", "category": "library", "strategy": "swap", "packages": [{"name": "y"}]},
                                  {"name": "x", "surface": []}, True, tsws.profile.target.pkg_word)
    assert any("each npm package needs a name and a version" in e for e in errs)
    assert any("this run allows no npm package (std_only)" in e for e in errs)

@needs_tsc
def test_the_parser_reads_real_typescript(tmp_path):
    """The definitions and empty bodies the plan and review checks look for, on code tsc accepts under strict."""
    from helpers.core import parsed
    code = """export interface Options {
  depth: number;
  name?: string;
}

export type Kind = "a" | "b";

export enum Color {
  Red,
}

export const MAX = 10;

export class Lexer {
  private pos = 0;
  readonly src: string;

  constructor(src: string) {
    this.src = src;
  }

  next(
    skip: number,
  ): number {
    this.pos += skip;
    return this.pos;
  }

  static make(): Lexer {
    return new Lexer("");
  }

  empty(): void {}
}

export function parse(text: string): Lexer {
  return new Lexer(text);
}

export function nothing(): void {}

export const arrow = (x: number): number => x + 1;

export const emptyArrow = (): void => {};

export namespace Space {
  export const k = 1;
}
"""
    f = tmp_path / "lexer.ts"
    f.write_text(code)
    r = subprocess.run([TSC, "--strict", "--noEmit", "--target", "ES2022", str(f)],
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stdout
    items = parsed("ts", code, "lexer.ts")
    assert {"Options", "depth", "name", "Kind", "Color", "MAX", "Lexer", "pos", "src", "next", "make", "empty",
            "parse", "nothing", "arrow", "emptyArrow", "Space"} <= set(items)
    assert "Missing" not in items
    for n in ["nothing", "empty", "emptyArrow"]:
        assert any(it["empty"] for it in items[n]), n
    for n in ["parse", "next", "arrow", "make"]:
        assert not any(it["empty"] for it in items[n]), n


# ----: what TS code defines, asked of the TypeScript compiler's parser (profiles/targets/ts/symbols/)

TS_ITEMS = """export class A {
  fmt(): string {
    const s = "a";
    return s + "b";
  }
}

export class B {
  fmt(): string {
    // nothing yet
  }
}

export function calls(): number {
  let total = 0;
  total = helper(1);
  return total;
}

export const later = (x: number): void => {};

export function g(a: number): void;
export function g(a: string): void;
export function g(a: any): void {
  console.log(a);
}
"""


@needs_tsc
def test_ts_items_come_from_the_compilers_parser_not_the_regex(tsws):
    """The regex took a local variable (`let total`) and an assignment at the start of a line (`total = ..`) for a
    definition, and one `fmt` of two classes for both; the
    table of the compiler's parser gives each item with its class, an arrow function as a function, the overload
    signatures as items with no body. A test file is read; a file that does not parse reads the regexes."""

    from tak.testing.target import symbols
    from tak.testing.target.review import fn_body_lines
    from tak.testing.target.symbols import Defs, defines, file_items
    symbols._MEMO.clear()
    put(tsws, {"src/items.ts": TS_ITEMS, "test/items.test.ts": 'import { calls } from "../src/items";\n'
               'function check(): void {\n  calls();\n}\n', "src/bad.ts": "export class C {\n  m(): number {\n    const x = 1;\n    return x;\n  }\n}\n"
               "export function broken( {\n"})
    d = Defs(tsws)
    assert d.by == "symbols", d.by
    # a local variable, assigned at the start of a line: no definition
    assert not defines(tsws, "src/items.ts", "total", d) and defines(tsws, "src/items.ts", "calls", d)
    assert not defines(tsws, "src/items.ts", "helper", d)
    # two `fmt`: each by its class, B's empty (a comment is no code), A's not hidden by it
    a, = d.items("src/items.ts", "A.fmt")
    b, = d.items("src/items.ts", "B::fmt")
    assert (a["parent"], b["parent"]) == ("A", "B")
    assert d.body(b) == (2, True) and d.body(a) == (4, False)
    assert fn_body_lines(tsws, "src/items.ts", "B.fmt", d) == 2 and fn_body_lines(tsws, "src/items.ts", "fmt", d) == 4
    # an arrow function is a function, and empty
    later, = d.items("src/items.ts", "later", kind="fn")
    assert d.body(later)[1] is True
    # overloads: two signatures with no body and the implementation; none is empty, the size is the body's
    gs = d.items("src/items.ts", "g", kind="fn")
    assert len(gs) == 3 and [d.body(x)[1] for x in gs] == [None, None, False]
    assert fn_body_lines(tsws, "src/items.ts", "g", d) == 3
    # a test file is read; a file that does not parse reads the parser, and the receipt says which
    assert defines(tsws, "test/items.test.ts", "check", d)
    assert not d.covered("src/bad.ts") and fn_body_lines(tsws, "src/bad.ts", "C.m", d) == 4
    assert d.receipt() == {"defs_by": "symbols", "defs_by_syntax": ["src/bad.ts"]}
    assert {(i["name"], i["parent"]) for i in file_items(tsws, "src/items.ts")["items"]} >= {("fmt", "A"), ("fmt", "B")}
