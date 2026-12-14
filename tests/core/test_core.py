import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import FIX, configure, profiles_at
from helpers.core import _nextest_stream, read_nextest

from tak.boundary import design
from tak.core.util import TakError, read_json


def test_tree_structure_and_edges():
    from tak.source.tree import ROOT, ModuleTree
    t = ModuleTree(FIX / "tiny-c-docs")
    assert t.nodes[ROOT].children == ["Expression_Frontend", "Evaluator", "CLI"]
    assert t.get("Lexer").level == 2 and t.get("Lexer").is_leaf
    # deepest listing wins ownership
    assert t.owner["src/lexer.c::lexer_next"] == "Lexer"
    e = t.module_edges()
    assert e["Parser"] == {"Lexer"}
    assert e["CLI"] == {"Parser", "Evaluator"}
    assert e["Evaluator"] == {"Parser"}
    skim = t.skim()
    lex = next(s for s in skim if s["name"] == "Lexer")
    assert lex["token_est"] > 0 and "tokenizes" in lex["summary"]
    assert t.files("Expression_Frontend") == ["src/lexer.c", "src/lexer.h", "src/parser.c", "src/parser.h"]


def test_scc_orders_dependencies_first():
    from tak.source.tree import scc_condense
    edges = {"a": {"b"}, "b": {"c"}, "c": {"b"}, "d": set()}
    cid, _comps = scc_condense(["a", "b", "c", "d"], edges)
    assert cid["b"] == cid["c"]
    assert cid["a"] > cid["b"]


def test_parse_cargo_json_and_scope(ws):
    from helpers.core import read_cargo

    from tak.run.build import scope_view
    line = json.dumps({"reason": "compiler-message", "manifest_path": str(ws.target / "Cargo.toml"),
                       "message": {"level": "error", "rendered": "E1", "spans": [{"file_name": "src/a.rs", "is_primary": True, "line_start": 3}]}})
    d = read_cargo(ws, line + "\nnot json\n")
    assert d == [{"level": "error", "file": "src/a.rs", "line": 3, "text": "E1"}]
    res = {"ok": False, "cmd": "x", "errors_total": 1, "error_index": [{"file": "src/a.rs", "text": "E1"}]}
    assert scope_view(res, ["src/b.rs"])["scope_ok"] is True
    assert scope_view(res, ["./src/a.rs"])["scope_ok"] is False


def test_parse_nextest():
    s = "\n".join(json.dumps(o) for o in [
        {"type": "suite", "event": "started", "test_count": 2},
        {"type": "test", "event": "started", "name": "c::t$a"},
        {"type": "test", "event": "ok", "name": "c::t$a"},
        {"type": "test", "event": "failed", "name": "c::t$b", "stdout": "boom"}])
    r = read_nextest("garbage\n" + s)
    assert (r["total"], r["passed"], r["failed"], r["pass_rate"]) == (2, 1, 1, 0.5)
    assert r["tests"][1] == {"name": "b", "path": "c/t", "status": "fail", "stdout": "boom"}   # the script's


def test_parse_nextest_ignored_and_cut_short():
    """Ignored tests are not in the parser's total (count_ignored adds them back); tests lost in a suite that never
    ended count as not passed."""
    r = read_nextest(_nextest_stream())
    assert (r["total"], r["passed"], r["failed"], r["ignored"]) == (5, 2, 1, 2)   # a: ok+bad; b: x + 2 lost
    assert sorted(r["ignored_names"]) == ["skip1", "skip2"]


def test_an_ignored_translated_test_counts_as_not_passed_unless_the_source_skips_it(ws):
    """inih: the translator marked test_alloc #[ignore] and the round said 93/93; cJSON-sonnet2 hid 23 that way.
    Now an ignored test counts as not passed; one the source skips too is a case of its unit's map (`skip`)."""
    from conftest import analysis

    from tak.phases.table import brief
    from tak.testing.translated import testmap
    from tak.testing.translated.tests import count_ignored
    analysis(ws, [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
                  {"path": "Makefile", "role": "build"}])
    unit = "t.tests_test_eval.c"
    from tak.core.util import write_json
    from tak.testing.translated import testunits
    write_json(testunits.inventory_path(ws), {"at": "", "total_files": 1, "units": [
        {"id": unit, "source_files": ["tests/test_eval.c"], "bytes": 1, "candidates": []}]})

    def put_map(cases):
        p = ws.root / "map.json"
        p.write_text(json.dumps({"cases": cases}))
        testmap.submit(ws, unit, str(p))
        return {"cases": cases}

    s = _nextest_stream()
    r = count_ignored(ws, read_nextest(s))
    assert (r["total"], r["passed"], r["ignored_unexplained"]) == (7, 2, ["skip1", "skip2"])
    with pytest.raises(TakError, match="`skip`"):          # a skipped case has its tests, which skip themselves
        put_map([{"source": "tests/test_eval.c:8", "name": "test_precedence", "target": [], "skip": "#if 0"}])
    skip = {"source": "tests/test_eval.c:8", "name": "test_precedence", "target": ["skip1"],
            "skip": "#if 0 around it in the source"}
    put_map([skip])
    r = count_ignored(ws, read_nextest(s))
    assert (r["total"], r["ignored_unexplained"], r["skipped_by_source"]) == (6, ["skip2"], ["skip1"])
    assert r["pass_rate"] == round(2 / 6, 4)
    assert '"skip"' in brief(ws, "tests", unit) and "tak tests map" in brief(ws, "tests", unit)
    # a source case the target cannot have (cJSON-sonnet2: "Rust references cannot be NULL"): a `none` of the map,
    # out of the total only when the test-judge agrees
    from tak.phases.measure import measure
    from tak.testing.translated.tests import NA, na_verdict, verify_na

    def parts():
        return {p.key: p for p in measure.parts(ws, measure.LATE)}
    assert NA not in parts()                                              # nothing recorded: nothing to judge
    na = {"source": "tests/test_eval.c:11", "name": "test_div_zero", "target": [], "none": "na",
          "why": "checks a NULL node; Rust references cannot be NULL"}
    assert testmap._sync_na(ws, unit, put_map([skip, na])) == []
    key = "tests/test_eval.c::test_div_zero"
    assert not parts()[NA].done and parts()[NA].page                      # a part of the measure: its page says how
    assert key in brief(ws, "tests", NA) and "can pass a null where" in brief(ws, "tests", NA)
    assert not verify_na(ws)["ok"]
    na_verdict(ws, key, "agree", "eval_node takes &Node; no export layer: no caller can pass NULL")
    assert verify_na(ws)["ok"] and testmap.refused(ws, unit) == {}
    na_verdict(ws, key, "disagree", "the C-ABI export layer takes a pointer: a C caller can pass NULL")
    # cJSON: the judge refused 9 claims whose tests were never written, and they left the total. Now a refused case
    # the map still leaves out counts as not passed, and the page of its unit says so
    assert set(testmap.refused(ws, unit)) == {key}
    r = count_ignored(ws, read_nextest(s))
    assert r["not_written"] == [key] and r["total"] == 7
    from tak.phases.measure.brief_tests import _judge_note
    assert "a C caller can pass NULL" in _judge_note(ws, unit) and "never mark it ignored" in _judge_note(ws, unit)
    put_map([skip, {"source": na["source"], "name": na["name"], "target": ["null_root"]}])
    assert testmap.refused(ws, unit) == {} and count_ignored(ws, read_nextest(s))["not_written"] == []


