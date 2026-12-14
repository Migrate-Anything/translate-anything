"""Exercise the bundled target test runners against their supported language toolchains."""
import json
import os
import shutil
import subprocess

import pytest
from conftest import ROOT

from tak.testing.translated.junit import parse_junit

T = ROOT / "profiles" / "targets"


def _put(root, files):
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)


def _run(cmd, cwd, env=None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=900, check=False,
                          env={**os.environ, **env} if env else None)


def _check(out, good, bad, names):
    """The round: `good`'s tests read with their status, `bad` a file that did not load; the list: every test passing
    (none ran), the broken file reported too."""
    d = parse_junit(out.stdout)
    got = {(t["path"], t["name"]): t["status"] for t in d["tests"]}
    assert got == {(good, n): s for n, s in names.items()}, (got, out.stderr[-2000:])
    assert [b["path"] for b in d.get("load_errors") or []] == [bad]
    return d


CASES = {
    "python": {
        "tool": "python3",
        "files": {"calc.py": "def add(a, b):\n    return a + b\n",
                  "tests/test_a.py": ("import unittest\n\nfrom calc import add\n\n\nclass ATest(unittest.TestCase):\n"
                                      "    def test_ok(self):\n        self.assertEqual(add(1, 2), 3)\n\n"
                                      "    def test_no(self):\n        self.assertEqual(add(1, 1), 3)\n"),
                  "tests/test_b.py": "def test_x(:\n    pass\n"},
        "cmd": lambda: ["python3", str(T / "python/runner/tak_unittest.py"), "--tests", "tests"],
        "good": "tests/test_a.py", "bad": "tests/test_b.py",
        "names": {"ATest > test_ok": "pass", "ATest > test_no": "fail"},
    },
    "ruby": {
        "tool": "ruby",
        "files": {"lib/calc.rb": "module Calc\n  def self.add(a, b) = a + b\nend\n",
                  "test/a_test.rb": ('require "minitest/autorun"\nrequire "calc"\n\nclass ATest < Minitest::Test\n'
                                     "  def test_ok\n    assert_equal 3, Calc.add(1, 2)\n  end\n\n"
                                     "  def test_no\n    assert_equal 3, Calc.add(1, 1)\n  end\nend\n"),
                  "test/b_test.rb": "class BTest < Minitest::Test\n  def test_x\n    1 +\n  end\n"},
        "cmd": lambda: ["ruby", str(T / "ruby/runner/tak_test.rb"), "--tests", "test"],
        "good": "test/a_test.rb", "bad": "test/b_test.rb",
        "names": {"ATest > test_ok": "pass", "ATest > test_no": "fail"},
    },
    "zig": {
        "tool": "zig",
        "files": {"build.zig.zon": '.{\n    .name = .calc,\n    .version = "0.1.0",\n    .paths = .{""},\n}\n',
                  "src/root.zig": "pub fn add(a: i64, b: i64) i64 {\n    return a + b;\n}\n",
                  "tests/a_test.zig": ('const std = @import("std");\nconst calc = @import("calc");\n\n'
                                       'test "ok" {\n    try std.testing.expectEqual(@as(i64, 3), calc.add(1, 2));\n}\n\n'
                                       'test "no" {\n    try std.testing.expectEqual(@as(i64, 3), calc.add(1, 1));\n}\n'),
                  "tests/b_test.zig": 'const calc = @import("calc");\n\ntest "x" {\n    _ = calc.nothing_here;\n}\n'},
        "cmd": lambda: ["python3", str(T / "zig/runner/tak_zig.py"), "--tests", "tests"],
        "good": "tests/a_test.zig", "bad": "tests/b_test.zig",
        "names": {"ok": "pass", "no": "fail"},
    },
    "c": {
        "tool": "cc",
        "files": {"src/calc.c": "int add(int a, int b) { return a + b; }\n",
                  "src/calc.h": "int add(int a, int b);\n",
                  "tests/test_a.c": ('#include <assert.h>\n#include "calc.h"\n\nvoid test_ok(void) { assert(add(1, 2) == 3); }\n'
                                     "void test_no(void) { assert(add(1, 1) == 3); }\n"),
                  "tests/test_b.c": '#include "calc.h"\n\nvoid test_x(void) { nothing_here(1 +); }\n'},
        "cmd": lambda: ["python3", str(T / "c/runner/tak_ctest.py"), "--cc", "cc", "--std", "c11", "--exts", ".c",
                        "--tests", "tests"],
        "good": "tests/test_a.c", "bad": "tests/test_b.c",
        "names": {"test_ok": "pass", "test_no": "fail"},
    },
    "php": {
        "tool": "php",
        "files": {"src/Calc.php": "<?php\nfinal class Calc\n{\n    public static function add(int $a, int $b): int\n"
                                  "    {\n        return $a + $b;\n    }\n}\n",
                  "tests/ATest.php": ("<?php\nfinal class ATest\n{\n    public function testOk(): void\n    {\n"
                                      "        assert(Calc::add(1, 2) === 3);\n    }\n\n    public function testNo(): void\n"
                                      "    {\n        assert(Calc::add(1, 1) === 3);\n    }\n}\n"),
                  "tests/BTest.php": "<?php\nfinal class BTest\n{\n    public function testX(): void { 1 +; }\n}\n"},
        "cmd": lambda: ["php", str(T / "php/runner/tak_test.php"), "--tests", "tests"],
        "good": "tests/ATest.php", "bad": "tests/BTest.php",
        "names": {"ATest > testOk": "pass", "ATest > testNo": "fail"},
    },
    "dart": {
        "tool": "dart",
        "files": {"pubspec.yaml": "name: calc\nenvironment:\n  sdk: ^3.5.0\n",
                  "lib/calc.dart": "int add(int a, int b) => a + b;\n",
                  "test/a_test.dart": ("import 'package:calc/calc.dart';\n\nvoid testOk() {\n  assert(add(1, 2) == 3);\n}\n\n"
                                       "void testNo() {\n  assert(add(1, 1) == 3);\n}\n"),
                  "test/b_test.dart": "import 'package:calc/calc.dart';\n\nvoid testX() {\n  nothingHere();\n}\n"},
        "cmd": None,
        "good": "test/a_test.dart", "bad": "test/b_test.dart",
        "names": {"testOk": "pass", "testNo": "fail"},
    },
    "csharp": {
        "tool": "dotnet",
        "files": {"src/Calc/Calc.csproj": ('<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n'
                                           "    <TargetFramework>net8.0</TargetFramework>\n  </PropertyGroup>\n</Project>\n"),
                  "src/Calc/Calc.cs": "namespace Calc;\n\npublic static class C\n{\n    public static int Add(int a, int b) => a + b;\n}\n",
                  "tests/ATests.cs": ("public class AssertException : System.Exception\n{\n    public AssertException(string m) : base(m) { }\n}\n\n"
                                      "public class ATests\n{\n    public void TestOk() { if (Calc.C.Add(1, 2) != 3) throw new AssertException(\"no\"); }\n\n"
                                      "    public void TestNo() { if (Calc.C.Add(1, 1) != 3) throw new AssertException(\"want 3\"); }\n}\n"),
                  "tests/BTests.cs": "public class BTests\n{\n    public void TestX() { NothingHere(); }\n}\n"},
        "cmd": lambda: ["python3", str(T / "csharp/runner/tak_dotnet.py"), "--tests", "tests"],
        "good": "tests/ATests.cs", "bad": "tests/BTests.cs",
        "names": {"ATests > TestOk": "pass", "ATests > TestNo": "fail"},
    },
    "kotlin": {
        "tool": "kotlinc",
        "files": {"src/main/kotlin/org/c/Calc.kt": "package org.c\n\nobject Calc {\n    fun add(a: Int, b: Int) = a + b\n}\n",
                  "src/test/kotlin/org/c/ATest.kt": ("package org.c\n\nimport kotlin.test.assertEquals\n\nclass ATest {\n"
                                                     "    fun testOk() = assertEquals(3, Calc.add(1, 2))\n\n"
                                                     "    fun testNo() = assertEquals(3, Calc.add(1, 1))\n}\n"),
                  "src/test/kotlin/org/c/BTest.kt": "package org.c\n\nclass BTest {\n    fun testX() = nothingHere()\n}\n"},
        "cmd": None,                        # the profile's own command: it compiles the program first
        "good": "src/test/kotlin/org/c/ATest.kt", "bad": "src/test/kotlin/org/c/BTest.kt",
        "names": {"testOk": "pass", "testNo": "fail"},
    },
}


