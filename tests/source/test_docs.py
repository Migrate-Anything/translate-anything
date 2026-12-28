"""Document relevant source files and create plan nodes only for code assigned to migration."""

import json
import shutil
import textwrap
import time

import pytest
from conftest import analysis, configure
from helpers.analyze import nxt, units_of
from helpers.flow import FILES, INT, plan
from helpers.modules import to_modules

from tak.core.util import TakError, write_json
from tak.driver import docs
from tak.phases.build.verify import verify_plan
from tak.phases.table import brief
from tak.run import config
from tak.run.ws import ModuleWorkspace
from tak.source import analyze, moduletree
from tak.testing.translated import testunits
from tak.units import plan as mplan

CODE = ["src/eval.c", "src/eval.h", "src/lexer.c", "src/lexer.h", "src/main.c", "src/parser.c", "src/parser.h"]


def roles(ws):
    """tiny-c with a dropped fuzz suite, a generator in tools/, the table it made (in git), a README."""
    for f, t in {"tests/fuzz/fuzz.c": "int fuzz;\n", "README.md": "# calc\n", "src/table.inc": "1, 2\n",
                 "tools/gen.py": "print('1, 2')\n"}.items():
        (ws.source / f).parent.mkdir(parents=True, exist_ok=True)
        (ws.source / f).write_text(t)
    analysis(ws, [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
                  {"path": "Makefile", "role": "build"}, {"path": "tools/", "role": "build"},
                  {"path": "src/table.inc", "role": "generated"}, {"path": "README.md", "role": "material"}],
             [{"path": "tests/test_eval.c", "strategy": "translate"}, {"path": "tests/fuzz/", "strategy": "drop"}])


def test_codewiki_reads_the_code_and_what_it_works_with(ws, monkeypatch):
    """The code, the tests the run keeps or translates and the docs; not the dropped tests, the build, the
    generator or what it made. CodeWiki runs in a copy of those files at the same paths."""
    roles(ws)
    assert docs.doc_files(ws) == sorted(CODE + ["README.md", "tests/test_eval.c"])
    seen = {}

    def fake(cmd, cwd, log):
        seen["cwd"] = cwd
        seen["files"] = sorted(str(p.relative_to(cwd)) for p in cwd.rglob("*") if p.is_file())
        out = ws.source_docs
        out.mkdir(parents=True, exist_ok=True)
        (out / "module_tree.json").write_text("{}")
        (out / "metadata.json").write_text(json.dumps({"generated": "x"}))
        return 0
    monkeypatch.setattr(docs, "_stream", fake)
    monkeypatch.setattr(docs, "codewiki_bin", lambda w: "codewiki")
    monkeypatch.setattr(docs, "codewiki_version", lambda b: "test")
    shutil.rmtree(ws.source_docs)
    assert docs.docs_source(ws)["ok"]
    assert seen["cwd"] == ws.tak / "src_view" and seen["files"] == docs.doc_files(ws)
    assert (seen["cwd"] / "src/eval.c").read_bytes() == (ws.source / "src/eval.c").read_bytes()


def test_a_listed_path_that_is_no_file_is_left_out_and_named(ws, monkeypatch):
    """Git still lists a file that is gone from the disk. The copy CodeWiki reads leaves it out and the job says
    so; it does not stop the docs (before, `tak docs source` died on a listed path that was a folder)."""
    import subprocess
    roles(ws)
    subprocess.run(["git", "init", "-q", str(ws.source)], check=True)
    subprocess.run(["git", "-C", str(ws.source), "add", "-A"], check=True)
    (ws.source / "README.md").unlink()
    analysis(ws, [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
                  {"path": "Makefile", "role": "build"}, {"path": "tools/", "role": "build"},
                  {"path": "src/table.inc", "role": "generated"}, {"path": "README.md", "role": "material"}],
             [{"path": "tests/test_eval.c", "strategy": "translate"}, {"path": "tests/fuzz/", "strategy": "drop"}])
    assert "README.md" in docs.doc_files(ws)

    def fake(cmd, cwd, log):
        out = ws.source_docs
        out.mkdir(parents=True, exist_ok=True)
        (out / "module_tree.json").write_text("{}")
        (out / "metadata.json").write_text(json.dumps({"generated": "x"}))
        return 0
    monkeypatch.setattr(docs, "_stream", fake)
    monkeypatch.setattr(docs, "codewiki_bin", lambda w: "codewiki")
    monkeypatch.setattr(docs, "codewiki_version", lambda b: "test")
    shutil.rmtree(ws.source_docs)
    res = docs.docs_source(ws)
    assert res["ok"] and res["not_files"] == {"count": 1, "first": ["README.md"]}
    assert not (ws.tak / "src_view" / "README.md").exists() and (ws.tak / "src_view" / "src" / "eval.c").is_file()
    assert "1 listed paths are no file on the disk" in (ws.tak / "logs" / "codewiki_source.log").read_text()