def test_parse_nextest_keeps_failure_reason():
    r = read_nextest(json.dumps({"type": "test", "event": "failed", "name": "c::t$hang",
                                  "reason": "time limit exceeded"}))
    assert r["tests"][0]["status"] == "fail"
    assert r["tests"][0]["stdout"].startswith("[nextest: time limit exceeded]")


def test_rust_target_ships_a_per_test_time_limit():
    import tomllib
    from conftest import ROOT
    rust = ROOT / "profiles" / "targets" / "rust"
    prof = tomllib.loads((rust / "target.toml").read_text())
    assert "--tool-config-file tak:{target_dir}/nextest.toml" in prof["target"]["test"]
    cfg = tomllib.loads((rust / "nextest.toml").read_text())
    assert cfg["profile"]["default"]["slow-timeout"]["terminate-after"] >= 1


@pytest.mark.parametrize("pair,langs", [("c-rust", ("c", "rust")), ("python-rust", ("python", "rust"))])
def test_composed_profile_equals_the_old_pair(pair, langs):
    """profiles/: langs/ + targets/ + bridges/ give exactly the facts the old pairs/<pair>/ held."""
    import dataclasses

    from conftest import FIX, ROOT

    from tak.profiles import pairs
    profiles_at(ROOT / "profiles")
    p = pairs.load_profile(*langs)
    old = json.loads((FIX / "old_profiles" / f"{pair}.json").read_text())
    new = {"source": dataclasses.asdict(p.source), "target": dataclasses.asdict(p.target)}
    # the profile's folder is filled in the test command when it is loaded (pairs.fill_readers)
    new["target"]["test"] = new["target"]["test"].replace(shlex.quote(str(p.target_dir)), "{pair_dir}")
    # facts moved out of tak/*.py into the profiles since (milestone 3) are new keys, not changes
    added = {"source": {"entry_hints", "import_form", "import_exts", "index_stem", "local_names_from", "tools",
                        "comments", "decl_regex", "decl_type_regex", "main_regex", "embedded", "native_build",
                        "system_decls", "linkage", "linkage_block_regex", "linkage_decl_regex",
                        "member_scope_regex", "mangled_regex", "demangle", "setup_error", "test_case", "test_list",
                        "keywords", "semantics", "skip_dirs", "import_aliases", "dev_words",
                        "installed", "run_env", "coverage", "error_kind", "idiom", "in_faces", "caller_use",
                        # Language facts come from source profiles.
                        "ref_regex", "build_files", "write_call", "import_roots", "regions", "name_fold",
                        #a language's own path words, out of tak/source/analyze/names.py
                        "import_sep", "import_self",
                        # Python's manifests read by regexes of its profile, not by tak
                        "manifest_deps"},
             "target": {"item_def_regex", "module_dir", "empty_fn_regex", "tool_build", "tool_run",
                        "tool_archive", "fn_body", "lockfile", "std_only_rule", "std_only_native", "test_filter",
                        "out_dir", "out_dir_env", "snippet_file", "diag_regex", "pkg_word", "nested_comments",
                        "manifest_metadata", "test_list", "symbols", "gen_out_ext", "generator",
                        "layout", "export_c", "out_faces", "manifest_names", "manifest_name_fold", "example_files", "example_file", "example_run",
                            "grammar_tools", "semantics", "fmt_fix", "coverage", "error_kind",
                            "idiom",
                            # Profiles declare the tools their commands need.
                            "tools",
                            # the target's small program, the drafted recipe's sample
                            "sample",
                            # the packages command, the kit's reader beside the profile
                            "packages"}}
    for k in ("spike_main", "spike_stub"):       #tak fills no template; the agent writes the whole spike
        old["target"].pop(k, None)
    for k in ("test_marker", "inline_test_marker"):   #the test map, no marker count
        old["target"].pop(k, None)
    #nextest's reader is a script beside the profile (runner/nextest.py), not a name of tak's
    assert old["target"].pop("test_parser") == "nextest_libtest_json"
    assert new["target"].pop("test_parser").endswith("/runner/nextest.py results")
    # cargo's build messages are read by a script beside the profile too (runner/cargo.py)
    assert old["target"].pop("diagnostics") == "cargo_json"
    assert new["target"].pop("diagnostics").endswith("/runner/cargo.py build")
    # the cargo reader is a script beside the profile (packages/cargo.py), named by [target.packages]
    assert old["target"].pop("dep_parser") == "cargo"
    # no registry is read: the spike's fetch and build are the measure
    assert old["target"].pop("registry_url").startswith("https://crates.io/")
    assert new["target"]["packages"]["cmd"].endswith("/packages/cargo.py --skip target")
    for side in ("source", "target"):
        for k in ("comments", "nested_comments", "text_blocks"):    # the `lexical` table replaced them
            old[side].pop(k, None)
        old[side].pop("import_regex", None)         # the parser reads imports (syntax.scm)
        added[side].add("lexical")
        added[side].add("syntax")                   # the parser's grammar and queries (tak/core/syntax.py)
        for k in set(new[side]) - set(old[side]):
            assert not new[side][k] or k in added[side], (side, k)
            del new[side][k]
    # a target holds no source field (a Target is no Side): those were all empty there
    source_only = {f.name for f in dataclasses.fields(pairs.Side)} - {f.name for f in dataclasses.fields(pairs.Target)}
    for k in sorted(source_only & set(old["target"])):
        assert not old["target"].pop(k), k
    assert "--gh-lang" in new["source"].pop("dependents") and old["source"].pop("dependents")
    if langs[0] == "c":       # the C headers moved from tak/source/depscan.py C_STD_HEADERS into the profile
        assert {"stdio.h", "sys/types.h"} <= set(new["source"]["stdlib"]) and old["source"]["stdlib"] == []
        new["source"]["stdlib"] = []
    assert new == old
    assert [f.parent.name for f in p.rule_files] == ["rust", f"{langs[0]}-rust"]
    fix = p.prompt("fix")
    assert fix.index("### target") < fix.index("### bridge")


