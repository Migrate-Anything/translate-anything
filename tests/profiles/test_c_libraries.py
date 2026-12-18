"""The libraries of a C or C++ target: a build file names them (a vcpkg port in vcpkg.json, a pkg-config module),
the kit's script (profiles/targets/c/packages/pkgconf.py) installs the ports and asks pkg-config for the flags, and
every command of the two profiles compiles and links with them. No network and no vcpkg here: `vcpkg` is a stand-in
that installs libraries the test built (no LLM)."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ROOT, profiles_at

from tak.testing.translated.junit import parse_junit

SCRIPT = ROOT / "profiles" / "targets" / "c" / "packages" / "pkgconf.py"
needs_cc = pytest.mark.skipif(not (shutil.which("cc") and shutil.which("ar") and shutil.which("pkg-config")),
                              reason="no C compiler, ar or pkg-config on PATH")

# what the script asks of vcpkg: `vcpkg install --x-manifest-root=<dir> --x-install-root=<dir>/installed`
FAKE_VCPKG = '''#!{python}
import json, os, shutil, sys
arg = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
repo = os.environ["FAKE_VCPKG_REPO"]
with open(os.path.join(repo, "calls.log"), "a") as f:
    f.write(arg["x-manifest-root"] + "\\n")
inst, status = arg["x-install-root"], []
for d in json.load(open(os.path.join(arg["x-manifest-root"], "vcpkg.json")))["dependencies"]:
    name = d if isinstance(d, str) else d["name"]
    src = os.path.join(repo, name)
    if not os.path.isdir(src):
        print("error: while looking up port " + name + ": the port does not exist")
        sys.exit(1)
    shutil.copytree(os.path.join(src, "tree"), os.path.join(inst, "x64-linux"), dirs_exist_ok=True)
    status.append("Package: " + name + "\\nVersion: " + open(os.path.join(src, "version")).read().strip()
                  + "\\nPort-Version: 2\\nArchitecture: x64-linux\\nStatus: install ok installed\\n")
os.makedirs(os.path.join(inst, "vcpkg"), exist_ok=True)
with open(os.path.join(inst, "vcpkg", "status"), "w") as f:
    f.write("\\n".join(status))
'''
LOGGING_TOOL = '#!/bin/sh\necho "$0 $*" >> "$TOOL_LOG"\nexit 1\n'


def _put(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)


@pytest.fixture
def vcpkg(tmp_path, monkeypatch):
    """A stand-in `vcpkg` first on PATH and its folder of ports: a port is there once `<port>/tree` (what it
    installs) and `<port>/version` are; `calls.log` has a line per run."""
    repo, bin_ = tmp_path / "repo", tmp_path / "bin"
    repo.mkdir()
    bin_.mkdir()
    (bin_ / "vcpkg").write_text(FAKE_VCPKG.format(python=sys.executable))
    (bin_ / "vcpkg").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_VCPKG_REPO", str(repo))
    monkeypatch.delenv("VCPKG_ROOT", raising=False)
    monkeypatch.delenv("PKG_CONFIG_PATH", raising=False)
    return repo


def _port(repo: Path, work: Path, name: str, fn: str, value: int, version: str = "1.0", pc: bool = True) -> None:
    """A port made here: a static C library lib<name>.a with `int <fn>(void)`, its header, and (pc) its .pc file,
    written as vcpkg writes one (the prefix is found from the file's own folder)."""
    tree = repo / name / "tree"
    _put(work, {f"{name}.c": f"int {fn}(void) {{\n    return {value};\n}}\n"})
    _put(tree, {f"include/{name}.h": f"#ifdef __cplusplus\nextern \"C\" {{\n#endif\nint {fn}(void);\n"
                                     "#ifdef __cplusplus\n}\n#endif\n"})
    (tree / "lib").mkdir(parents=True, exist_ok=True)
    subprocess.run(["cc", "-c", str(work / f"{name}.c"), "-o", str(work / f"{name}.o")], check=True)
    subprocess.run(["ar", "rcs", str(tree / "lib" / f"lib{name}.a"), str(work / f"{name}.o")], check=True)
    if pc:
        _put(tree, {f"lib/pkgconfig/{name}.pc": "prefix=${pcfiledir}/../..\nlibdir=${prefix}/lib\n"
                                                f"includedir=${{prefix}}/include\n\nName: {name}\nDescription: x\n"
                                                f"Version: {version}\nLibs: -L${{libdir}} -l{name}\n"
                                                "Cflags: -I${includedir}\n"})
    (repo / name / "version").write_text(version + "\n")


def _calls(repo: Path) -> int:
    return len((repo / "calls.log").read_text().splitlines()) if (repo / "calls.log").exists() else 0


def _script(cwd: Path, *args: str, env: dict | None = None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True, check=False,
                          env=env)


def _names(r) -> list[tuple]:
    return [(x["name"], x.get("version", ""), x["file"]) for x in json.loads(r.stdout)["packages"]]


def test_the_script_lists_the_libraries_of_vcpkg_cmake_make_and_meson_files(tmp_path, monkeypatch):
    """Every way a build file names a library, with no tool on PATH: nothing is fetched and nothing is asked."""
    _put(tmp_path, {
        "vcpkg.json": json.dumps({"name": "p", "dependencies": ["fmt", {"name": "zlib", "version>=": "1.3.1#2"},
                                                                {"name": "curl", "features": ["ssl"]}],
                                  "overrides": [{"name": "curl", "version": "8.9.0"}]}),
        "CMakeLists.txt": "find_package(PkgConfig REQUIRED)\npkg_check_modules(DEPS REQUIRED IMPORTED_TARGET "
                          "libxml-2.0>=2.9 zlib)\nfind_package(Threads)\n",
        "Makefile": "LDLIBS = $(shell pkg-config --libs --cflags sqlite3 expat) -lm -lyaml\n",
        "sub/meson.build": "d = dependency('glib-2.0')\n",
        "build/Makefile": "LDLIBS = -lbuilt\n",
        "sub/vcpkg.json": json.dumps({"dependencies": ["below-the-root"]})})
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    r = subprocess.run([sys.executable, str(SCRIPT), "list", "--skip", "build"], cwd=tmp_path, capture_output=True,
                       text=True, check=False)
    assert _names(r) == [("fmt", "", "vcpkg.json"), ("zlib", "1.3.1", "vcpkg.json"), ("curl", "8.9.0", "vcpkg.json"),
                         ("libxml-2.0", "", "CMakeLists.txt"), ("sqlite3", "", "Makefile"), ("expat", "", "Makefile"),
                         ("Threads", "", "CMakeLists.txt"), ("yaml", "", "Makefile"), ("glib-2.0", "", "sub/meson.build")]
    assert not (tmp_path / ".tak-build").exists()


def test_a_project_that_names_no_library_runs_no_tool(tmp_path, monkeypatch):
    """A std_only run, a program with no library, one whose build file only links the platform or names a library
    for its own build tool: the flags are empty, and neither vcpkg nor pkg-config is started."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for tool in ("vcpkg", "pkg-config"):
        (bin_ / tool).write_text(LOGGING_TOOL)
        (bin_ / tool).chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("TOOL_LOG", str(tmp_path / "tools.log"))
    p = tmp_path / "p"
    _put(p, {"CMakeLists.txt": "cmake_minimum_required(VERSION 3.16)\nproject(calc CXX)\nfind_package(ZLIB REQUIRED)\n",
             "Makefile": "LDLIBS = -lz -lm\n", "vcpkg.json": '{"name": "calc", "dependencies": []}',
             "src/calc.c": "int one(void) { return 1; }\n"})
    for what in ("cflags", "libs", "fetch"):
        r = _script(p, what)
        assert r.returncode == 0 and (what == "fetch" or r.stdout.strip() == ""), (what, r.stdout, r.stderr)
    assert not (tmp_path / "tools.log").exists() and not (p / ".tak-build").exists()


@needs_cc
def test_an_install_runs_once_and_a_failure_is_said_in_the_tool_s_words(tmp_path, vcpkg):
    _port(vcpkg, tmp_path / "work", "tiny", "tiny_two", 2, version="1.4")
    p = tmp_path / "p"
    _put(p, {"vcpkg.json": '{"dependencies": ["tiny"]}'})
    r = _script(p, "fetch")
    assert r.returncode == 0 and r.stdout.startswith("1 ports installed: tiny:1.4#2"), r.stdout + r.stderr
    c = _script(p, "cflags").stdout.split()
    assert any(x.startswith("-I") and x.endswith("/x64-linux/include") for x in c), c
    assert "-ltiny" in _script(p, "libs").stdout.split()
    assert _names(_script(p, "list")) == [("tiny", "1.4", "vcpkg.json")]      # the installed version
    assert _calls(vcpkg) == 1 and not (p / "vcpkg_installed").exists()
    # another port: another install; a port vcpkg does not have: its words, and no flags
    _put(p, {"vcpkg.json": '{"dependencies": ["tiny", "nosuch"]}'})
    r = _script(p, "cflags")
    assert r.returncode == 1 and r.stdout == "" and "the port does not exist" in r.stderr, r.stderr
    assert r.stderr.startswith("vcpkg.json:1:1: error: ")
    # a module neither the machine nor a port has: pkg-config's words
    _put(p, {"vcpkg.json": '{"dependencies": ["tiny"]}', "Makefile": "L = $(shell pkg-config --libs tak-no-such-module)\n"})
    r = _script(p, "fetch")
    assert r.returncode == 1 and "Makefile:1:1: error: " in r.stderr and "tak-no-such-module" in r.stderr, r.stderr
    # a module a port brings is named in the build file too: one library, asked once
    _put(p, {"Makefile": "L = $(shell pkg-config --libs tiny)\n"})
    assert _script(p, "libs").stdout.split().count("-ltiny") == 1
    # vcpkg.json that is no JSON; no vcpkg at all
    _put(p, {"vcpkg.json": "{"})
    assert "is not JSON" in _script(p, "fetch").stderr
    _put(p, {"vcpkg.json": '{"dependencies": ["other"]}'})
    r = _script(p, "fetch", env={**os.environ, "PATH": os.pathsep.join(
        x for x in os.environ["PATH"].split(os.pathsep) if not (Path(x) / "vcpkg").exists())})
    assert r.returncode == 1 and "vcpkg is not there to install them" in r.stderr, r.stderr


@needs_cc
def test_a_port_with_no_pc_file_is_linked_by_its_library_file(tmp_path, vcpkg):
    _port(vcpkg, tmp_path / "work", "tiny", "tiny_two", 2)
    _port(vcpkg, tmp_path / "work", "bare", "bare_five", 5, pc=False)
    p = tmp_path / "p"
    _put(p, {"vcpkg.json": '{"dependencies": ["tiny", "bare"]}',
             "main.c": "#include <bare.h>\n#include <tiny.h>\nint main(void) {\n    return bare_five() + tiny_two() - 7;\n}\n"})
    libs = _script(p, "libs").stdout.split()
    assert [Path(x).name for x in libs if x.endswith(".a")] == ["libbare.a"] and "-ltiny" in libs, libs
    r = subprocess.run(f"cc $({sys.executable} {SCRIPT} cflags) main.c $({sys.executable} {SCRIPT} libs) -o main && ./main",
                       cwd=p, shell=True, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr


def test_the_two_profiles_fetch_with_the_script_and_list_with_it():
    from tak.profiles import pairs
    profiles_at(ROOT / "profiles")
    for lang in ("c", "cpp"):
        t = pairs.load_profile("python", lang).target
        assert t.spike_install.startswith(f"python3 {ROOT}/profiles/targets/{lang}/packages/pkgconf.py fetch"), lang
        for cmd in (t.check, t.build, t.test, t.test_list["cmd"], t.snippet_run):
            assert "/packages/pkgconf.py cflags" in cmd and "{target_dir}" not in cmd, (lang, cmd[:200])
        for cmd in (t.test, t.test_list["cmd"], t.snippet_run):
            assert "/packages/pkgconf.py libs" in cmd, (lang, cmd[:200])
        assert "/packages/pkgconf.py list" in t.packages["cmd"] and "vcpkg.json" in t.packages["files"]
        assert json.loads(t.spike_template.format(name="n", deps='    "zlib"'))["dependencies"] == ["zlib"]
    assert (ROOT / "profiles/targets/cpp/packages/pkgconf.py").read_text() == SCRIPT.read_text()


PROJECTS = {
    "c": {"tool": "cc", "files": {
        "vcpkg.json": '{"name": "calc", "version": "0", "dependencies": ["tiny"]}',
        "src/calc.h": "int twice(int a);\n",
        "src/calc.c": "#include \"calc.h\"\n\n#include <tiny.h>\n\nint twice(int a) {\n    return a * tiny_two();\n}\n",
        "tests/test_calc.c": "#include <assert.h>\n\n#include <tiny.h>\n\n#include \"calc.h\"\n\n"
                             "void test_lib(void) {\n    assert(twice(tiny_two()) == 4);\n}\n",
        "examples/acc_x.c": "#include <stdio.h>\n\n#include <tiny.h>\n\n#include \"calc.h\"\n\nint main(void) {\n"
                            "    printf(\"%d\\n\", twice(21) + tiny_two());\n    return 0;\n}\n"},
        "test": "tests/test_calc.c", "snippet": "examples/acc_x.c"},
    "cpp": {"tool": "c++", "files": {
        "vcpkg.json": '{"name": "calc", "version": "0", "dependencies": ["tiny"]}',
        "src/calc.hpp": "#pragma once\n\nnamespace calc {\nint twice(int a);\n}\n",
        "src/calc.cpp": "#include \"calc.hpp\"\n\n#include <tiny.h>\n\nnamespace calc {\n"
                        "int twice(int a) {\n    return a * tiny_two();\n}\n}\n",
        "tests/test_calc.cpp": "#include <cassert>\n\n#include <tiny.h>\n\n#include \"calc.hpp\"\n\n"
                               "void test_lib() {\n    assert(calc::twice(tiny_two()) == 4);\n}\n",
        "examples/acc_x.cpp": "#include <iostream>\n\n#include <tiny.h>\n\n#include \"calc.hpp\"\n\nint main() {\n"
                              "    std::cout << calc::twice(21) + tiny_two() << \"\\n\";\n    return 0;\n}\n"},
        "test": "tests/test_calc.cpp", "snippet": "examples/acc_x.cpp"},
}


@needs_cc
@pytest.mark.parametrize("lang", sorted(PROJECTS))
def test_a_library_a_build_file_names_is_in_the_flags_of_every_command(lang, tmp_path, vcpkg):
    """The profile's own commands on a small program that calls a library: the check, the build, a test round, the
    list of the tests, and a snippet run in a folder of its own. Without the library's line the check fails on its
    header."""
    from tak.profiles import pairs
    c = PROJECTS[lang]
    if not shutil.which(c["tool"]):
        pytest.skip(f"{c['tool']} is not on this machine")
    _port(vcpkg, tmp_path / "work", "tiny", "tiny_two", 2)
    profiles_at(ROOT / "profiles")
    t = pairs.load_profile("python", lang).target
    p, case = tmp_path / "p", tmp_path / "case"
    _put(p, c["files"])
    case.mkdir()

    def sh(cmd: str, cwd: Path = p):
        return subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True, timeout=1200, check=False)
    for cmd in (t.check, t.build):
        r = sh(cmd)
        assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    r = sh(t.test.replace("{filter}", ""))
    got = {(x["path"], x["name"]): x["status"] for x in parse_junit(r.stdout)["tests"]}
    assert got == {(c["test"], "test_lib"): "pass"}, (got, r.stderr[-2000:])
    r = sh(t.test_list["cmd"].replace("{scope}", ""))
    assert r.returncode == 0 and "test_lib" in r.stdout, r.stdout[-1000:] + r.stderr[-2000:]
    r = sh(t.snippet_run.format(target=shlex.quote(str(p)), file=shlex.quote(str(p / c["snippet"])), name="acc_x",
                                tmp=shlex.quote(str(case))), cwd=case)
    assert r.stdout.strip() == "44", r.stderr[-2000:]
    assert _calls(vcpkg) == 1                               # one install served every command
    (p / "vcpkg.json").unlink()
    r = sh(t.check)
    assert r.returncode != 0 and "tiny.h" in (r.stdout + r.stderr)


@needs_cc
def test_a_chosen_library_s_spike_is_fetched_built_and_compared_with_the_decision(tmp_path, vcpkg):
    """The dependency step of a run to C++, on the kit's own profile: the resolver's spike (a vcpkg.json and a
    program that calls the library) is fetched and built by tak, and the library it names is compared with the
    decision. A port vcpkg does not have is a failed fetch, said apart from a build error."""
    from conftest import make_ws
    from helpers.deps import write_list
    from helpers.flow import tak

    from tak.core.util import write_json
    from tak.source import deps
    _port(vcpkg, tmp_path / "work", "tiny", "tiny_two", 2, version="1.4")
    _port(vcpkg, tmp_path / "work", "other", "other_one", 1)
    ws = make_ws(tmp_path / "w", "tiny-py", "python-cpp", sets=(), kit_profiles=True)
    assert tak("deps", "scan", "--ws", str(ws.root)) == 0
    write_list(ws)
    assert deps.verify_list(ws)["ok"]
    deps.finalize(ws)
    entry = deps.packages(ws)["click"]
    write_json(deps.decision_path(ws, "click"),
               {"dep": "click", "category": "framework", "strategy": "swap", "facade": False,
                "packages": [{"name": "tiny", "version": "1.4"}],
                "surface": [{"symbol": s["symbol"], "target": "x", "notes": ""} for s in entry["surface"]],
                "gaps": [], "io": "none", "env": [], "conventions": "one command class per command", "slice": None,
                "rationale": "test"})
    d = deps.spike_dir(ws, "click")
    main = "#include <tiny.h>\n\nint main() {\n    return tiny_two() - 2;\n}\n"
    _put(d, {"vcpkg.json": '{"name": "spike-click", "version": "0", "dependencies": ["tiny"]}', "src/main.cpp": main})
    r = deps.verify_dep(ws, "click")
    assert r["ok"] and r["spike"]["ok"] and not r["spike"]["packages"], r
    _put(d, {"vcpkg.json": '{"name": "spike-click", "version": "0", "dependencies": ["nosuch"]}'})
    r = deps.verify_dep(ws, "click")
    assert not r["ok"] and r["errors"][0].startswith("fetch failed") and "the port does not exist" in r["errors"][0], r
    _put(d, {"vcpkg.json": '{"name": "spike-click", "version": "0", "dependencies": ["other"]}',
             "src/main.cpp": "int main() {\n    return 0;\n}\n"})
    r = deps.verify_dep(ws, "click")
    assert not r["ok"] and any("does not name the chosen C++ library `tiny`" in e for e in r["errors"]), r["errors"]