def test_the_material_of_a_copied_project_is_not_read(ws):
    """Exclude copied material from CodeWiki while retaining migrated copied code and the project's own material."""
    roles(ws)
    for f in ("doc/third_party/mathjax/MathJax.js", "doc/third_party/mathjax/LICENSE", "third_party/md5/md5.c"):
        (ws.source / f).parent.mkdir(parents=True, exist_ok=True)
        (ws.source / f).write_text("x\n")
    from tak.core.util import read_json
    r = read_json(analyze.base.roles_path(ws))
    r["entries"] += [{"path": "doc/", "role": "material", "reason": "test", "confidence": "high"},
                     {"path": "third_party/", "role": "migrate", "reason": "test", "confidence": "high"}]
    r["found"] = [{"path": p, "kind": "copied", "evidence": [f"{p}LICENSE:1"]}
                  for p in ("doc/third_party/", "third_party/md5/")]
    write_json(analyze.base.roles_path(ws), r)
    got = docs.doc_files(ws)
    assert "third_party/md5/md5.c" in got and "README.md" in got
    assert not any(f.startswith("doc/third_party/") for f in got)
    assert docs.copied_paths(ws) == ["doc/third_party/", "third_party/md5/"]


def test_another_projects_code_copied_in_is_not_read(ws):
    """`vendored` code is not given to CodeWiki, whatever the run does with it: a copy built next to the target
    (a native group), a copy in a language no native group takes (the docs site's theme), a copy a package
    replaces. A copied project the run translates is read. Without this, a library copied under a docs folder can
    be most of the files CodeWiki could read, and most of the docs' time and cost goes to them before one page is
    written."""
    roles(ws)
    for f in ("vendor/zz/zz.c", "vendor/zz/zz.h", "doc/third_party/theme/theme.py", "third_party/yaml/yaml.c",
              "third_party/md5/md5.c"):
        (ws.source / f).parent.mkdir(parents=True, exist_ok=True)
        (ws.source / f).write_text("x\n")
    copies = {"vendor/zz/": "vendored", "doc/third_party/": "vendored", "third_party/yaml/": "vendored",
              "third_party/md5/": "migrate"}
    from tak.core.util import read_json
    r = read_json(analyze.base.roles_path(ws))
    r["entries"] += [{"path": p, "role": role, "reason": "test", "confidence": "high"} for p, role in copies.items()]
    r["found"] = [{"path": p, "kind": "copied", "evidence": [f"{p}LICENSE:1"]} for p in copies]
    write_json(analyze.base.roles_path(ws), r)
    write_json(analyze.base.libraries_path(ws), {"libraries": [
        {"name": "yaml", "evidence": 'src/eval.c: #include "yaml.h"', "vendored": "third_party/yaml/"}]})
    # the three things a run does with copied code it does not translate
    assert [g["paths"] for g in analyze.split_finish.native_groups(ws, set())] == [["vendor/zz/zz.c", "vendor/zz/zz.h"]]
    assert analyze.split_finish._vendored_other(ws) == ["doc/third_party/theme/theme.py"]
    assert analyze.base.vendored_libraries(ws) == {"third_party/yaml": "yaml"}
    got = docs.doc_files(ws)
    assert "third_party/md5/md5.c" in got and "README.md" in got and set(CODE) <= set(got)
    assert not any(f.startswith(("vendor/", "doc/", "third_party/yaml/")) for f in got)
    view = docs.module_view(ws)
    assert not (view / "vendor").exists() and not (view / "doc").exists() and (view / "third_party/md5/md5.c").is_file()
    assert sorted(p.name for p in (view / "third_party").iterdir()) == ["md5"]