def test_pair_shortcut_and_unknown_names():
    from conftest import ROOT

    from tak.profiles import pairs
    profiles_at(ROOT / "profiles")
    assert pairs.parse_pair("c-rust") == ("c", "rust")
    p = pairs.load_profile("cobol", "rust")         # no profile: its name only, no hints; never a stop
    assert p.pending and p.source.lang == "cobol" and p.source.exts == [] and not p.notes
    assert not (p.bridge_dir / "RULES.md").exists() and p.rule_notes == [p.target_dir / "RULEBOOK.md"]
    p = pairs.load_profile("cobol", "rust", endings={"cobol": [".cbl"]})   # the endings the analysis gives it
    assert p.source.exts == [".cbl"]
    p = pairs.load_profile("c", "zz")               # a target with no profile: its name only
    assert p.target.lang == "zz" and p.target.exts == [] and not p.rule_notes
    with pytest.raises(TakError):
        pairs.parse_pair("crust")


def test_guard(tmp_path, monkeypatch):
    import subprocess
    import sys

    from conftest import ROOT
    reg = tmp_path / "reg.json"
    ws = tmp_path / "out"
    (ws / ".tak").mkdir(parents=True)
    (ws / ".tak" / "state.json").write_text(json.dumps({"phase": "testfix", "source_lang": "c", "target_lang": "rust"}))
    reg.write_text(json.dumps({str(ws): str(tmp_path / "src")}))

    def call(payload):
        r = subprocess.run([sys.executable, str(ROOT / "hooks" / "guard.py")], input=json.dumps(payload),
                           capture_output=True, text=True,
                           env={"TAK_REGISTRY": str(reg), "CLAUDE_PLUGIN_ROOT": str(ROOT), "PATH": "/usr/bin:/bin"}, check=False)
        return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout.strip() else "allow"
    edit = lambda p: {"tool_name": "Edit", "tool_input": {"file_path": str(p)}, "cwd": str(tmp_path)}
    assert call(edit(tmp_path / "src" / "a.c")) == "deny"
    assert call(edit(ws / ".tak" / "receipts" / "implement" / "X.json")) == "deny"
    assert call(edit(ws / ".tak" / "plan" / "X.md")) == "allow"
    assert call(edit(ws / "target" / "calc" / "tests" / "t.rs")) == "allow"     # the fix loop's agent owns the tests
    assert call(edit(ws / ".tak" / "difftest" / "corpus" / "a.json")) == "deny"   # an answer: from the old code only
    assert call(edit(ws / "target" / "calc" / "src" / "lib.rs")) == "allow"
    assert call(edit(tmp_path / "elsewhere.txt")) == "allow"
    bash = lambda c, cwd=ws / "target": {"tool_name": "Bash", "tool_input": {"command": c}, "cwd": str(cwd)}
    # no git command is judged by its words: the target repo's history is read-only while agents work
    # (tak/core/git.py lock, tests/core/test_git_lock.py), and a repo of an agent's own is not the hook's to know
    demo = ws / ".scratch" / "k" / "demo"
    for c in ("git reset --hard", "git status && git diff", "git -C . commit -m x",
              f"cd {demo} && git init && git commit -m x"):
        assert call(bash(c)) == "allow"
    # what an agent hands in with `tak say` is words, not a command: its file is tak's, and the text of its
    # here-document is not read as a read of the secrets (the rest of the line still is)
    assert call(edit(ws / ".tak" / "said" / "implement" / "X.json")) == "deny"
    said = ("tak say implement X --ws " + str(ws) + " <<'EOF'\n{\"summary\": \"I ran git log, then had to commit to a "
            "plan; the case needs a key of .tak/secrets.env\"}\nEOF")
    assert call(bash(said)) == "allow"
    assert call(bash(said + "\ncat .tak/secrets.env")) == "deny"
    assert call(bash(said.replace("tak say", "cat"))) == "deny"
    # Bash writes into the source are not guessed from the text (the file system lock stops them: srclock)
    assert call(bash(f"cat {tmp_path / 'src'}/x", cwd=tmp_path)) == "allow"
    assert call(bash(f"tak init {tmp_path / 'src'} --pair c-rust --out {ws} 2>&1 | tail -5", cwd=tmp_path)) == "allow"
    # the workspace next to the source often starts with the source's name (`src` -> `src-rust`)
    sib = tmp_path / "src-rust"
    (sib / ".tak").mkdir(parents=True)
    (sib / ".tak" / "state.json").write_text(json.dumps({"phase": "analyze", "source_lang": "c", "target_lang": "rust"}))
    reg.write_text(json.dumps({str(sib): str(tmp_path / "src")}))
    assert call(bash(f"tak dispatch list --ws {sib} > {sib}/.tak/tmp.json", cwd=tmp_path)) == "allow"
    assert call(edit(tmp_path / "src" / "a.c")) == "deny"


def _guard_module():
    import importlib.util

    from conftest import ROOT
    spec = importlib.util.spec_from_file_location("tak_guard", ROOT / "hooks" / "guard.py")
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    return g


