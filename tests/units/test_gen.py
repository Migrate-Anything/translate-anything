"""Phase gen: a code generator of the source repo is rewritten in the target
before any module, and tak checks that it makes the old generator's files byte for byte (no LLM; the fake target
builds a crate's gen.py and runs it with python). The agent gives the commands that build and run it
(.tak/commands/<unit>.json); the profile only drafts them."""

import functools
import json
import re

from conftest import analysis
from helpers import flow

from tak.cli import main
from tak.phases.analyze import analysismd, gaps
from tak.phases.table import brief
from tak.run import srclock
from tak.source import analyze, moduletree
from tak.units import gen, toolcrate

GEN = r'''import os, sys
args = sys.argv[1:]
mode, out, inputs = args[1], args[3], args[4:]
for f in inputs:
    d, name = os.path.split(f)
    stem = name.split(".")[0]
    text = open(f).read()
    if mode == "old":
        p = os.path.join(out, d, stem + "_arginfo.h")
        body = "".join(line.upper() + "\n" for line in text.split())
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write(f"/* This is a generated file, edit {name} instead. */\n" + body)
    else:
        p = os.path.join(out, f + ".rs")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write("pub const NAMES: &[&str] = &[" + ", ".join(repr(w) for w in text.split()) + "];\n")
'''


def give(ws, uid, cmds=None):
    """The agent's commands: the profile's draft, or `cmds`."""
    from tak.core.util import write_json
    write_json(toolcrate.commands_path(ws, uid), cmds if cmds is not None else toolcrate.draft_commands(ws, uid))


nxt = functools.partial(flow.nxt, place=False, rows=False)     # `tak next`, the job of either route as it is