def _codewiki(ws, monkeypatch, exts):
    """A CodeWiki that writes an empty module tree, and reads the files with these endings (None: cannot tell)."""
    def fake(cmd, cwd, log):
        out = ws.source_docs
        out.mkdir(parents=True, exist_ok=True)
        (out / "module_tree.json").write_text("{}")
        (out / "metadata.json").write_text(json.dumps({"generated": "x"}))
        return 0
    monkeypatch.setattr(docs, "_stream", fake)
    monkeypatch.setattr(docs, "codewiki_bin", lambda w: "codewiki")
    monkeypatch.setattr(docs, "codewiki_version", lambda b: "test")
    monkeypatch.setattr(docs, "codewiki_exts", lambda b: exts)
    if ws.source_docs.exists():
        shutil.rmtree(ws.source_docs)


def test_what_codewiki_is_given_is_counted_before_it_runs(ws, monkeypatch):
    """The docs job says how many files and bytes of each role CodeWiki is given (the ones with an ending it reads),
    in its log, its result and the run's state: a run that spends hours in CodeWiki shows on what."""
    from tak.run import trust
    roles(ws)
    _codewiki(ws, monkeypatch, {".c", ".h", ".js"})
    res = docs.docs_source(ws)
    size = {f: (ws.source / f).stat().st_size for f in [*CODE, "tests/test_eval.c"]}
    code, test = sum(size[f] for f in CODE), size["tests/test_eval.c"]
    assert res["input"] == {"files": 8, "bytes": code + test, "by_ending": True, "context": [],
                            "roles": {"migrate": {"files": 7, "bytes": code}, "test": {"files": 1, "bytes": test}}}
    assert list(res["input"]["roles"]) == ["migrate", "test"]                  # the heaviest role first
    assert ws.state["codewiki"]["input"] == res["input"]
    log = (ws.tak / "logs" / "codewiki_source.log").read_text()
    assert f"tak: CodeWiki is given 8 files it reads, {(code + test) / 1e6:.2f} MB: migrate 7 (" in log
    assert not [x for x in trust.lines(ws) if x.get("kind") == "docs.input_mostly_context"]


def test_a_source_codewiki_reads_no_file_of_goes_on_without_docs(ws, monkeypatch):
    """A module of files with no ending CodeWiki reads (a launcher script with none), in a repo of a language it does
    read: CodeWiki is not started (it would end with an error, on every try), the docs count as made with an empty
    module tree, and the warnings book says so."""
    from tak.run import trust
    roles(ws)
    _codewiki(ws, monkeypatch, {".other"})
    monkeypatch.setattr(docs, "_stream", lambda *a: pytest.fail("CodeWiki was started on files it does not read"))
    res = docs.docs_source(ws)
    assert res["ok"] and "none of the" in res["skipped"] and res["input"]["files"] == 0
    assert docs.finished(ws.source_docs) and json.loads((ws.source_docs / "module_tree.json").read_text()) == {}
    assert ws.state["codewiki"]["ok"] and ws.state["codewiki"]["skipped"] == res["skipped"]
    (w,) = [x for x in trust.lines(ws) if x.get("kind") == "docs.codewiki_failed"]
    assert w["phase"] == "docs" and w["action"] == "gone_on" and w["errors"] == [res["skipped"]]
    assert docs.docs_source(ws)["cached"]                            # asked again: made once


def test_a_view_of_mostly_files_the_run_does_not_translate_is_a_warning(ws, monkeypatch):
    """When the files the run does not translate weigh more than the code and the tests, the run goes on and the
    warnings book names the heaviest folders (acorn: 4.2 MB of other projects' builds kept as benchmark input,
    against 1.9 MB of code). Not said when CodeWiki's endings cannot be told: every file would count."""
    from tak.run import trust
    roles(ws)
    big = sum((ws.source / f).stat().st_size for f in [*CODE, "tests/test_eval.c"]) + 1
    for f, n in {"bench/fixtures/lib/ember.js": big, "bench/fixtures/react.js": 10, "site/app.js": 20}.items():
        (ws.source / f).parent.mkdir(parents=True, exist_ok=True)
        (ws.source / f).write_text("x" * n)
    from tak.core.util import read_json
    r = read_json(analyze.base.roles_path(ws))
    r["entries"] += [{"path": p, "role": "material", "reason": "test", "confidence": "high"}
                     for p in ("bench/", "site/")]
    write_json(analyze.base.roles_path(ws), r)

    def warned():
        return [x for x in trust.lines(ws) if x.get("kind") == "docs.input_mostly_context"]
    _codewiki(ws, monkeypatch, None)
    res = docs.docs_source(ws)
    assert res["ok"] and not res["input"]["by_ending"] and res["input"]["roles"]["material"]["files"] == 4  # README too
    assert "every file is counted" in (ws.tak / "logs" / "codewiki_source.log").read_text() and not warned()
    _codewiki(ws, monkeypatch, {".c", ".h", ".js"})
    res = docs.docs_source(ws)
    assert res["ok"] and res["input"]["roles"]["material"] == {"files": 3, "bytes": big + 30}
    assert res["input"]["context"] == [{"dir": "bench/fixtures/", "role": "material", "bytes": big + 10},
                                       {"dir": "site/", "role": "material", "bytes": 20}]
    (w,) = warned()
    assert w["phase"] == "docs" and w["action"] == "gone_on" and "CodeWiki reads them all the same" in w["next"]
    assert f"{(big + 30) / 1e6:.2f} MB of files the run does not translate" in w["errors"][0]
    assert "bench/fixtures/ (material, " in w["errors"][0] and "site/ (material, " in w["errors"][0]