def test_guard_protects_a_source_only_while_its_run_holds_it(tmp_path, monkeypatch):
    """Ignore deleted or completed workspaces when protecting source repositories."""
    g = _guard_module()
    src = tmp_path / "src"
    reg = tmp_path / "reg.json"
    monkeypatch.setattr(g, "REGISTRY", reg)

    def ws(name, phase, lock=None):
        w = tmp_path / name
        (w / ".tak").mkdir(parents=True)
        (w / ".tak" / "state.json").write_text(json.dumps({"phase": phase}))
        if lock is not None:
            (w / ".tak" / "source_lock.json").write_text(json.dumps({"locked": lock}) if lock != "bad" else "{")
        return str(w)

    def denied(*wss):
        reg.write_text(json.dumps({w: str(src) for w in wss}))
        try:
            g.check_path(src / "a.c", g.load_registry())
        except SystemExit:
            return True
        return False
    assert not denied(str(tmp_path / "gone"))                 # the workspace was deleted: its entry is skipped
    assert g.load_registry() == {}
    assert denied(ws("locked", "testfix", True))
    assert not denied(ws("unlocked", "testfix", False))      # `tak source unlock`, or the run is done
    assert denied(ws("old", "testfix"))                       # no lock file: locked until the run is done
    assert not denied(ws("old_done", "done"))
    assert denied(ws("broken", "testfix", "bad"))
    assert denied(str(tmp_path / "unlocked"), str(tmp_path / "locked"))   # two runs on one source, one holds it
    reg.write_text("[1]")
    assert g.load_registry() == {}


def test_register_prunes_gone_workspaces_and_tests_use_their_own_registry(tmp_path):
    import tak.run.registry as mreg
    assert Path.home() / ".tak" not in mreg.REGISTRY.parents       # tests/conftest.py _own_registry
    mreg.REGISTRY.write_text(json.dumps({str(tmp_path / "gone"): "/x", str(tmp_path / "alive"): "/y"}))
    (tmp_path / "alive" / ".tak").mkdir(parents=True)
    (tmp_path / "alive" / ".tak" / "state.json").write_text("{}")

    from types import SimpleNamespace
    mreg.register(SimpleNamespace(root=tmp_path / "new", state={"source": "/z"}))
    assert json.loads(mreg.REGISTRY.read_text()) == {str(tmp_path / "alive"): "/y", str(tmp_path / "new"): "/z"}


def _live(root: Path) -> Path:
    """A folder the registry keeps: one with a .tak/state.json."""
    (root / ".tak").mkdir(parents=True)
    (root / ".tak" / "state.json").write_text("{}")
    return root


def test_register_waits_for_a_register_that_has_read_the_list(tmp_path, monkeypatch):
    """A has read the list and not yet written it when B registers: B waits for A, then reads A's name. Without the
    lock, B writes first and A's write (of the list it read before B) drops B's name."""
    import threading
    from types import SimpleNamespace

    import tak.run.registry as mreg
    a_read, b_done = threading.Event(), threading.Event()
    real = mreg.read_json

    def slow(path, *args, **kw):
        out = real(path, *args, **kw)
        if threading.current_thread().name == "A" and path == mreg.REGISTRY:
            a_read.set()
            b_done.wait(0.5)               # a B that does not wait for A ends now, and A writes the old list
        return out
    monkeypatch.setattr(mreg, "read_json", slow)
    a, b = _live(tmp_path / "a"), _live(tmp_path / "b")
    ta = threading.Thread(target=mreg.register, args=(SimpleNamespace(root=a, state={"source": "/a"}),), name="A")
    ta.start()
    assert a_read.wait(5)

    def reg_b():
        mreg.register(SimpleNamespace(root=b, state={"source": "/b"}))
        b_done.set()
    tb = threading.Thread(target=reg_b, name="B")
    tb.start()
    ta.join(5)
    tb.join(5)
    assert json.loads(mreg.REGISTRY.read_text()) == {str(a): "/a", str(b): "/b"}


def test_register_from_many_processes_at_once_keeps_every_name(tmp_path):
    import subprocess
    import sys
    import time

    from conftest import ROOT

    import tak.run.registry as mreg
    procs, names, at = [], [], time.time() + 3
    code = ("import sys, time; from pathlib import Path; from types import SimpleNamespace as S\n"
            "import tak.run.registry as m\n"
            "time.sleep(max(0, float(sys.argv[1]) - time.time()))\n"
            "for r in sys.argv[2:]:\n"
            "    m.register(S(root=Path(r), state={'source': r + '-src'}))\n")
    env = {**os.environ, "TAK_REGISTRY": str(mreg.REGISTRY), "PYTHONPATH": str(ROOT)}
    for p in range(8):
        roots = [str(_live(tmp_path / f"p{p}w{i}")) for i in range(5)]
        names += roots
        procs.append(subprocess.Popen([sys.executable, "-c", code, str(at), *roots], env=env, cwd=tmp_path))
    assert all(p.wait(60) == 0 for p in procs)
    assert json.loads(mreg.REGISTRY.read_text()) == {r: r + "-src" for r in names}


def test_a_run_missing_from_the_registry_is_written_again_with_a_warning(tmp_path, monkeypatch):
    import tak.run.registry as mreg
    import tak.run.ws as mws
    run = tmp_path / "run"
    (run / ".tak").mkdir(parents=True)
    (run / ".tak" / "state.json").write_text(json.dumps({"source": "/z", "phase": "implement"}))
    ws = mws.Workspace(run)
    mreg.REGISTRY.write_text(json.dumps({}))

    def lost():
        return [x for x in map(json.loads, (run / ".tak" / "warnings.jsonl").read_text().splitlines())
                if x.get("kind") == "guard.registry_lost"]
    assert mreg.ensure_registered(ws) is True
    assert json.loads(mreg.REGISTRY.read_text()) == {str(run): "/z"}
    assert len(lost()) == 1 and lost()[0]["phase"] == "implement"
    assert mreg.ensure_registered(ws) is False                     # in the list: nothing written, no second line
    assert len(lost()) == 1
    mreg.REGISTRY.write_text("[1]")                                  # not a list of runs: written again
    assert mreg.ensure_registered(ws) is True
    assert json.loads(mreg.REGISTRY.read_text()) == {str(run): "/z"}
    (tmp_path / "file").write_text("")
    monkeypatch.setattr(mreg, "REGISTRY", tmp_path / "file" / "registry.json")   # cannot be written: no error
    assert mreg.ensure_registered(ws) is False


