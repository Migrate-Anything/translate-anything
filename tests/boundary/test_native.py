"""Native groups: code that stays in its language for good (php-src's
Zend/asm/*.S, one file per CPU and OS) is built as it is by a crate of its own; the old build's object files say
which of its files are built here and which names cross between it and the modules (no LLM)."""

import platform
import shutil
import subprocess

import pytest
from conftest import analysis
from helpers.kept import ROLES
from helpers.repo_tests import SUITE, baseline

from tak.boundary import linksurface, native
from tak.core.util import read_json, write_json
from tak.phases.analyze import analysismd, gaps
from tak.run import modulesjson, srclock
from tak.source import analyze, deps
from tak.source.analyze import keptbook
from tak.units import toolcrate

ASM = """    .text
    .globl make_ctx
make_ctx:
    call on_switch
    ret
"""


@pytest.mark.skipif(platform.machine() != "x86_64", reason="the asm fixture is x86-64")
def test_code_that_stays_in_asm_is_a_native_group_built_next_to_the_target(ws):
    """php-src: Zend/asm has a .S per CPU and OS; the old build here compiles the x86-64 ELF ones only. The group's
    crate builds only those, copied as they are; its library must define what the modules call (make_ctx), and
    the module keeps exporting what the asm calls (on_switch), for good."""
    from tak.boundary.callers import callers
    from tak.boundary.exportlayer import advice as export_advice
    from tak.phases.modules import wire
    from tak.phases.table import brief
    srclock.unlock(ws)
    (ws.source / "src" / "asm").mkdir()
    (ws.source / "src" / "asm" / "switch_x86.S").write_text(ASM)
    (ws.source / "src" / "asm" / "switch_arm.S").write_text("// another CPU's\n")
    (ws.source / "src" / "hooks.c").write_text("int on_switch(void) { return 1; }\nextern int make_ctx(void);\n"
                                                "int use(void) { return make_ctx(); }\n")
    analysis(ws, [*ROLES, {"path": "src/asm/", "role": "boundary", "reason": "a context switch, copied"}], [SUITE])
    analysismd.write_modules(ws)
    (g,) = modulesjson.modules(ws)["native"]
    assert g == {"id": "src_asm", "kind": "native", "paths": ["src/asm/switch_arm.S", "src/asm/switch_x86.S"],
                 "langs": ["asm"], "loc": 6}
    assert gaps.gaps(ws) == []                        # `boundary` runs now: asm has a native build
    baseline(ws, {"eval": ["tests/test_eval.c"]})
    built = keptbook.suite_dir(ws, keptbook.suites(ws)[0]) / "source"
    shutil.copytree(ws.source, built, ignore=shutil.ignore_patterns(".git"))
    for src, obj in (("src/hooks.c", "src/hooks.o"), ("src/eval.c", "src/eval.o"),
                     ("src/asm/switch_x86.S", "src/asm/switch_x86.o")):
        subprocess.run(["cc", "-c", "-o", obj, src], cwd=built, check=True)
    assert linksurface.needed(ws)
    analysismd.link_surface(ws)
    assert native.link(ws) == {"src_asm": {"objects": 1, "defines": {"root": ["make_ctx"]},
                                           "needs": {"root": ["on_switch"]}}}
    assert native.built_split(ws, g) == (["src/asm/switch_x86.S"], ["src/asm/switch_arm.S"], True)
    (e,) = [x for x in callers(ws) if x.get("native")]
    assert e["surface"] == [{"name": "on_switch"}] and e["kind"] == "c-abi"
    assert any("on_switch" in p for p in export_advice(ws, {"exports": [{"name": "x", "file": "a/src/ffi/m.rs"}],
                                                              "owned_files": ["a/src/ffi/m.rs"]}))
    assert "group `src_asm` (crate `native/src_asm`, package `native-src-asm`): `make_ctx`" in brief(ws, "plan",
                                                                                                    "ROOT")
    uid = "native.src_asm"
    assert list(native.units(ws)) == [uid]
    b = brief(ws, "gen", uid)
    assert "`src/asm/switch_x86.S`" in b and "Do not compile the ones the old build does not compile here" in b \
        and "`src/asm/switch_arm.S`" in b and "make_ctx" in b
    crate = native.crate_dir(ws, uid)
    # the agent gives the build and the library's glob: the profile's tool_build, tool_archive draft them
    assert native.verify_unit(ws, uid)["errors"][0].startswith("[gen.commands_shape]")
    write_json(toolcrate.commands_path(ws, uid), toolcrate.draft_commands(ws, uid))
    assert "no package at" in native.verify_unit(ws, uid)["errors"][0]
    (crate / "c" / "src" / "asm").mkdir(parents=True)
    (crate / "Cargo.toml").write_text('[package]\nname = "native-src-asm"\n')
    (crate / "c" / "src" / "asm" / "switch_x86.S").write_text(ASM.replace("ret", "ret\n    nop"))
    (crate / "c" / "src" / "asm" / "switch_arm.S").write_text("// another CPU's\n")
    (err,) = native.verify_unit(ws, uid)["errors"]           # another CPU's file copied too: fine, not compiled
    assert "1 files of the group are not copied as they are" in err
    shutil.copy(ws.source / "src" / "asm" / "switch_x86.S", crate / "c" / "src" / "asm" / "switch_x86.S")
    (crate / "build.sh").write_text('cd "$(dirname "$0")" && o="$1/native/native-src-asm" && mkdir -p "$o" && '
                                    'cc -c c/src/asm/switch_x86.S -o "$o/s.o" && ar rcs "$o/libsw.a" "$o/s.o"\n')
    r = native.verify_unit(ws, uid)
    assert r["ok"] and (r["built"], r["skipped"], r["names"]) == (1, 1, 1)
    sec = "\n".join(native.section(ws))
    assert "| `src_asm` | kept code | `native/src_asm` | 1 | 1 | 1 | ok |" in sec and "`src/asm/switch_arm.S`" in sec
    # a std_only run (no crate): the build script runs the compiler itself, and a `cc` build dependency is caught
    st = read_json(ws.state_path)
    st["config"]["std_only"] = True
    write_json(ws.state_path, st)
    ws._state = None
    b = brief(ws, "gen", uid)
    assert "fake: the build script runs the compiler itself" in b and "the crate `cc`" not in b
    (crate / "Cargo.toml").write_text('[package]\nname = "native-src-asm"\n[build-dependencies]\ncc = "1"\n')
    r = native.verify_unit(ws, uid)           # the user's word: it fails the group's unit
    assert not r["ok"] and any(x.startswith("[std_only] ") and "Cargo.toml depends on `cc`: this run allows no package"
                               in x for x in r["errors"])
    (crate / "Cargo.toml").write_text('[package]\nname = "native-src-asm"\n')
    st["config"]["std_only"] = False
    write_json(ws.state_path, st)
    ws._state = None
    # the export layer the asm calls stays at the final wire
    m = modulesjson.modules(ws)
    m["modules"].append({"id": "cli", "paths": ["src/main.c"], "loc": 1})
    m["edges"] = [{"from": "cli", "to": "root", "kind": "c-abi"}]
    write_json(modulesjson.modules_path(ws), m)
    unit = wire.uid(m["edges"][0])
    write_json(wire.decision_path(ws, unit), {"action": "drop", "files": [], "reason": "rust calls it now",
                                              "confidence": "high"})
    assert any("cannot be dropped: code that stays in its language for good calls it (src_asm" in p
               for p in wire.verify_unit(ws, unit)["errors"])