def _profile_cmd(target, list_mode):
    import tomllib
    t = tomllib.loads((T / target / "target.toml").read_text())["target"]
    cmd = t["test_list"]["cmd"].replace("{scope}", "") if list_mode else t["test"].replace("{filter}", "")
    return ["sh", "-c", cmd.replace("{target_dir}", str(T / target))]


@pytest.mark.parametrize("target", sorted(CASES))
def test_a_file_that_does_not_load_fails_alone_and_the_list_runs_nothing(target, tmp_path):
    c = CASES[target]
    if not shutil.which(c["tool"]):
        pytest.skip(f"{c['tool']} is not on this machine")
    _put(tmp_path, c["files"])
    cmd = c["cmd"]() if c["cmd"] else _profile_cmd(target, False)
    out = _run(cmd, tmp_path)
    assert out.returncode != 0
    _check(out, c["good"], c["bad"], c["names"])
    lst = _profile_cmd(target, True) if not c["cmd"] else [*c["cmd"](), "--list"]
    out = _run(lst, tmp_path)
    assert out.returncode == 0, out.stderr[-2000:]
    _check(out, c["good"], c["bad"], dict.fromkeys(c["names"], "pass"))
    # one test only, by the id the fixer's filter gives (`<file>#<name>`)
    one = f"{c['good']}#{next(iter(c['names']))}"
    cmd = c["cmd"]() + ["--only", one] if c["cmd"] else ["sh", "-c", _profile_cmd(target, False)[2] + f" --only '{one}'"]
    d = parse_junit(_run(cmd, tmp_path).stdout)
    assert [(t["name"], t["status"]) for t in d["tests"]] == [(next(iter(c["names"])), "pass")]