def test_guard_keeps_a_migration_inside_its_workspace(tmp_path):
    """A migration session (cwd in a workspace, or a headless driver run) never patches the kit, a venv or a
    tool; other sessions (e.g. one working on the kit) are not affected."""
    import subprocess
    import sys

    from conftest import ROOT
    reg = tmp_path / "reg.json"
    ws = tmp_path / "out"
    (ws / ".tak").mkdir(parents=True)
    (ws / ".tak" / "state.json").write_text(json.dumps({"phase": "docs", "source_lang": "c", "target_lang": "rust"}))
    reg.write_text(json.dumps({str(ws): str(tmp_path / "src")}))
    tool = "/opt/venv/lib/python3.12/site-packages/codewiki/cli/utils/repo_validator.py"

    def call(path, cwd, driver=""):
        # TMPDIR: the session's temp folder, named here so the test holds wherever pytest keeps its own (--basetemp
        # on a disk: /tmp is a tmpfs on some machines, and a full suite's files fill its inodes)
        env = {"TAK_REGISTRY": str(reg), "CLAUDE_PLUGIN_ROOT": str(ROOT), "PATH": "/usr/bin:/bin", "HOME": str(tmp_path),
               "TMPDIR": str(tmp_path / "scratch")}
        payload = {"tool_name": "Edit", "tool_input": {"file_path": str(path)}, "cwd": str(cwd)}
        r = subprocess.run([sys.executable, str(ROOT / "hooks" / "guard.py")], input=json.dumps(payload),
                           capture_output=True, text=True, env={**env, **({"TAK_DRIVER_RUN": driver} if driver else {})}, check=False)
        return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout.strip() else "allow"
    assert call(tool, ws) == "deny"                                    # interactive driver in its workspace
    assert call(tool, "/opt", driver="run1") == "deny"                 # headless driver run
    assert call(ROOT / "tak" / "docs.py", ws) == "deny"                # the kit itself
    assert call(ws / ".tak" / "plan" / "X.md", ws) == "allow"
    assert call(ws / "target" / "src" / "lib.rs", "/opt", driver="run1") == "allow"
    assert call(tmp_path / "scratch" / "probe.py", ws) == "allow"      # temp dirs
    assert call(tmp_path / ".claude" / "memory" / "m.md", ws) == "allow"
    assert call(tool, "/opt") == "allow"                               # not a migration session


def test_docs_go_on_without_codewiki_when_it_cannot_read_the_language(ws, monkeypatch):
    """A CodeWiki that reads none of the source's files is no stop: the run goes on with no
    docs, the module tree is the repo alone, and the warnings book says why."""
    from tak.driver import docs
    from tak.phases.machine import next_action
    from tak.run import trust
    ws.state["phase"] = "docs"
    ws.save()
    shutil.rmtree(ws.source_docs)
    monkeypatch.setattr(docs, "codewiki_bin", lambda w: "/x/codewiki")
    monkeypatch.setattr(docs, "codewiki_exts", lambda b: {".c", ".h"})
    ws._state = None
    assert next_action(ws)["action"] == "job"
    monkeypatch.setattr(docs, "codewiki_exts", lambda b: None)      # cannot tell: the docs job runs
    ws._state = None
    assert next_action(ws)["action"] == "job"
    monkeypatch.setattr(docs, "codewiki_exts", lambda b: {".py", ".rs"})
    ws._state = None
    from tak.phases.analyze.step_analyze import _docs
    assert _docs(ws) is None
    assert docs.finished(ws.source_docs) and (ws.source_docs / "module_tree.json").read_text().strip() == "{}"
    assert any(x["unit"] == "codewiki" and "reads none of" in x["errors"][0] for x in trust.lines(ws))


def test_owned_directory_is_not_read_as_a_file(ws):
    from tak.phases.build.verify import file_problems
    d = ws.target / "tests" / "fuzz" / "corpus"
    d.mkdir(parents=True)
    assert file_problems(ws, ["tests/fuzz/corpus"], allow_stubs=False) == ["[files] empty directory tests/fuzz/corpus"]
    (d / "seed1").write_text("{}")
    assert file_problems(ws, ["tests/fuzz/corpus"], allow_stubs=False) == []


def test_cut_short_codewiki_run_is_not_finished(tmp_path):
    from tak.driver.docs import finished
    (tmp_path / "module_tree.json").write_text("{}")            # written early by CodeWiki
    assert not finished(tmp_path)
    (tmp_path / "overview.md").write_text("# overview\n")       # written last
    assert finished(tmp_path)


def test_read_json_of_a_file_that_is_not_there(tmp_path):
    """With no `default` it is an error. A `default` that is given is what the file reads as, and `None` is one: a
    check reads its agent's answer with `default=None`, then says what the file must hold. Before, `None` meant "no
    default", so such a check stopped on "missing file" and never got to say it."""
    p = tmp_path / "answer.json"
    with pytest.raises(TakError, match="missing file"):
        read_json(p)
    assert read_json(p, default=None) is None
    assert read_json(p, default={}) == {} and read_json(p, default=[]) == []
    p.write_text('{"a": 1}')
    assert read_json(p) == read_json(p, default=None) == read_json(p, default={}) == {"a": 1}


def test_write_json_from_many_writers_at_once(tmp_path):
    import subprocess
    import sys

    from conftest import ROOT
    p = tmp_path / "hints.json"
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; from tak.core.util import write_json\n"
            "for j in range(300): write_json(Path(sys.argv[2]), {sys.argv[3]: 'x' * (j * 37 % 3000)})")
    ps = [subprocess.Popen([sys.executable, "-c", code, str(ROOT), str(p), f"k{i}"]) for i in range(8)]
    assert all(x.wait() == 0 for x in ps)
    assert len(read_json(p)) == 1                       # always one whole object, never mixed bytes
    assert not list(tmp_path.glob("*.tmp"))