def test_a_repo_of_code_only_reads_all_of_it(ws):
    analysis(ws, [{"path": p, "role": "migrate"} for p in ("src/", "tests/", "Makefile")])
    assert docs.doc_files(ws) == sorted(CODE + ["Makefile", "tests/test_eval.c"])


def test_a_module_reads_its_own_code_and_tests(mws):
    """A module of a split repo: its code and tests only, not the build or the roles of the whole repo, which every
    module would read again."""
    to_modules(mws)
    m = ModuleWorkspace(mws, "cli")
    mine = analyze.base.files_with(m, "migrate")
    assert mine and docs.doc_files(m) == sorted(mine + analyze.base.files_with(m, "test"))
    assert "Makefile" not in docs.doc_files(m) and not any(f.startswith("src/core/") for f in docs.doc_files(m))


def test_a_module_of_tests_gets_no_plan(ws):
    """A module of only test files: no planner, no units; the planner reads its page; the tests stage still
    translates the file."""
    roles(ws)
    tree_p = ws.source_docs / "module_tree.json"
    t = json.loads(tree_p.read_text())
    t["Eval_Tests"] = {"components": ["tests/test_eval.c::main"], "children": {}}
    write_json(tree_p, t)
    g = ws.source_docs / "temp" / "dependency_graphs"
    g.mkdir(parents=True, exist_ok=True)
    write_json(g / "tests.json", {"tests/test_eval.c::main": {"source_code": "int main(void) { return 0; }",
                                                              "depends_on": ["src/eval.c::eval_node"]}})
    tree = moduletree.tree(ws)
    assert mplan.context_nodes(ws, tree) == {"Eval_Tests"} and tree.has_code("Evaluator")
    b = brief(ws, "plan", "ROOT")
    assert "Children with no code to translate" in b and "`Eval_Tests`" in b
    assert "none inside another's: Expression_Frontend, Evaluator, CLI" in b
    plan(ws, "ROOT", {"target_module": "", "integration_files": INT["ROOT"], "api": [],
                      # src/eval.h: in no module
                      "units": [{"id": "ROOT__eval_h", "sources": ["src/eval.h"], "owned_files": ["calc/src/h.rs"]}]})
    assert verify_plan(ws, "ROOT")["ok"], ws.receipt("plan", "ROOT")["errors"]
    ws.set_phase("plan")
    assert {u["id"] for u in units_of(nxt(ws))} == {"Expression_Frontend", "Evaluator", "CLI"}
    assert "Eval_Tests" not in {u.node for u in mplan.build_units(ws, moduletree.tree(ws))}
    assert [u["source_files"] for u in testunits.inventory(ws)["units"] if u["id"].startswith("t.")] == \
        [["tests/test_eval.c"]]


def test_a_plan_may_not_write_another_stages_files(ws, monkeypatch):
    """A file in a generator's crate is the gen phase's (a file under the target's test folders is no longer looked
    at)."""
    from tak.units import gen
    plan(ws, "ROOT", {"target_module": "", "integration_files": INT["ROOT"]})
    monkeypatch.setattr(gen, "units", lambda w: {"gen.mktable": "tools/gen.py"})
    plan(ws, "CLI", {"target_module": "calc/src/main.rs", "owned_files": FILES["CLI"] + ["gen/mktable/src/lib.rs"]})
    (err,) = [e for e in verify_plan(ws, "CLI")["errors"] if "package of" in e]
    assert "gen/mktable/src/lib.rs" in err and "`gen.mktable`" in err
    plan(ws, "CLI", {"target_module": "calc/src/main.rs", "owned_files": FILES["CLI"]})
    assert not [e for e in verify_plan(ws, "CLI")["errors"] if "tests go" in e or "crate of" in e]