def test_a_generator_of_the_repo_is_rewritten_first_and_must_make_the_same_files(ws):
    """php-src: build/gen_stub.php makes each extension's _arginfo.h from its .stub.php (138 inputs, 140 files in
    git). The unit gen.<id> writes the crate gen/<id>; `--emit old` must make each file in git byte for byte, and
    `--emit rust` the tables the modules include."""
    root = str(ws.root)
    srclock.unlock(ws)
    (ws.source / "gen").mkdir()
    (ws.source / "gen" / "stubs.py").write_text("print('the old generator')\n")
    (ws.source / "src" / "ops.stub.txt").write_text("add\nsub\n")
    (ws.source / "src" / "ops_arginfo.h").write_text("/* This is a generated file, edit ops.stub.txt instead. */\n"
                                                     "ADD\nSUB\n")
    main(["analyze", "facts", "--ws", root])
    analysis(ws, [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
                  {"path": "Makefile", "role": "build"}, {"path": "gen/", "role": "build"},
                  {"path": "src/ops_arginfo.h", "role": "generated", "generator": "gen/stubs.py"},
                  {"path": "src/ops.stub.txt", "role": "interface", "generator": "gen/stubs.py",
                   "output": ["{dir}/{stem}_arginfo.h", "{dir}/{stem}_decl.h"]}],
             [{"path": "tests/", "lang": "c", "drives": "api", "strategy": "translate", "reason": "unit tests",
               "confidence": "high"}])
    r = analysismd.verify_and_write(ws)
    assert r["ok"], r["errors"]
    assert gaps.gaps(ws) == []                                     # `interface` runs now
    analyze.base.state(ws).update({"approved": True})
    ws.state["phase"] = "gen"
    ws.save()
    assert gen.units(ws) == {"gen.stubs": "gen/stubs.py"} and gen.package("gen.stubs") == "gen-stubs"
    a = nxt(ws)
    assert a["action"] == "workflow" and "rewrite 1 code generators" in a["why"]
    b = brief(ws, "gen", "gen.stubs")
    assert str(toolcrate.commands_path(ws, "gen.stubs")) in b and "## Hints" in b and "gen.commands" in b
    assert "--emit old --out {out} {inputs}" in b                          # the profile's draft, as a hint
    assert "`src/ops.stub.txt` -> `src/ops_arginfo.h`" in b
    crate = ws.target / "gen" / "stubs"
    e = gen.verify_unit(ws, "gen.stubs")["errors"]
    assert len(e) == 1 and e[0].startswith("[gen.commands_shape]") and "there is no such file" in e[0]
    assert "the kit's profile drafts" in e[0]
    toolcrate.commands_path(ws, "gen.stubs").parent.mkdir(parents=True, exist_ok=True)
    toolcrate.commands_path(ws, "gen.stubs").write_text("{cut")      # a file cut short: the same error, no traceback
    e = gen.verify_unit(ws, "gen.stubs")["errors"]
    assert len(e) == 1 and e[0].startswith("[gen.commands_shape]") and "is not a JSON object of commands" in e[0]
    assert gen.out_pattern(ws, "gen.stubs") == gen.out_pattern(ws)   # and its draft is read where the file is not
    give(ws, "gen.stubs")
    assert gen.verify_unit(ws, "gen.stubs")["errors"] == [f"no package at {crate}"]
    crate.mkdir(parents=True)
    (crate / "gen.py").write_text(GEN.replace("line.upper()", "line"))
    r = gen.verify_unit(ws, "gen.stubs")
    assert not r["ok"] and r["same"] == 0
    assert [x["check"] for x in r["lint"]] == ["gen.manifest"]                 # no Cargo.toml: advice, not a stop
    assert r["errors"][0].startswith("[gen.same]")
    assert "line 2: the old generator wrote b'ADD', yours b'add'" in r["errors"][0]
    (crate / "Cargo.toml").write_text('[package]\nname = "gen-stubs"\n')
    (crate / "gen.py").write_text(GEN)
    r = gen.verify_unit(ws, "gen.stubs")
    assert r["ok"] and (r["inputs"], r["outputs"], r["same"]) == (1, 1, 1) and not r.get("lint")
    assert (gen.gdir(ws, "gen.stubs") / "rust" / "src" / "ops.stub.txt.rs").read_text().startswith("pub const NAMES")
    sec = "\n".join(gen.section(ws))
    assert "| `gen/stubs.py` | `gen/stubs` | 1 | 1/1 | ok |" in sec
    assert "--emit old --out {out} {inputs}`" in sec                       # the command that made the old files
    nxt(ws)
    assert ws.state["history"][-2]["phase"] == "docs"                       # past gen, to the next phase
    pr = brief(ws, "plan", "ROOT")
    assert "`gen/stubs.py` -> crate `gen/stubs`" in pr and "lists each of these crates as a member" in pr
    from tak.units import grammar
    node = grammar.node_of(moduletree.tree(ws), "src/ops.stub.txt")
    assert re.search(r"`gen-stubs` from 1 inputs here: `src/ops.stub.txt`", brief(ws, "plan", node))
    assert json.loads(analyze.base.roles_path(ws).read_text())                 # the answer stays as it was


def test_a_template_the_generator_fills_is_in_the_language_it_makes(ws):
    """Infer an unrecognized generator template's language from the files the generator produces."""
    srclock.unlock(ws)
    (ws.source / "gen").mkdir()
    (ws.source / "gen" / "vm.py").write_text("print('the old generator')\n")
    (ws.source / "src" / "vm_def.h").write_text("OP(ADD) { a + b; }\n")
    (ws.source / "src" / "vm_execute.skl").write_text("void execute(void) {\n%HANDLERS%\n}\n")
    (ws.source / "src" / "vm_execute.h").write_text("/* generated by gen/vm.py */\nvoid add(void) { a + b; }\n")
    main(["analyze", "facts", "--ws", str(ws.root)])
    roles = [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
             {"path": "Makefile", "role": "build"}, {"path": "gen/", "role": "build"},
             {"path": "src/vm_def.h", "role": "migrate", "generator": "gen/vm.py", "output": "{dir}/vm_execute.h"},
             {"path": "src/vm_execute.skl", "role": "migrate", "generator": "gen/vm.py"},
             {"path": "src/vm_execute.h", "role": "generated", "generator": "gen/vm.py"}]
    analysis(ws, roles, [{"path": "tests/", "lang": "c", "drives": "api", "strategy": "translate",
                          "reason": "unit tests", "confidence": "high"}])
    assert analysismd.verify_and_write(ws)["ok"]
    assert gaps.gaps(ws) == []
    roles[-2].pop("generator")                                # a template of no generator: an unknown language
    analysis(ws, roles, [{"path": "tests/", "lang": "c", "drives": "api", "strategy": "translate",
                          "reason": "unit tests", "confidence": "high"}])
    errs = analysismd.verify_and_write(ws)["errors"]                 # no language for it: back to the analyst
    assert any("[analyze.lang_missing]" in e and "src/vm_execute.skl" in e for e in errs)