def _made(d) -> dict:
    """The C runner's last record of what it compiled and what it kept (.tak-test/once.jsonl)."""
    return json.loads((d / ".tak-test" / "c" / "once.jsonl").read_text().splitlines()[-1])


def _status(out) -> dict:
    return {t["name"]: t["status"] for t in parse_junit(out.stdout)["tests"]}


@pytest.mark.skipif(not shutil.which("cc"), reason="cc is not on this machine")
def test_the_c_runner_compiles_again_only_what_changed(tmp_path):
    c = CASES["c"]
    _put(tmp_path, {k: v for k, v in c["files"].items() if k != c["bad"]})
    cmd = c["cmd"]()
    assert _status(_run(cmd, tmp_path)) == {"test_ok": "pass", "test_no": "fail"}
    assert _made(tmp_path) == {**_made(tmp_path), "compiled": 2, "kept": 0}
    assert _status(_run(cmd, tmp_path)) == {"test_ok": "pass", "test_no": "fail"}
    assert (_made(tmp_path)["compiled"], _made(tmp_path)["kept"]) == (0, 2)
    # a header the test reads changes (a macro in it): its test file is compiled again, the program is not
    (tmp_path / "src/calc.h").write_text("int add(int a, int b);\n#define WANT 2\n")
    (tmp_path / "tests/test_a.c").write_text('#include <assert.h>\n#include "calc.h"\n\n'
                                             "void test_ok(void) { assert(add(1, 2) == 3); }\n"
                                             "void test_no(void) { assert(add(1, 1) == WANT); }\n")
    assert _status(_run(cmd, tmp_path)) == {"test_ok": "pass", "test_no": "pass"}
    (tmp_path / "src/calc.h").write_text("int add(int a, int b);\n#define WANT 3\n")     # the header alone
    assert _status(_run(cmd, tmp_path)) == {"test_ok": "pass", "test_no": "fail"}
    assert _made(tmp_path)["compiled"] == 1                   # calc.c does not include calc.h: kept
    # a header beside the test file now shadows src/calc.h: the test file is compiled again with it
    (tmp_path / "tests/calc.h").write_text("int add(int a, int b);\n#define WANT 2\n")
    assert _status(_run(cmd, tmp_path)) == {"test_ok": "pass", "test_no": "pass"}
    # a test round (TAK_FRESH=1) compiles every file
    _run(cmd, tmp_path, {"TAK_FRESH": "1"})
    assert (_made(tmp_path)["compiled"], _made(tmp_path)["kept"]) == (2, 0)