def test_codewiki_stopped_by_a_busy_gateway_runs_again_after_a_wait(ws, monkeypatch):
    """Retry temporary gateway credential exhaustion; stop on invalid keys and CodeWiki errors."""
    roles(ws)
    monkeypatch.setenv("GATEWAY_STEP", "0")
    monkeypatch.setattr(docs.time, "sleep", lambda s: None)
    monkeypatch.setattr(docs, "codewiki_bin", lambda w: "codewiki")
    monkeypatch.setattr(docs, "codewiki_version", lambda b: "test")
    errs = [("openai.AuthenticationError: Error code: 401 - {'error': {'message': 'No active credentials for provider: "
             "openai-compatible-chat-1.', 'type': 'authentication_error'}}"),
            "Error code: 429 - {'error': {'message': 'All credentials for model M are cooling down'}}"]
    calls = []

    def fake(cmd, cwd, log):
        calls.append(1)
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a") as fh:
            if len(calls) <= len(errs):
                fh.write(errs[len(calls) - 1] + "\n")
                return 1
        out = ws.source_docs
        out.mkdir(parents=True, exist_ok=True)
        (out / "module_tree.json").write_text("{}")
        (out / "metadata.json").write_text(json.dumps({"generated": "x"}))
        return 0
    monkeypatch.setattr(docs, "_stream", fake)
    shutil.rmtree(ws.source_docs)
    assert docs.docs_source(ws)["ok"] and len(calls) == 3
    log = (ws.tak / "logs" / "codewiki_source.log").read_text()
    assert "tak: CodeWiki stopped on the model's API (gateway_down: 401" in log and "(session_limit: 429" in log
    waits = (ws.tak / "runlog" / "waits.jsonl").read_text()
    assert "codewiki source: gateway_down" in waits

    calls.clear()
    errs[:] = ["Error code: 401 - {'error': {'code': 'AUTH_002', 'message': 'Invalid API key'}}"] * 5
    shutil.rmtree(ws.source_docs)
    with pytest.raises(TakError):
        docs.docs_source(ws)
    assert len(calls) == 1


def test_codewiki_stops_at_once_when_the_api_answers_again_only_past_the_wait_limit(ws, monkeypatch):
    """Stop immediately when retry_after exceeds the wait limit; wait for shorter delays."""
    roles(ws)
    monkeypatch.setenv("GATEWAY_STEP", "0")
    monkeypatch.setattr(docs.time, "sleep", lambda s: None)
    monkeypatch.setattr(docs, "codewiki_bin", lambda w: "codewiki")
    monkeypatch.setattr(docs, "codewiki_version", lambda b: "test")
    quota = ("openai.RateLimitError: Error code: 429 - {'error': {'message': 'This API key reached its weekly usage "
             "quota (100%). Resets in 2d 20h 49m.', 'type': 'rate_limit_error', 'code': 'usage_limit_exceeded', "
             "'retry_after': SECS, 'reset_at': '2026-11-17T16:59:59.553Z'}}")
    errs, calls = [quota.replace('SECS', '247702')], []

    def fake(cmd, cwd, log):
        calls.append(1)
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a") as fh:
            if len(calls) <= len(errs):
                fh.write(errs[len(calls) - 1] + "\n")
                return 1
        ws.source_docs.mkdir(parents=True, exist_ok=True)
        (ws.source_docs / "module_tree.json").write_text("{}")
        (ws.source_docs / "metadata.json").write_text(json.dumps({"generated": "x"}))
        return 0
    monkeypatch.setattr(docs, "_stream", fake)
    shutil.rmtree(ws.source_docs)
    with pytest.raises(TakError, match="answers again in 68 h 48 min, past the wait limit"):
        docs.docs_source(ws)
    assert len(calls) == 1 and not (ws.tak / "runlog" / "waits.jsonl").exists()
    assert docs.retry_after(quota.replace('SECS', '60')) == 60 and docs.retry_after("Error code: 429 - busy") is None
    calls.clear()
    errs[:] = [quota.replace('SECS', '60')]                                  # a minute: it waits and runs CodeWiki again
    assert docs.docs_source(ws)["ok"] and len(calls) == 2