def test_a_native_group_in_a_language_with_no_native_build_stops_the_run(pyws):
    """Code that stays in a language the kit cannot build next to the target (no native_build in its profile)."""
    from conftest import analysis as an
    w = pyws
    an(w, [{"path": "./", "role": "migrate"}, {"path": "tinypy/cli.py", "role": "boundary"}])
    analysismd.write_modules(w)
    assert any("has no build hints for" in b for b in gaps.gaps(w))


def test_a_native_group_the_old_build_compiles_nothing_of_goes_back_to_the_analyst(ws):
    """Wait for the old build before checking native groups; report groups with no compiled code to the analyst."""
    srclock.unlock(ws)
    jit = ws.source / "src" / "jit"
    jit.mkdir()
    (jit / "emit_x86.dasc").write_text("|.arch x64\nstatic void emit_ret(Dst_DECL) {\n  | ret\n}\n")
    (jit / "emit.c").write_text('#include "emit_x86.h"\nint jit_emit(void) { return 0; }\n')
    (jit / "emit.h").write_text("int jit_emit(void);\n")
    (ws.source / "src" / "probes.d").write_text("provider calc { probe start(); };\n")
    roles = [*ROLES, {"path": "src/probes.d", "role": "boundary", "reason": "DTrace probes"},
             {"path": "src/jit/emit_x86.dasc", "role": "boundary", "reason": "DynASM: no Rust recipe"}]
    from tak.cli import main
    main(["analyze", "facts", "--ws", str(ws.root)])
    analysis(ws, roles, [])
    analysismd.write_modules(ws)
    groups = {g["id"]: g["langs"] for g in modulesjson.modules(ws)["native"]}
    assert groups == {"src": [".d"], "src_jit": ["c"]}                  # a .dasc is C (profiles/langs/c source.embedded)
    assert any("src ([" in b and "has no build hints for" in b for b in gaps.gaps(ws))
    analysis(ws, roles, [SUITE])                               # an old build is coming: it tells first
    analysismd.write_modules(ws)
    assert gaps.gaps(ws) == []
    baseline(ws, {"eval": ["tests/test_eval.c"]})
    built = keptbook.suite_dir(ws, keptbook.suites(ws)[0]) / "source"
    shutil.copytree(ws.source, built, ignore=shutil.ignore_patterns(".git"))
    (built / "src" / "jit" / "emit_x86.h").write_text("/* made by dynasm */\n")
    for c in ("src/eval.c", "src/jit/emit.c"):
        subprocess.run(["cc", "-c", "-o", c[:-1] + "o", c], cwd=built, check=True)
    analysismd.link_surface(ws)
    (p,) = analyze.oldbuild.unbuilt_problems(ws)
    assert "2 groups of `boundary` code have no file the old build compiles" in p and "src/probes.d" in p \
        and "src/jit/emit_x86.dasc" in p
    r = analysismd.verify_and_write(ws)                     # a fact for the analyst: advice of its check
    assert r["ok"] and any("2 groups of `boundary` code" in d["text"] for d in r["lint"]
                           if d["check"] == "analyze.old_build")
    roles[-2]["role"] = "unbuilt"
    roles[-1] = {"path": "src/jit/", "role": "boundary", "reason": "the JIT stays C around its DynASM file"}
    analysis(ws, roles, [SUITE])
    analysismd.write_modules(ws)
    assert analyze.oldbuild.unbuilt_problems(ws) == [] and gaps.gaps(ws) == []
    (g,) = modulesjson.modules(ws)["native"]
    assert native.built_split(ws, g) == (["src/jit/emit.c", "src/jit/emit.h", "src/jit/emit_x86.dasc"], [], True)