def test_what_the_generator_writes_for_the_modules_is_named_by_the_target_profile(ws, monkeypatch):
    """Use the target profile's generator mode and output extension."""
    from tak.profiles import pairs
    srclock.unlock(ws)
    (ws.source / "gen").mkdir()
    (ws.source / "gen" / "stubs.py").write_text("print('the old generator')\n")
    (ws.source / "src" / "ops.stub.txt").write_text("add\nsub\n")
    (ws.source / "src" / "ops_arginfo.h").write_text("/* This is a generated file, edit ops.stub.txt instead. */\n"
                                                     "ADD\nSUB\n")
    main(["analyze", "facts", "--ws", str(ws.root)])
    analysis(ws, [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
                  {"path": "Makefile", "role": "build"}, {"path": "gen/", "role": "build"},
                  {"path": "src/ops_arginfo.h", "role": "generated", "generator": "gen/stubs.py"},
                  {"path": "src/ops.stub.txt", "role": "interface", "generator": "gen/stubs.py",
                   "output": "{dir}/{stem}_arginfo.h"}])
    real = pairs._target_file

    def as_go(*a, **k):
        t = real(*a, **k)
        t.lang, t.gen_out_ext, t.pkg_word = "go", "go", "Go module"
        t.generator = {"hook": "gets a `//go:generate` line that writes each `{out}`"}
        return t
    monkeypatch.setattr(pairs, "_target_file", as_go)
    crate = ws.target / "gen" / "stubs"
    crate.mkdir(parents=True)
    (crate / "Cargo.toml").write_text('[package]\nname = "gen-stubs"\n')
    (crate / "gen.py").write_text(GEN)                                    # writes <input>.rs whatever the mode
    assert toolcrate.draft_commands(ws, "gen.stubs")["target_out"] == "{input}.go"
    give(ws, "gen.stubs")
    r = gen.verify_unit(ws, "gen.stubs")
    assert r["errors"] == ["[gen.target_out] `target` wrote no <out>/{input}.go for 1 inputs: ['src/ops.stub.txt']"]
    (crate / "gen.py").write_text(GEN.replace('f + ".rs"', 'f + "." + mode'))
    assert gen.verify_unit(ws, "gen.stubs")["ok"]
    assert (gen.gdir(ws, "gen.stubs") / "go" / "src" / "ops.stub.txt.go").is_file()
    b = brief(ws, "gen", "gen.stubs")
    assert "--emit go --out {out} {inputs}" in b and "{input}.go" in b
    assert "--emit rust" not in b and ".rs`" not in b
    assert "build.rs" not in b and "include!" not in b
    assert "(each one's Go module gets a `//go:generate` line that writes each `<input>.go`)" in b


def _one_generator(ws):
    srclock.unlock(ws)
    (ws.source / "gen").mkdir()
    (ws.source / "gen" / "stubs.py").write_text("print('the old generator')\n")
    (ws.source / "src" / "ops.stub.txt").write_text("add\nsub\n")
    (ws.source / "src" / "ops_arginfo.h").write_text("/* This is a generated file, edit ops.stub.txt instead. */\n"
                                                     "ADD\nSUB\n")
    main(["analyze", "facts", "--ws", str(ws.root)])
    analysis(ws, [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
                  {"path": "Makefile", "role": "build"}, {"path": "gen/", "role": "build"},
                  {"path": "src/ops_arginfo.h", "role": "generated", "generator": "gen/stubs.py"},
                  {"path": "src/ops.stub.txt", "role": "interface", "generator": "gen/stubs.py",
                   "output": "{dir}/{stem}_arginfo.h"}])
    crate = ws.target / "gen" / "stubs"
    crate.mkdir(parents=True)
    return crate