@pytest.mark.skipif(not shutil.which("cc"), reason="cc is not on this machine")
def test_the_c_runner_s_list_of_some_files_compiles_only_those_and_a_broken_program_is_said_each_time(tmp_path):
    c = CASES["c"]
    _put(tmp_path, c["files"])
    out = _run([*c["cmd"](), "--list", "--files", c["good"]], tmp_path)
    assert out.returncode == 0 and _status(out) == {"test_ok": "pass", "test_no": "pass"}
    assert _made(tmp_path)["compiled"] == 2                   # the program and the one test file, not test_b.c
    (tmp_path / "src/calc.c").write_text("int add(int a, int b) { return a + ; }\n")
    for _ in range(2):
        out = _run([*c["cmd"](), "--list", "--files", c["good"]], tmp_path)
        assert "the program does not compile" in out.stdout and "calc.c" in out.stdout


def zig_releases() -> list[str]:
    """Folders that each hold a `zig` of another release, from TAK_ZIGS (joined by `:`): the Zig runner is built by
    whatever release a run has, so it is tried on each. Unset: the `zig` on PATH alone (the test above)."""
    import os
    return [d for d in os.environ.get("TAK_ZIGS", "").split(":") if d]


@pytest.mark.parametrize("folder", zig_releases() or [None])
def test_the_zig_runner_reads_every_status_on_every_release(folder, tmp_path):
    import os
    if folder is None:
        pytest.skip("TAK_ZIGS names no Zig release (folders holding a `zig`, joined by `:`)")
    env = {**os.environ, "PATH": f"{folder}:{os.environ['PATH']}"}
    files = dict(CASES["zig"]["files"])
    files["tests/a_test.zig"] += ('\ntest "skip" {\n    return error.SkipZigTest;\n}\n\n'
                                  'test "leak" {\n    _ = try std.testing.allocator.alloc(u8, 4);\n}\n\n'
                                  'test "freed" {\n    const p = try std.testing.allocator.alloc(u8, 4);\n'
                                  '    std.testing.allocator.free(p);\n}\n')
    _put(tmp_path, files)
    out = subprocess.run(CASES["zig"]["cmd"](), cwd=tmp_path, env=env, capture_output=True, text=True, timeout=900,
                         check=False)
    d = _check(out, "tests/a_test.zig", "tests/b_test.zig",
               {"ok": "pass", "no": "fail", "leak": "fail", "freed": "pass"})
    assert d["ignored_names"] == ["skip"]
    assert "leaked memory" in out.stderr, out.stderr[-2000:]


@pytest.mark.parametrize("folder", [None, *zig_releases()])
def test_the_zig_check_compiles_test_files_that_share_a_helper(folder, tmp_path):
    """Compile Zig test files independently when they share helper imports; still report real compile errors."""
    import os
    import re
    import shutil

    import tomllib
    env = {**os.environ, **({"PATH": f"{folder}:{os.environ['PATH']}"} if folder else {})}
    if not shutil.which("zig", path=env["PATH"]):
        pytest.skip("no zig")
    prof = tomllib.loads((T / "zig" / "target.toml").read_text())["target"]
    files = dict(CASES["zig"]["files"])
    files["tests/suite.zig"] = "pub fn three() i64 {\n    return 3;\n}\n"
    files["tests/a_test.zig"] = files["tests/a_test.zig"].replace(
        'const calc = @import("calc");', 'const calc = @import("calc");\nconst suite = @import("suite.zig");') \
        + '\ntest "suite" {\n    try std.testing.expectEqual(suite.three(), calc.add(1, 2));\n}\n'
    files["tests/b_test.zig"] = ('const std = @import("std");\nconst calc = @import("calc");\n'
                                 'const suite = @import("suite.zig");\n\ntest "x" {\n'
                                 '    try std.testing.expectEqual(suite.three(), calc.add(2, 1));\n}\n')
    _put(tmp_path, files)
    out = subprocess.run(["sh", "-c", prof["check"]], cwd=tmp_path, env=env, capture_output=True, text=True,
                         timeout=900, check=False)
    assert out.returncode == 0, out.stderr[-2000:]
    (tmp_path / "tests/b_test.zig").write_text(files["tests/b_test.zig"].replace("calc.add(2, 1)", "calc.nothing_here"))
    out = subprocess.run(["sh", "-c", prof["check"]], cwd=tmp_path, env=env, capture_output=True, text=True,
                         timeout=900, check=False)
    assert out.returncode != 0
    hits = [m for m in re.finditer(prof["diag_regex"], out.stderr, re.MULTILINE) if m["level"] == "error"]
    assert [m["file"] for m in hits] == ["tests/b_test.zig"], out.stderr[-2000:]