def test_a_copied_library_stays_in_its_language_or_a_package_replaces_it(ws):
    """a folder the analysis calls `vendored` went nowhere (no module, no native
    group, not in libraries.json), so at the final wire nothing would define what the code calls in it. By default
    its code is a native group (all of it, sub-folders too; not its README); a package replaces it when
    libraries.json names the copy; copied code in a language no native group takes (Python tools of a C repo) is
    left as it is; a copy the old build compiles nothing of here is not built, and the analysis does not open
    again for it."""
    srclock.unlock(ws)

    def put(p, text):
        (ws.source / p).parent.mkdir(parents=True, exist_ok=True)
        (ws.source / p).write_text(text)
    put("lib/zz/zz.c", "int zz_pack(void) { return 0; }\n")
    put("lib/zz/zz.h", "int zz_pack(void);\n")
    put("lib/zz/sub/inner.c", "int zz_inner;\n")
    put("lib/zz/README", "zz, a packer\n")
    put("tools/vend/helper.py", "x = 1\n")
    roles = [*ROLES, {"path": "lib/zz/", "role": "vendored", "reason": "a copy of zz"},
             {"path": "tools/", "role": "vendored", "reason": "python helpers"}]
    analysis(ws, roles, [SUITE])
    analysismd.write_modules(ws)
    (g,) = modulesjson.modules(ws)["native"]
    assert g == {"id": "lib_zz", "kind": "native", "paths": ["lib/zz/sub/inner.c", "lib/zz/zz.c", "lib/zz/zz.h"],
                 "langs": ["c"], "loc": 3, "vendored": True}
    assert gaps.gaps(ws) == []
    rows = {r["path"]: (r["kind"], r["way"]) for r in analysismd.copied_rows(ws)}
    assert rows == {"lib/zz/": ("native", "native group `lib_zz`"),
                    "tools/": ("other", ("not built with the target (a language no native group takes): the "
                                         "materials step decides"))}
    # a package of the target replaces the copy
    zz = {"name": "zz", "evidence": "src/eval.c: int eval", "vendored": "lib/zz/"}
    res = analyze.base.resolved(ws)
    assert analyze.check._library_problems(ws, [zz], res) == []
    assert "one library per copy" in analyze.check._library_problems(ws, [zz, {**zz, "name": "zz2"}], res)[0]
    assert "files under it are not `vendored`" in analyze.check._library_problems(ws, [{**zz, "vendored": "src/"}], res)[0]
    assert "is the path of the copy" in analyze.check._library_problems(ws, [{**zz, "vendored": "nope/"}], res)[0]
    analysis(ws, roles, [SUITE], [zz])
    analysismd.write_modules(ws)
    assert modulesjson.modules(ws)["native"] == []
    assert analysismd.copied_rows(ws)[0]["way"] == "package `zz`"
    inv = deps.scan(ws)
    assert next(p for p in inv["packages"] if p["name"] == "zz")["vendored"] == "lib/zz"
    # the old build compiles nothing of the copy here (a feature off by default)
    analysis(ws, roles, [SUITE])
    analysismd.write_modules(ws)
    baseline(ws, {"eval": ["tests/test_eval.c"]})
    built = keptbook.suite_dir(ws, keptbook.suites(ws)[0]) / "source"
    shutil.copytree(ws.source, built, ignore=shutil.ignore_patterns(".git"))
    subprocess.run(["cc", "-c", "-o", "src/eval.o", "src/eval.c"], cwd=built, check=True)
    analysismd.link_surface(ws)
    assert native.idle(ws, g) and native.units(ws) == {}
    assert analyze.oldbuild.unbuilt_problems(ws) == [] and gaps.gaps(ws) == []
    assert analysismd.copied_rows(ws)[0]["kind"] == "idle"
    assert "- `lib_zz`: 3 files, 3 lines (`lib/zz/sub/inner.c`" in "\n".join(native.section(ws))


def test_a_copied_library_in_a_language_the_kit_cannot_build_stops_the_run_with_the_ways_out(pyws):
    """A copied Python package in a Python repo: no native build for Python, and nothing is compiled, so the old
    build cannot say it is unused; the run stops and says how to go on (a package, or translate it)."""
    from conftest import analysis as an
    an(pyws, [{"path": "tinypy/", "role": "migrate"}, {"path": "tests/", "role": "test"},
              {"path": "tinypy/cli.py", "role": "vendored"}])     # the repo's code imports `tinypy`: the copy is used
    analysismd.write_modules(pyws)
    (b,) = [x for x in gaps.gaps(pyws) if "native group" in x]
    assert "has no build hints for" in b and 'with "vendored" (a package of the target' in b