# a generator whose command line is its own: `gen2.py <mode> <out> <input>...`, mode `tables` for the modules
GEN2 = GEN.replace("mode, out, inputs = args[1], args[3], args[4:]", "mode, out, inputs = args[0], args[1], args[2:]")


def test_the_agent_gives_its_own_command_line_and_a_target_with_no_generator_fields_runs(ws, monkeypatch):
    """Run rewritten generators through agent-provided commands for any target language."""
    from tak.profiles import pairs
    real = pairs._target_file

    def bare(*a, **k):
        t = real(*a, **k)
        t.tool_build = t.tool_run = t.gen_out_ext = t.manifest = ""
        t.generator = {}
        return t
    monkeypatch.setattr(pairs, "_target_file", bare)
    crate = _one_generator(ws)
    (crate / "gen2.py").write_text(GEN2)
    assert toolcrate.draft_commands(ws, "gen.stubs") == {}                     # nothing to draft from
    e = gen.verify_unit(ws, "gen.stubs")["errors"][0]
    assert e.startswith("[gen.commands_shape]") and "drafts" not in e
    give(ws, "gen.stubs", {"build": "test -f {dir}/gen2.py", "old": "python3 {dir}/gen2.py old {out} {inputs}",
                           "target": "python3 {dir}/gen2.py tables {out} {inputs}"})
    e = gen.verify_unit(ws, "gen.stubs")["errors"][0]
    assert e.startswith("[gen.commands_shape]") and "`target_out` is missing or empty" in e
    give(ws, "gen.stubs", {"build": "test -f {dir}/gen2.py", "old": "python3 {dir}/gen2.py old {out} {inputs}",
                           "target": "python3 {dir}/gen2.py tables {out} {inputs}", "target_out": "{input}.rs"})
    r = gen.verify_unit(ws, "gen.stubs")
    assert r["ok"], r["errors"]
    assert (r["same"], r["outputs"]) == (1, 1) and not r.get("lint")
    assert gen.out_name(ws, "src/x.txt", "gen.stubs") == "src/x.txt.rs"
    b = brief(ws, "gen", "gen.stubs")
    assert "gen.commands" not in b and "--emit" not in b
    assert "has no declared way to use a generator in a build" in b
    give(ws, "gen.stubs", {"build": "false", "old": "true", "target": "true", "target_out": "{input}.rs"})
    e = gen.verify_unit(ws, "gen.stubs")["errors"]
    assert len(e) == 1 and e[0].startswith("[gen.build] `false` failed")


def test_a_command_that_copies_the_old_files_passes_the_bytes_and_is_named(ws):
    """Report source-copying generator commands as advice and include the actual commands in REPORT.md."""
    crate = _one_generator(ws)
    (crate / "Cargo.toml").write_text('[package]\nname = "gen-stubs"\n')
    (crate / "gen.py").write_text(GEN)
    d = toolcrate.draft_commands(ws, "gen.stubs")
    give(ws, "gen.stubs", {**d, "old": "mkdir -p {out}/src && cp src/ops_arginfo.h {out}/src/"})
    r = gen.verify_unit(ws, "gen.stubs")
    assert r["ok"] and r["same"] == 1
    assert [x["check"] for x in r["lint"]] == ["gen.answer_named"] and "src/ops_arginfo.h" in r["lint"][0]["text"]
    assert "cp src/ops_arginfo.h" in "\n".join(gen.section(ws))


def test_a_target_says_how_a_build_uses_the_generator_or_the_brief_says_it_has_no_way():
    from tak.profiles.profilecheck import generator_problems
    assert generator_problems({"hook": "gets {unit} {gen_pkg} {out}", "hook_file": "x"}) == []
    assert generator_problems({}) == ["generator.hook is needed"]
    bad = generator_problems({"hook": "{crate}", "nope": "x"})
    assert any("not a key" in x for x in bad) and any("holes ['crate']" in x for x in bad)