def _codewiki_with(tmp_path, help_text):
    b = tmp_path / "codewiki"
    b.write_text(f"#!/bin/sh\necho '{help_text}'\n")
    b.chmod(0o755)
    return str(b)


def _run_docs(ws, monkeypatch):
    """docs_source with CodeWiki's run replaced: the command line it was given."""
    cmds = []

    def fake(cmd, cwd, log):
        cmds.append(cmd)
        ws.source_docs.mkdir(parents=True, exist_ok=True)
        (ws.source_docs / "module_tree.json").write_text("{}")
        (ws.source_docs / "metadata.json").write_text(json.dumps({"generated": "x"}))
        return 0
    monkeypatch.setattr(docs, "_stream", fake)
    monkeypatch.setattr(docs, "codewiki_version", lambda b: "test")
    shutil.rmtree(ws.source_docs)
    assert docs.docs_source(ws)["ok"] and len(cmds) == 1
    return cmds[0]


def test_codewiki_cuts_a_module_of_the_source_again_only_from_the_unit_budget(ws, tmp_path, monkeypatch):
    """A leaf of the docs' tree is the planner's draft of one unit, so CodeWiki is told to cut a module into
    sub-modules from the size tak says a unit may be (config leaf_token_budget), not from its own number, which is
    that of a page to read: with it, a project of many small files got leaves a fifth of the budget, and a unit
    for nearly each of them."""
    roles(ws)
    configure(ws, codewiki_bin=_codewiki_with(tmp_path, "--max-token-per-leaf-module INTEGER"))
    assert docs.size_flags(ws) == ["--max-token-per-leaf-module", "24000"]
    cmd = _run_docs(ws, monkeypatch)
    assert cmd[cmd.index("--max-token-per-leaf-module") + 1] == "24000"
    configure(ws, leaf_token_budget=9000)                                    # the budget of the run, whatever it is
    cmd = _run_docs(ws, monkeypatch)
    assert cmd[cmd.index("--max-token-per-leaf-module") + 1] == "9000"


def test_codewiki_joins_modules_under_a_minimum_that_follows_the_size_of_the_project(ws, tmp_path, monkeypatch):
    """A run costs about its number of leaves, and CodeWiki's clustering makes modules far under what a unit may be
    (its own minimum is 1,000 tokens). tak passes a minimum picked from the project's lines of code, so CodeWiki joins
    the small ones itself; a number in the config is passed as it is, 0 passes none, and so does a project nobody
    counted the lines of."""
    roles(ws)
    configure(ws, codewiki_bin=_codewiki_with(tmp_path, "--max-token-per-leaf-module INTEGER --min-token-per-module"))
    st = ws.state

    def lines(n):
        st["loc"] = {"source": {"code": n}} if n else {}
        st.pop("auto_size", None)                                            # a run asks once: see the test below
        ws.save()
        return docs.leaf_min_tokens(ws)
    assert [lines(n) for n in (300, 49_999, 50_000, 199_999, 200_000, 499_999, 500_000, 3_000_000)] == [
        24_000, 24_000, 60_000, 60_000, 120_000, 120_000, 240_000, 240_000]
    assert lines(0) is None and docs.size_flags(ws) == ["--max-token-per-leaf-module", "24000"]
    lines(40_000)
    cmd = _run_docs(ws, monkeypatch)
    assert cmd[cmd.index("--min-token-per-module") + 1] == "24000"
    assert cmd[cmd.index("--max-token-per-leaf-module") + 1] == "24000"
    configure(ws, leaf_min_tokens=9000)
    assert docs.size_flags(ws)[-2:] == ["--min-token-per-module", "9000"]
    configure(ws, leaf_min_tokens=0)
    assert "--min-token-per-module" not in docs.size_flags(ws)