def test_register_stores_paths_relative_to_target(ws):
    import pytest
    from helpers.testmaps import submit_map

    from tak.core.util import TakError, write_json
    from tak.testing.translated import testunits
    write_json(testunits.tests_dir(ws) / "inventory.json",
               {"at": "", "total_files": 1, "units": [{"id": "t.x", "source_files": ["tests/test_eval.c"]}]})
    (ws.target / "tests").mkdir(parents=True)
    (ws.target / "tests" / "t.rs").write_text("#[test]\nfn a() {}\n")
    rec = testunits.register(ws, "t.x", [str(ws.target / "tests" / "t.rs"), "target/tests/t.rs", "tests/t.rs"])
    assert rec["files"] == ["tests/t.rs"]
    with pytest.raises(TakError):
        testunits.register(ws, "t.x", ["tests/nope.rs"])
    # an old record written before paths were checked still verifies
    write_json(testunits.tests_dir(ws) / "registered" / "t.x.json",
               {"unit": "t.x", "files": [str(ws.target / "tests" / "t.rs"), "target/tests/t.rs", "tests/t.rs"]})
    submit_map(ws, "t.x", {"test_precedence": ["a"]})
    r = testunits.verify_translation(ws, "t.x")
    assert r["ok"] and r["cases"] == 1


def test_an_unknown_test_unit_is_refused_without_a_receipt(ws, capsys):
    from tak.cli import main
    from tak.core.util import write_json
    from tak.testing.translated import testunits
    write_json(testunits.tests_dir(ws) / "inventory.json",
               {"at": "", "total_files": 1, "units": [{"id": "t.Semver.Test_Parsing.cs", "source_files": [],
                                                       "package": "semver"}]})       # a probe unit: no map
    (ws.target / "tests").mkdir(parents=True)
    (ws.target / "tests" / "t.rs").write_text("#[test]\nfn a() {}\n")
    typo = "t.Semver.Parsing.cs"                         # the C# run: `Test_` left out
    capsys.readouterr()
    assert main(["verify", "tests", typo, "--ws", str(ws.root)]) == 2
    assert "did you mean t.Semver.Test_Parsing.cs" in capsys.readouterr().out
    assert main(["tests", "register", typo, "tests/t.rs", "--ws", str(ws.root)]) == 2
    assert ws.receipt("tests", typo) is None
    assert not (testunits.tests_dir(ws) / "registered" / f"{typo}.json").exists()
    assert main(["tests", "register", "t.Semver.Test_Parsing.cs", "tests/t.rs", "--ws", str(ws.root)]) == 0
    assert main(["verify", "tests", "t.Semver.Test_Parsing.cs", "--ws", str(ws.root)]) == 0
    assert ws.is_done("tests", "t.Semver.Test_Parsing.cs")


def test_broken_hints_file_is_set_aside(ws, monkeypatch):
    from tak.units.route import Router
    monkeypatch.setattr("tak.units.route.build_units", lambda ws, tree: [])
    (ws.tak / "routing_hints.json").write_text('{"a": "X"}\n}\n"b": "Y"\n')
    r = Router(ws, None)
    assert r.hints == {} and (ws.tak / "routing_hints.json.bad").exists()
    r.add_hint("k", "U")
    assert r.hints == {"k": "U"}


def test_strip_comments_knows_strings():
    """Stub and forbidden checks skip comments and string text, not code after a `//` inside a string."""
    from helpers.core import lex

    from tak.core.lexical import strip
    assert strip('let u = "http://x"; todo!()', lex("c")) == 'let u = ""; todo!()'
    assert strip('let a = "/* no */"; unsafe {}', lex("c")) == 'let a = ""; unsafe {}'
    from conftest import ROOT

    from tak.profiles.folder import read_toml
    from tak.profiles.pairs import target_of
    rf = ROOT / "profiles/targets/rust/target.toml"          # the kit's own, not the fake one of the tests
    rust = target_of(read_toml(rf), rf)
    assert strip("a /* x /* y */ z */ b // c", rust) == "a  b "                # Rust block comments nest
    assert strip("a /* x /* y */ z */ b // c", lex("c")) == "a  z */ b "            # C's end at the first */
    assert strip("a /* x */ b // c", "none") == "a /* x */ b // c"             # no table: nothing read
    assert strip("let c = '/'; fn f<'a>(x: &'a str) {} // c", rust) == "let c = ''; fn f<'a>(x: &'a str) {} "
    assert strip('let r = r#"// "q" "#; todo!(', rust) == 'let r = r#""#; todo!('
    assert strip('let r = r##"a "# b"##; todo!(', rust) == 'let r = r##""##; todo!('    # any number of #
    assert strip('let r = r"C:\\"; unsafe', rust) == 'let r = r""; unsafe'    # no escapes in a raw string
    assert strip('panic!("unsafe input")', lex("c")) == 'panic!("")'                # a word in a message is not code
    assert strip('x = "a\nb"; /* 1\n2 */ y', lex("c")).count("\n") == 2            # line breaks are kept
    assert strip("a = 'x # y'  # c\nb = '''t\n#x''' // d", lex("python")) == "a = ''  \nb = '''\n''' // d"


def test_briefs_list_every_rule_file_and_layer(ws, tmp_path):
    """The kit's rule files and each phase's prompts are hints (tak/run/hints.py): in the Hints section at the brief's
    end, not in its body; the run's spec (the user's words) stays in the body."""
    from tak.cli import main
    from tak.phases.common import briefing
    from tak.run import hints
    hints.start(ws, "plan", "x")
    common = briefing._common(ws, rules=True)
    briefing._pair_prompt(ws, "plan")
    h = hints.brief_section(ws, "plan", "x")
    assert "RULEBOOK.md" not in common and "binding" not in common
    assert "targets/rust/RULEBOOK.md" in h and "bridges/fake-rust/RULES.md" in h and "`rules.files`" in h
    assert h.index("fake target rule") < h.index("fake bridge rule") and "`prompt.plan`" in h
    spec = tmp_path / "spec.md"
    spec.write_text("# the API to export\n")
    assert main(["init", ws.state["source"], "--pair", "fake-rust", "--out", str(ws.root), "--spec", str(spec)]) == 0
    assert ws.spec_path.read_text() == "# the API to export\n"
    assert str(ws.spec_path) in briefing._common(ws)


def test_doctor_checks_the_spec_file(tmp_path, capsys):
    from tak.cli import main
    spec = tmp_path / "spec.md"
    spec.write_text("# spec\n")
    for path, ok in ((spec, True), (tmp_path / "missing.md", False)):
        main(["doctor", "--pair", "fake-rust", "--spec", str(path), "--ws", str(tmp_path)])
        assert json.loads(capsys.readouterr().out)["checks"][f"spec file {path}"] is ok


def test_doctor_stops_only_on_what_a_run_cannot_go_without(tmp_path, capsys, monkeypatch):
    """Treat missing optional line-count and documentation tools as advice rather than startup blockers."""
    import shutil as sh

    from tak.cli import main
    monkeypatch.setenv("HOME", str(tmp_path))                        # no ~/.codewiki/config.json
    real = sh.which
    monkeypatch.setattr(sh, "which", lambda n, *a, **k: None if n in ("tokei", "claude") else real(n, *a, **k))
    rc = main(["doctor", "--pair", "fake-rust", "--ws", str(tmp_path)])
    out = json.loads(capsys.readouterr().out)
    tools = {k: v for k, v in out["warnings"].items() if not k.startswith("tree-sitter")}
    assert set(tools.values()) == {False} and len(tools) == 4
    # the agent program of the run's card is one of them: a session of the Workflow route needs none on PATH
    assert out["warnings"]["harness 'claude-code': program 'claude'"] is False
    assert out["harness"] == {"name": "claude-code", "card": out["harness"]["card"], "program": "claude",
                              "route": "workflow", "found": False, "version": None, "logged_in": None,
                              "tested": "2.1.329",
                              "session": "cd {dir} && claude, then /translate-anything:translate {args}"}
    assert any(k.startswith("tree-sitter") for k in out["warnings"])     # optional too: a warning, never a stop
    assert not any("tokei" in k or "codewiki" in k or "claude" in k for k in out["checks"])
    assert out["ok"] == (all(out["checks"].values()) and all(out["tools"].values())) and (rc == 0) == out["ok"]
    assert any("tokei" in h for h in out["hints"])


def test_doctor_names_the_agent_program_of_the_runs_card_and_its_version(tmp_path, capsys, monkeypatch):
    """The first line the program prints for the card's `version` arguments, as it is: each program says it its own
    way. The card is the run's (config `harness`), here a folder of one's own. A card other than claude-code's takes
    the process route (tak starts every agent with the program): the program on PATH is a check, not a warning."""
    from tak.cli import main
    prog = tmp_path / "some-agent"
    prog.write_text("#!/bin/sh\necho '9.8.7 (Some Agent)'\n")
    prog.chmod(0o755)
    mine = tmp_path / "mine"
    mine.mkdir()
    (mine / "harness.toml").write_text(f'[harness]\nprogram = {json.dumps(str(prog))}\nversion = ["--version"]\n'
                                       'args = ["{prompt}"]\n')
    src = tmp_path / "src"
    shutil.copytree(FIX / "tiny-c", src)
    monkeypatch.chdir(tmp_path)
    assert main(["init", str(src), "--pair", "fake-rust", "--out", str(tmp_path / "out"), "--set", "harness=./mine"]) == 0
    capsys.readouterr()
    main(["doctor", "--ws", str(tmp_path / "out")])
    out = json.loads(capsys.readouterr().out)
    assert out["harness"] == {"name": "mine", "card": str(mine / "harness.toml"), "program": str(prog),
                              "route": "process", "found": True, "version": "9.8.7 (Some Agent)", "logged_in": None,
                              "tested": None, "session": None}
    assert not any("logged in" in k or "tried with" in k or "answers" in k for k in out["warnings"])
    assert out["checks"][f"harness 'mine': program '{prog}'"] is True
    prog.unlink()
    assert main(["doctor", "--ws", str(tmp_path / "out")]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["checks"][f"harness 'mine': program '{prog}'"] is False and not out["ok"]


def test_doctor_warns_when_the_program_is_not_logged_in_or_older_than_its_card_and_asks_only_when_told(
        tmp_path, capsys, monkeypatch):
    """A card's `login` arguments and `tested` version are for doctor alone, and what they find is a warning, never a
    stop: a program that reaches its model by a key may say it is not logged in and run all the same. The short
    question to the model costs money: asked only with --probe."""
    from tak.cli import main
    prog = tmp_path / "some-agent"
    asked = tmp_path / "asked"
    prog.write_text(f'''#!/bin/sh
case "$1" in
  --version) echo "1.2.0 (Some Agent)" ;;
  status) exit "$LOGIN_RC" ;;
  ask) echo "$2" >> {asked}; exit "$ASK_RC" ;;
esac
''')
    prog.chmod(0o755)
    mine = tmp_path / "mine"
    mine.mkdir()
    (mine / "harness.toml").write_text(f'[harness]\nprogram = {json.dumps(str(prog))}\nversion = ["--version"]\n'
                                       'login = ["status"]\ntested = "1.10.0"\nargs = ["{prompt}"]\n'
                                       'probe = ["ask", ["--model", "{model}"], "{prompt}"]\n')

    def doctor(login_rc, ask_rc=0, *more):
        monkeypatch.setenv("LOGIN_RC", str(login_rc))
        monkeypatch.setenv("ASK_RC", str(ask_rc))
        capsys.readouterr()
        rc = main(["doctor", "--pair", "fake-rust", "--ws", str(tmp_path / "none"), "--set", f"harness={mine}", *more])
        return rc, json.loads(capsys.readouterr().out)
    _, out = doctor(1)
    assert out["harness"]["logged_in"] is False and out["harness"]["tested"] == "1.10.0"
    warned = {k: v for k, v in out["warnings"].items() if k.startswith("harness 'mine'")}
    assert warned == {f"harness 'mine': logged in (`{prog} status`)": False,
                      "harness 'mine': version at least 1.10.0, the one its card was tried with": False}
    assert not any(k.startswith("harness 'mine'") and "program" not in k for k in out["checks"])
    assert not asked.exists() and "answered" not in out["harness"]           # no question without --probe
    _, out = doctor(0, 0, "--probe")
    assert out["harness"]["logged_in"] is True and out["harness"]["answered"] is True
    assert out["warnings"]["harness 'mine': the model answers a short question"] is True
    assert asked.read_text().split("\n")[0] == "Reply with the word ok."
    _, out = doctor(0, 1, "--probe")
    assert out["warnings"]["harness 'mine': the model answers a short question"] is False
    assert any("did not answer a short question" in h for h in out["hints"])


def test_init_refuses_a_card_that_lacks_a_field_and_says_which(tmp_path, capsys):
    """Before anything is written: `tak init --check` (what a launcher runs before it goes to the background) and
    `tak init` both stop, and name every field the card lacks."""
    from tak.cli import main
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "harness.toml").write_text('[harness]\nversion = ["--version"]\n')
    src = tmp_path / "src"
    shutil.copytree(FIX / "tiny-c", src)
    for more in ([], ["--check"]):
        rc = main(["init", str(src), "--pair", "fake-rust", "--out", str(tmp_path / "out"), "--set", f"harness={bad}",
                   *more])
        err = json.loads(capsys.readouterr().out)["error"]
        assert rc == 2 and "`program` is missing" in err and "`args` is missing" in err and str(bad) in err
        assert not (tmp_path / "out").exists()
    assert main(["init", str(src), "--pair", "fake-rust", "--out", str(tmp_path / "out"), "--set", "harness=nobody"]) == 2
    err = json.loads(capsys.readouterr().out)["error"]
    assert "no card `nobody`" in err and "claude-code" in err
    # a card of the kit by its name; the run keeps it, and a run that names none has the kit's default
    assert main(["init", str(src), "--pair", "fake-rust", "--out", str(tmp_path / "out"), "--set", "harness=fake"]) == 0
    from tak.driver.programs import harness
    from tak.run.ws import Workspace
    assert Workspace(tmp_path / "out").config["harness"] == "fake" and harness.of(Workspace(tmp_path / "out")).name == "fake"