def test_the_unit_budget_follows_the_size_of_the_project_like_the_smallest_module(ws, tmp_path):
    """With leaves joined up to a minimum that grows with the project and a budget left at 24,000, the size advice
    told the planner of a joined leaf to cut it again (60,000 tokens is over 1.5x 24,000). The budget's default is
    `auto`, the same size as the minimum's: CodeWiki gets one number for both flags, and the planner, the size advice
    and the review's batches read it too. A number in the config is still the budget; a project nobody counted the
    lines of keeps 24,000.
    The size is picked once: the lines are counted again after the analysis, and a run must not change the size of
    a unit between its docs and its plans."""
    roles(ws)
    configure(ws, codewiki_bin=_codewiki_with(tmp_path, "--max-token-per-leaf-module INTEGER --min-token-per-module"))
    st = ws.state
    st["loc"] = {}                                                           # no line counter on the machine
    ws.save()
    assert ws.config["leaf_token_budget"] == "auto" and ws.unit_budget == 24_000 and "auto_size" not in st
    st["loc"] = {"source": {"code": 120_000}}
    ws.save()
    assert ws.unit_budget == 60_000
    assert docs.size_flags(ws) == ["--max-token-per-leaf-module", "60000", "--min-token-per-module", "60000"]
    st["loc"] = {"source": {"code": 30_000}}                                 # counted again, fewer files
    ws.save()
    ws.reload()
    assert ws.unit_budget == 60_000 and docs.leaf_min_tokens(ws) == 60_000
    configure(ws, leaf_token_budget=9000)
    assert ws.unit_budget == 9000
    assert docs.size_flags(ws) == ["--max-token-per-leaf-module", "9000", "--min-token-per-module", "60000"]
    assert config.value_error({"leaf_token_budget": "auto"}) is None and config.value_error({"leaf_token_budget": 9000}) is None
    assert all("leaf_token_budget" in config.value_error({"leaf_token_budget": v}) for v in ("big", 0, -5, 2.5, True))


def test_an_older_codewiki_without_the_leaf_flag_still_runs(ws, tmp_path, monkeypatch):
    """A CodeWiki whose `generate` does not take the flag is run without it (it cuts by its own config), and the
    log of the docs says so: passing it a flag it does not know would stop the run at its first step."""
    roles(ws)
    configure(ws, codewiki_bin=_codewiki_with(tmp_path, "--max-tokens INTEGER"))
    ws.state["loc"] = {"source": {"code": 40_000}}          # counted here: a machine with no line counter passes none
    ws.state.pop("auto_size", None)
    ws.save()
    cmd = _run_docs(ws, monkeypatch)
    assert "--max-token-per-leaf-module" not in cmd
    log = (ws.tak / "logs" / "codewiki_source.log").read_text()
    assert "has no --max-token-per-leaf-module flag" in log
    assert "--min-token-per-module" not in cmd and "has no --min-token-per-module flag" in log


def test_codewiki_that_asks_a_question_gets_its_default_answer(tmp_path):
    """Supply default answers to CodeWiki prompts when resuming incomplete output unattended."""
    asks = tmp_path / "asks.py"
    asks.write_text("import sys\nline = sys.stdin.readline()\nif not line:\n    sys.exit('Aborted!')\n"
                    "print('answer', repr(line))\n")
    import sys
    log = tmp_path / "cw.log"
    assert docs._stream([sys.executable, str(asks)], tmp_path, log) == 0
    assert "answer '\\n'" in log.read_text()


# How caw's sleep looks in a real CodeWiki log: its logger's line, wrapped by the console, then the [Metadata] line.
CAW_LOG = (b"[Assistant] You've hit your 5-hour limit \xc2\xb7 resets 6\xe2\x80\xa6\n"
           b"[Metadata] duration=2110ms  tokens=2in/135out  cost=$0.1423\n"
           b"[11/24/26 03:01:26] WARNING  Usage limit reached. Auto-waiting 213  agent.py:376\n"
           b"                             min before resuming.                               \n"
           b"[Metadata] auto_wait=sleeping 213min until limit resets\n"
           b"[User] Usage limit reached earlier, now you ma\xe2\x80\xa6\n")


def test_a_sleep_of_caw_is_read_once_from_its_metadata_line():
    """One sleep is one record: the logger's line is not read, a quote in the middle of a line is no sleep, and a
    line not yet ended waits for the next read."""
    assert docs.caw_sleeps(CAW_LOG) == ([213], len(CAW_LOG))
    assert docs.caw_sleeps(b"[Result] grep says: [Metadata] auto_wait=sleeping 5min until limit resets\n")[0] == []
    assert docs.caw_sleeps(b"[Metadata] auto_wait=sleeping 213min") == ([], 0)
    assert docs.caw_sleeps(b"[Metadata] agent=claude_code  model=m\n")[0] == []


def _cw_fake(ws, monkeypatch, lines: bytes, wait_for_record: bool):
    """A CodeWiki that writes `lines` into its log, waits (when asked) until tak has written a wait, then finishes."""
    roles(ws)
    monkeypatch.setattr(docs, "codewiki_bin", lambda w: "codewiki")
    monkeypatch.setattr(docs, "codewiki_version", lambda b: "test")
    waits = ws.top.tak / "runlog" / "waits.jsonl"

    def fake(cmd, cwd, log):
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "ab") as fh:
            fh.write(lines)
        for _ in range(500 if wait_for_record else 0):
            if waits.exists():
                break
            time.sleep(0.01)
        ws.source_docs.mkdir(parents=True, exist_ok=True)
        (ws.source_docs / "module_tree.json").write_text("{}")
        (ws.source_docs / "metadata.json").write_text(json.dumps({"generated": "x"}))
        return 0
    monkeypatch.setattr(docs, "_stream", fake)
    shutil.rmtree(ws.source_docs)
    return waits


def test_codewiki_that_sleeps_on_a_usage_limit_has_its_wait_written_while_it_runs(ws, monkeypatch):
    """CodeWiki on an agent program does not stop on a usage limit: caw sleeps in it. The sleep is a wait on the
    limit, written when it is seen, so a budget read while the run goes on leaves it out."""
    monkeypatch.setattr(docs, "_CAW_POLL", 0.02)
    waits = _cw_fake(ws, monkeypatch, CAW_LOG, wait_for_record=True)
    res = docs.docs_source(ws)
    recs = [json.loads(x) for x in waits.read_text().splitlines()]
    assert [(r["seconds"], r["reason"], r["phase"]) for r in recs] == [(213 * 60, "codewiki source: session_limit",
                                                                       ws.state["phase"])]
    assert res["ok"] and res["waited_s"] == 213 * 60


def test_a_sleep_seen_only_after_codewiki_ended_is_no_wait(ws, monkeypatch):
    """A sleep line first read after CodeWiki has ended is a sleep that is over (or never began): a wait written then
    would take the next hours of work off. A CodeWiki that never sleeps writes no wait either."""
    monkeypatch.setattr(docs, "_CAW_POLL", 60.0)
    waits = _cw_fake(ws, monkeypatch, CAW_LOG, wait_for_record=False)
    res = docs.docs_source(ws)
    assert res["ok"] and "waited_s" not in res and not waits.exists()
    monkeypatch.setattr(docs, "_CAW_POLL", 0.02)
    waits = _cw_fake(ws, monkeypatch, b"[Metadata] agent=claude_code  model=m\n", wait_for_record=False)
    res = docs.docs_source(ws)
    assert res["ok"] and "waited_s" not in res and not waits.exists()


def test_a_real_codewiki_process_that_sleeps_gets_its_wait_before_it_ends(ws, monkeypatch, tmp_path):
    """Through the real `_stream`: a process prints caw's line, and ends well only if tak wrote the wait meanwhile."""
    import sys
    roles(ws)
    monkeypatch.setattr(docs, "_CAW_POLL", 0.02)
    waits = ws.top.tak / "runlog" / "waits.jsonl"
    cw = tmp_path / "codewiki"
    cw.write_text(f"#!{sys.executable}\n" + textwrap.dedent(f"""\
        import pathlib, sys, time
        print("[Metadata] auto_wait=sleeping 7min until limit resets", flush=True)
        waits = pathlib.Path({str(waits)!r})
        for _ in range(1000):
            if waits.exists():
                break
            time.sleep(0.01)
        else:
            sys.exit("no wait written")
        out = pathlib.Path(sys.argv[sys.argv.index("-o") + 1])
        out.mkdir(parents=True, exist_ok=True)
        (out / "module_tree.json").write_text("{{}}")
        (out / "metadata.json").write_text("{{}}")
        """))
    cw.chmod(0o755)
    monkeypatch.setattr(docs, "codewiki_bin", lambda w: str(cw))
    monkeypatch.setattr(docs, "codewiki_version", lambda b: "test")
    shutil.rmtree(ws.source_docs)
    assert docs.docs_source(ws)["ok"]
    assert [json.loads(x)["seconds"] for x in waits.read_text().splitlines()] == [7 * 60]