def test_forbidden_patterns_allowed_only_in_the_paths_the_run_names(ws):
    from tak.phases.build.verify import file_problems, with_advice
    from tak.phases.table import brief
    from tak.run.codefiles import scan_markers
    for f in ("src/ffi/api.rs", "src/core.rs"):
        (ws.target / f).parent.mkdir(parents=True, exist_ok=True)
        (ws.target / f).write_text("pub fn f() { unsafe { g() } }\n")
    both = ["src/ffi/api.rs", "src/core.rs"]
    assert file_problems(ws, both, allow_stubs=False) == []          # advice (lint), never an error
    assert len(with_advice(file_problems, ws, both, allow_stubs=False)) == 2
    configure(ws, forbidden_allowed_in=["src/ffi/**"])
    ws._state = None
    assert with_advice(file_problems, ws, both, allow_stubs=False) == ["[forbidden] src/core.rs contains forbidden pattern '\\\\bunsafe\\\\b' (1x)"]
    assert scan_markers(ws, regexes={"u": r"\bunsafe\b"}, allowed_in=design.forbidden_allowed_in(ws)) == {"u": 1}
    assert "allowed only in these target paths" in brief(ws, "plan", "ROOT") and "`src/ffi/**`" in brief(ws, "plan", "ROOT")


def test_init_names_both_languages(tmp_path, capsys):
    """`tak init` never picks a target by itself: with --source-lang and no --target it stops and says so, and
    --pair with --target is refused (the old default `rust` once made a forgotten --target a silent Rust run)."""
    from tak.cli import main
    out = str(tmp_path / "out")
    assert main(["init", str(FIX / "tiny-c"), "--source-lang", "c", "--out", out]) == 2
    assert "which target language? give --target" in capsys.readouterr().out
    assert main(["init", str(FIX / "tiny-c"), "--pair", "c-go", "--target", "rust", "--out", out]) == 2
    assert "not both" in capsys.readouterr().out
    assert not (tmp_path / "out" / ".tak").exists()


def test_init_says_which_submodules_of_the_source_are_not_checked_out(tmp_path, capsys):
    """A git submodule is a dependency checked out in the repo (tak/source/repo.py). One whose folder is empty has
    no file on the disk: the source may not build, and the run cannot read what the code uses of it. `tak init`
    says so and goes on; a repo whose submodules are all there gets no warning."""
    from helpers.submodules import with_submodules

    from tak.cli import main
    src = tmp_path / "src"
    shutil.copytree(FIX / "tiny-c", src)
    with_submodules(src, {}, {"ext/zz": {"zz.h": "int zz(void);\n"}}, gone=["ext/gone"])
    assert main(["init", str(src), "--pair", "fake-rust", "--out", str(tmp_path / "out")]) == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["warnings"]) == 1 and "1 git submodules of the source are not checked out (ext/gone)" in out["warnings"][0]
    assert "git submodule update --init --recursive" in out["warnings"][0]
    shutil.rmtree(src / "ext" / "gone")
    subprocess.run(["git", "-C", str(src), "rm", "-q", "--cached", "ext/gone"], check=True)
    assert main(["init", str(src), "--pair", "fake-rust", "--out", str(tmp_path / "out2")]) == 0
    assert "warnings" not in json.loads(capsys.readouterr().out)


def test_now_is_utc_whatever_the_process_zone(monkeypatch):
    """Use UTC timestamps regardless of the process timezone."""
    import datetime as dt
    import time

    from tak.core.util import epoch, now
    monkeypatch.setenv("TZ", "Asia/Ho_Chi_Minh")
    time.tzset()
    try:
        utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
        assert abs((dt.datetime.fromisoformat(now()) - utc).total_seconds()) < 5
        assert abs(epoch(now()) - time.time()) < 5
        assert epoch("2026-11-13T00:00:00+07:00") == epoch("2026-11-12T17:00:00")
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()
