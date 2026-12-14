"""Materials: README, docs, licence and images carried to the target (simulated agents)."""

import functools

from conftest import analysis
from helpers import flow
from helpers.core import commit_all
from helpers.flow import run_job, units_of

from tak.cli import main
from tak.core.util import read_json, write_json
from tak.phases.finish import matcheck
from tak.phases.table import brief
from tak.source import materials

nxt = functools.partial(flow.nxt, place=False, rows=False)     # `tak next`, the job of either route as it is


def tak(ws, *args):
    return main([*args, "--ws", str(ws.root)])


def put(base, rel, data):
    p = base / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data) if isinstance(data, bytes) else p.write_text(data)


def materials_ws(ws):
    for rel, data in {"README.md": "# tinycalc\n\nBuild with `make`. See [guide](docs/guide.md).\n",
                      "LICENSE": "MIT\n", "docs/guide.md": "Run `./tinycalc 1+2`.\n",
                      "docs/gen/index.html": "<html>made by doxygen</html>\n", "img/logo.png": b"\x89PNG\0\0data",
                      ".DS_Store": b"\0\0junk"}.items():
        put(ws.source, rel, data)
    ws.set_phase("materials")
    return ws


PLAN = [{"path": "README.md", "verdict": "rewrite", "reason": "install steps name make"},
        {"path": "LICENSE", "verdict": "copy", "reason": "no language in it"},
        {"path": "docs/", "verdict": "rewrite", "reason": "user guide"},
        {"path": "docs/gen/", "verdict": "regenerate", "reason": "doxygen output", "made_by": "doxygen",
         "how": "run `cargo doc` in the target"},
        {"path": "img/", "verdict": "copy", "reason": "pictures"},
        {"path": ".DS_Store", "verdict": "drop", "reason": "macOS junk"},
        {"path": "Makefile", "verdict": "drop", "reason": "the target builds with cargo"}]


def code_done(ws):
    """What the end of the fix loop leaves for this step (tak/phases/measure/step_testfix.py _close): the code committed, so a file
    that is there and not in that commit is a stray."""
    from tak.testing.target import tfiles
    tfiles.snapshot(ws, "tak: code done")


def test_a_plan_file_that_is_no_json_fails_the_surveyors_receipt(ws):
    """A real check with a bare read of its agent's answer: `tak verify materials plan` ended in a traceback, with
    no receipt. A list in the file was already told by the check's own sentence, and still is."""
    materials_ws(ws)
    code_done(ws)
    nxt(ws)
    p = ws.tak / "materials" / "plan.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{cut")
    assert tak(ws, "verify", "materials", "plan") == 1
    assert ws.receipt("materials", "plan")["errors"][0].startswith(f"{p} is not JSON: ")
    p.unlink()
    p.mkdir()
    assert tak(ws, "verify", "materials", "plan") == 1
    assert ws.receipt("materials", "plan")["errors"][0].startswith(f"{p} is not JSON: ")
    p.rmdir()
    p.write_text("[1]")
    assert tak(ws, "verify", "materials", "plan") == 1
    assert ws.receipt("materials", "plan")["errors"] == [f'[materials.plan_shape] {p} must hold {{"entries": [...]}}']


def test_materials_flow(ws):
    materials_ws(ws)
    code_done(ws)
    a = nxt(ws)
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [("plan", "materials-surveyor")]
    inv = [f["path"] for f in read_json(ws.tak / "materials" / "inventory.json")["files"]]
    assert "README.md" in inv and "img/logo.png" in inv and "Makefile" in inv
    assert not any(f.endswith((".c", ".h")) for f in inv)          # code and tests are not materials
    assert "inventory.json" in brief(ws, "materials", "plan")

    # a file with no entry, and a copy onto a file the code owns
    write_json(ws.tak / "owners" / "u.json", {"unit": "CLI", "files": ["LICENSE"]})
    write_json(ws.tak / "materials" / "plan.json", {"entries": PLAN[:-1]})
    assert tak(ws, "verify", "materials", "plan") == 1
    errs = ws.receipt("materials", "plan")["errors"]
    assert any("no entry" in e and "Makefile" in e for e in errs)
    write_json(ws.tak / "materials" / "plan.json", {"entries": PLAN})
    assert tak(ws, "verify", "materials", "plan") == 1
    assert any("belongs to code unit CLI" in e for e in ws.receipt("materials", "plan")["errors"])
    (ws.tak / "owners" / "u.json").unlink()
    assert tak(ws, "verify", "materials", "plan") == 0

    from tak.run import trust
    a = nxt(ws)
    assert [x["unit"] for x in trust.lines(ws) if x["action"] == "draft"] == ["plan:groups"]   # no groups: the draft
    assert (ws.target / "LICENSE").read_text() == "MIT\n" and (ws.target / "img/logo.png").exists()
    assert not (ws.target / ".DS_Store").exists() and not (ws.target / "docs/gen/index.html").exists()
    assert sorted(u["id"] for u in units_of(a)) == ["rw.docs", "rw.readme"]
    assert {u["agent"] for u in units_of(a)} == {"materials-writer"}
    b = brief(ws, "materials", "rw.readme")
    assert "rust version" in b
    # programs are tried in the unit's own folder, never in /tmp
    from tak.run import scratch
    assert f'mktemp -d -p {scratch.folder(ws, "materials", "rw.readme")})' in b and '$(mktemp -d)' not in b

    put(ws.target, "README.md", "# tinycalc\n\nSee [guide](docs/guide.md) and [api](docs/gen/index.html), [x](no.md).\n")
    put(ws.target, "docs/guide.md", "Run `tinycalc 1+2`.\n")
    assert tak(ws, "verify", "materials", "rw.readme") == 0        # a broken link is advice
    lint = [x["text"] for x in ws.receipt("materials", "rw.readme")["lint"]]
    assert any("[materials.links]" in x and "no.md" in x for x in lint)
    assert not any("docs/gen" in x for x in lint)                  # made later by the user: allowed
    put(ws.target, "README.md", "# tinycalc\n\nThe Rust version of tinycalc. [guide](docs/guide.md), "
                                "[api](docs/gen/index.html), `[example](x.md)`\n\n```\n[not a link](nowhere.md)\n```\n")
    put(ws.target, "docs/gen/overview.md", "made by a command an agent ran in the target\n")
    assert tak(ws, "verify", "materials", "rw.readme") == 1
    assert any("docs/gen/overview.md" in e for e in ws.receipt("materials", "rw.readme")["errors"])
    (ws.target / "docs/gen/overview.md").unlink()
    assert tak(ws, "verify", "materials", "rw.readme") == 0
    assert ws.receipt("materials", "rw.readme")["links_to_regenerate"]

    a = nxt(ws)          # rw.docs returned without verifying: settled inline, then the reviews go out
    assert sorted(u["id"] for u in units_of(a)) == ["rv.docs", "rv.readme"]
    assert {u["agent"] for u in units_of(a)} == {"materials-reviewer"}
    rp = ws.tak / "materials" / "review"
    write_json(rp / "rv.readme.json", {"files": {"README.md": {"ok": True, "problems": []}}})
    write_json(rp / "rv.docs.json", {"files": {"docs/guide.md": {"ok": False, "problems": []}}})
    assert tak(ws, "verify", "materials", "rv.docs") == 1
    write_json(rp / "rv.docs.json", {"files": {"docs/guide.md": {"ok": False, "problems": ["no install step"]}}})
    assert tak(ws, "verify", "materials", "rv.docs") == 0

    a = nxt(ws)
    assert [u["id"] for u in units_of(a)] == ["fx.docs"]
    assert "no install step" in brief(ws, "materials", "fx.docs")
    put(ws.target, "docs/guide.md", "Install: `cargo install tinycalc`. Run `tinycalc 1+2`.\n")
    a = nxt(ws)
    assert [u["id"] for u in units_of(a)] == ["rv2.docs"]
    write_json(rp / "rv2.docs.json", {"files": {"docs/guide.md": {"ok": True, "problems": []}}})
    a = nxt(ws)
    assert ws.state["phase"] == "report" and "report" in a["cmd"]
    assert tak(ws, "report") == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "## Materials" in rep and "### For you to do" in rep and "run `cargo doc` in the target" in rep
    assert "| `.DS_Store` | drop |" in rep and "Problems the review found" not in rep
    assert "Links to files you make later" in rep


def test_a_plan_that_is_not_there_fails_the_check_with_the_shape_of_the_file(ws):
    """The surveyor ended without writing its plan: its check is a failed receipt that says what the file must hold
    (tak sends the work back with that sentence). Before, reading the file raised "missing file": `tak verify`
    stopped with exit 2 and wrote no receipt."""
    materials_ws(ws)
    code_done(ws)
    assert [u["id"] for u in units_of(nxt(ws))] == ["plan"]
    assert tak(ws, "verify", "materials", "plan") == 1
    rc = ws.receipt("materials", "plan")
    assert rc["ok"] is False and len(rc["errors"]) == 1
    assert 'plan.json must hold {"entries": [...]}' in rc["errors"][0] and "missing file" not in rc["errors"][0]


def test_tak_next_goes_on_when_the_surveyor_returned_with_no_plan_and_no_verify(ws):
    """The agent returned with no file and ran no `tak verify`: `tak next` runs the check for it. That check fails
    the unit, so it is sent again, and after its last try the run goes on without the materials, with a warning that
    holds the shape of the file. Before, the "missing file" error came out of `tak next` itself, and out of every
    `tak next` after it: the run stood still."""
    from tak.run import trust
    materials_ws(ws)
    code_done(ws)
    assert [u["id"] for u in units_of(nxt(ws))] == ["plan"]
    assert [u["id"] for u in units_of(nxt(ws))] == ["plan"]        # failed by the check, a try left: sent again
    assert ws.attempts("materials", "plan") == 1
    nxt(ws)                                                        # the last try (max_attempts=2) ends the same way
    (line,) = [x for x in trust.lines(ws) if x.get("kind") == "materials.plan_dropped"]
    assert any('plan.json must hold {"entries": [...]}' in e for e in line["errors"])
    assert ws.state["phase"] != "materials"


def test_a_review_that_is_not_there_fails_the_check_with_the_shape_of_the_file(ws):
    materials_ws(ws)
    code_done(ws)
    nxt(ws)
    write_json(ws.tak / "materials" / "plan.json", {"entries": PLAN})
    assert tak(ws, "verify", "materials", "plan") == 0
    assert tak(ws, "verify", "materials", "rv.readme") == 1
    (err,) = ws.receipt("materials", "rv.readme")["errors"]
    assert 'rv.readme.json must hold {"files": {"<target>": {...}}}' in err


def test_the_surveyor_splits_the_rewrite_files_into_groups(ws):
    """Use surveyor-defined material groups, regenerate them when the plan changes, and treat size limits as advice."""
    materials_ws(ws)
    code_done(ws)
    nxt(ws)
    plan = {"entries": PLAN}
    groups = [{"id": "all_docs", "files": ["README.md", "docs/"]}]
    for gs, want in (([{"id": "a.b", "files": ["README.md", "docs/"]}], "letters, digits"),
                     ([{"id": "x", "files": ["README.md"]}], "1 rewrite files are in no group"),
                     ([{"id": "x", "files": ["README.md", "docs/"]}, {"id": "y", "files": ["docs/guide.md"]}],
                      "in more than one group"),
                     ([{"id": "x", "files": ["README.md", "docs/", "img/"]}], "img/ names no `rewrite` file")):
        write_json(ws.tak / "materials" / "plan.json", {**plan, "groups": gs})
        assert tak(ws, "verify", "materials", "plan") == 1
        errs = ws.receipt("materials", "plan")["errors"]
        assert any(e.startswith("[materials.groups_shape]") and want in e for e in errs), (gs, errs)
    write_json(ws.tak / "materials" / "plan.json", {**plan, "groups": groups})
    assert tak(ws, "verify", "materials", "plan") == 0
    assert matcheck.groups(ws) == {"all_docs": [["README.md", "README.md"], ["docs/guide.md", "docs/guide.md"]]}
    assert [u["id"] for u in units_of(nxt(ws))] == ["rw.all_docs"]
    st = ws.state
    st["config"].setdefault("materials", {})["group_chars"] = 10
    ws.save()
    assert tak(ws, "verify", "materials", "plan") == 0                    # over the budget: the brief's word only
    assert not ws.receipt("materials", "plan").get("lint")
    write_json(ws.tak / "materials" / "plan.json", plan)                  # the plan changed: the groups too
    assert sorted(matcheck.groups(ws)) == ["docs", "readme"]


def test_no_materials_goes_straight_to_report(ws):
    ws.set_phase("materials")
    code_done(ws)
    # the tiny-c fixture has a Makefile only; with no non-code files the step is skipped
    (ws.source / "Makefile").chmod(0o644)
    (ws.source / "Makefile").unlink()
    a = nxt(ws)
    assert ws.state["phase"] == "report" and "report" in a["cmd"]


def test_manifest_unit_checks_the_build(ws):
    materials_ws(ws)
    put(ws.target, "Cargo.toml", "[package]\nname = \"tinycalc\"\n")
    code_done(ws)
    write_json(ws.tak / "materials" / "plan.json", {"entries": [{**e, "verdict": "drop"} for e in PLAN
                                                                if e["verdict"] != "regenerate"]})
    assert tak(ws, "verify", "materials", "plan") == 0
    a = nxt(ws)          # the build as the code step left it is measured first, then the manifest goes out
    assert a["action"] == "job" and "materials baseline" in a["cmd"]
    assert run_job(a) == 0 and matcheck.build_before(ws)["ok"] is True
    a = nxt(ws)
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [("manifest", "materials-writer")]
    assert "Change no dependency" in brief(ws, "materials", "manifest")
    a = nxt(ws)          # returned without verifying: the build check is a job
    assert a["action"] == "job" and "settle materials manifest" in a["cmd"]
    assert run_job(a) == 0
    a = nxt(ws)
    assert ws.state["phase"] == "report"


def _manifest_out(ws, broken_test: bool = False):
    """The materials step up to the unit `manifest` sent (its build measured before), the target's build broken by a
    translated test file when `broken_test`."""
    materials_ws(ws)
    put(ws.target, "Cargo.toml", "[package]\nname = \"tinycalc\"\n")
    if broken_test:
        put(ws.target, "tests/cli_test.rs", "fn t() { COMPILE_ERROR }\n")
    code_done(ws)
    write_json(ws.tak / "materials" / "plan.json", {"entries": [{**e, "verdict": "drop"} for e in PLAN
                                                                if e["verdict"] != "regenerate"]})
    assert tak(ws, "verify", "materials", "plan") == 0
    assert run_job(nxt(ws)) == 0
    assert [u["id"] for u in units_of(nxt(ws))] == ["manifest"]
    put(ws.target, "Cargo.toml", "[package]\nname = \"tinycalc\"\ndescription = \"a calculator\"\n")


def _warned(ws):
    from tak.run import trust
    return [x for x in trust.lines(ws) if x.get("kind") == "materials.build_broken_before"]


def test_manifest_on_a_build_broken_before_it_passes_with_a_warning(ws):
    _manifest_out(ws, broken_test=True)
    assert matcheck.build_before(ws)["files"] == ["tests/cli_test.rs"]
    assert tak(ws, "verify", "materials", "manifest") == 0
    rc = ws.receipt("materials", "manifest")
    assert rc["ok"] and rc["build_broken_before"] == ["tests/cli_test.rs"]
    (w,) = _warned(ws)
    assert "tests/cli_test.rs" in " ".join(w["errors"])
    assert "description" in (ws.target / "Cargo.toml").read_text()       # the agent's change is kept
    a = nxt(ws)
    assert ws.state["phase"] == "report", a


def test_manifest_that_breaks_a_build_that_built_fails(ws):
    _manifest_out(ws)
    assert matcheck.build_before(ws)["ok"] is True
    put(ws.target, "src/lib.rs", "COMPILE_ERROR\n")          # what the manifest change broke
    assert tak(ws, "verify", "materials", "manifest") == 1
    (e,) = ws.receipt("materials", "manifest")["errors"]
    assert "failed after the manifest change" in e and "src/lib.rs" in e
    assert not _warned(ws)


def test_manifest_that_does_not_parse_fails_on_a_build_broken_before(ws):
    _manifest_out(ws, broken_test=True)
    put(ws.target, "Cargo.toml", "[package]\nname = MANIFEST_ERROR\n")
    assert tak(ws, "verify", "materials", "manifest") == 1
    assert "failed to parse manifest" in ws.receipt("materials", "manifest")["errors"][0]
    assert not _warned(ws)


def test_manifest_with_no_measure_before_it_keeps_the_old_rule(ws):
    _manifest_out(ws, broken_test=True)
    materials.before_path(ws).unlink()
    assert tak(ws, "verify", "materials", "manifest") == 1
    assert not _warned(ws)


def test_a_measure_of_older_code_is_not_the_build_before(ws):
    _manifest_out(ws, broken_test=True)
    commit_all(ws.target, "tak: code done")              # the fix loop ran again and its code was restored
    assert matcheck.build_before(ws) is None
    assert tak(ws, "verify", "materials", "manifest") == 1


KEPT = [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"}, {"path": "Makefile", "role": "build"},
        {"path": "bench/stats.py", "role": "build"},
        {"path": "bench/statistics.py", "role": "vendored", "reason": "a copy of the | statistics\nmodule"},
        {"path": "lib/zz/", "role": "vendored", "reason": "a copy of zz"},
        {"path": "lib/pk/", "role": "vendored", "reason": "a copy of pk"},
        {"path": "win32/", "role": "unbuilt", "reason": "the Windows port"},
        {"path": "api/", "role": "interface", "reason": "inputs of protoc", "generator": "protoc"},
        {"path": "asm/", "role": "boundary", "reason": "a context switch per CPU"}]


def kept_ws(ws):
    """A source with files of every role that stays as it is, and a target as the code steps leave it: the native
    crates hold the code they build (under native/<group>/c/<source path>), a generator's input is copied."""
    for rel, data in {"bench/stats.py": "import statistics\n", "bench/statistics.py": "def mean(xs): ...\n",
                      "lib/zz/zz.c": "int zz(void) { return 1; }\n", "lib/zz/zz.h": "int zz(void);\n",
                      "lib/zz/LICENSE": "zz licence\n", "lib/zz/empty.txt": "", "lib/pk/pk.c": "int pk;\n",
                      "win32/README.txt": "how to build the DLL\n", "win32/port.c": "int win;\n",
                      "api/ops.proto": "message Op {}\n", "api/cfg.in": "@VERSION@\n",
                      "asm/x86.S": "ret\n", "asm/arm.S": "bx lr\n"}.items():
        put(ws.source, rel, data)
    for rel, data in {"native/lib_zz/c/lib/zz/zz.c": "int zz(void) { return 1; }\n",
                      "native/lib_zz/c/lib/zz/zz.h": "int zz(void);\n", "native/asm/c/asm/x86.S": "ret\n",
                      "api/ops.proto": "message Op {}\n",
                      "other/empty.txt": "",                  # the same bytes, another path: not that file
                      "docs/LICENSE": "zz licence\n",
                      "native/asm/c/asm/arm.S": "changed\n"}.items():   # the same path, other bytes: not that file
        put(ws.target, rel, data)
    analysis(ws, KEPT, libraries=[{"name": "pk", "evidence": "src/eval.c: int eval", "vendored": "lib/pk/"}])
    ws.set_phase("materials")
    code_done(ws)
    return ws


def test_files_the_analysis_left_as_they_are_get_a_verdict_when_no_code_step_carried_them(ws):
    """cmark (C to Rust): the analyst gave `bench/statistics.py` (a copy of Python's module) the role `vendored`, and
    the inventory took only `material` and `build`: the surveyor copied `bench/stats.py`, which imports it, and
    nothing carried the library; the report said "left as is". The same for the docs inside a folder the old build
    does not compile (zlib's win32/), a generator's input no generator of the repo reads (cmark's .pc.in), the
    files of a native group its crate does not copy. Now every such file the target does not hold is the
    surveyor's, with its role; what a code step did carry, and a copy a package replaces, is not asked about."""
    kept_ws(ws)
    nxt(ws)
    inv = read_json(ws.tak / "materials" / "inventory.json")["files"]
    assert {f["path"]: f["role"] for f in inv if "role" in f} == {
        "bench/statistics.py": "vendored", "lib/zz/LICENSE": "vendored", "lib/zz/empty.txt": "vendored",
        "win32/README.txt": "unbuilt", "win32/port.c": "unbuilt", "api/cfg.in": "interface", "asm/arm.S": "boundary"}
    assert sorted(f["path"] for f in inv if "role" not in f) == ["Makefile", "bench/stats.py"]
    b = brief(ws, "materials", "plan")
    assert "also has 2 files that are not code" in b and "| bench/ | 1 |" in b and "| lib/zz/ |" not in b
    assert "The inventory also lists 7 files" in b and "`boundary`: code of the project" in b
    assert ("| `bench/statistics.py` | vendored | 1 | 0 KB | a copy of the / statistics module |\n"
            "| `lib/zz/` | vendored | 2 | 0 KB | a copy of zz |\n"
            "| `win32/` | unbuilt | 2 | 0 KB | the Windows port |\n") in b
    assert materials.kept_note(ws).endswith("(vendored 3, unbuilt 2, interface 1, boundary 1), and they are not there "
                                            "now: the materials step has no verified plan.")

    plan = [{"path": "Makefile", "verdict": "drop", "reason": "cargo builds the target"},
            {"path": "bench/", "verdict": "copy", "reason": "a timing script and the module it imports"},
            {"path": "lib/zz/", "verdict": "copy", "target": "native/lib_zz/", "reason": "the licence of the copy"},
            {"path": "lib/zz/empty.txt", "verdict": "drop", "reason": "empty"},
            {"path": "win32/", "verdict": "drop", "reason": "the port was not migrated"},
            {"path": "api/cfg.in", "verdict": "drop", "reason": "cmake filled it; cargo has the version"},
            {"path": "asm/", "verdict": "by_code", "target": "native/asm/c/asm/", "reason": "the crate keeps its own"}]
    write_json(ws.tak / "materials" / "plan.json", {"entries": plan[:-2]})
    assert tak(ws, "verify", "materials", "plan") == 1          # a kept file needs its verdict like any other
    assert any("2 inventory files have no entry" in e and "asm/arm.S" in e
               for e in ws.receipt("materials", "plan")["errors"])
    write_json(ws.tak / "materials" / "plan.json", {"entries": plan})
    assert tak(ws, "verify", "materials", "plan") == 0
    a = nxt(ws)
    assert (ws.target / "bench/statistics.py").read_text() == "def mean(xs): ...\n"
    assert (ws.target / "native/lib_zz/LICENSE").read_text() == "zz licence\n"
    assert not (ws.target / "win32").exists() and (ws.target / "native/asm/c/asm/arm.S").read_text() == "changed\n"
    assert ws.state["phase"] == "report" and "report" in a["cmd"]
    assert tak(ws, "report") == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "| `win32/` | drop | — | 2 | the port was not migrated |" in rep
    assert ("7 files that the analysis said stay as they are were not in the target after the code steps (vendored "
            "3, unbuilt 2, interface 1, boundary 1). The materials step gave each a verdict: copy 2, drop 4, "
            "by_code 1 (the table under Materials has the reasons).") in rep
    assert ("images, ...), and 7 files that the analysis said stay as they are and that no code step put in the "
            "target (vendored 3, unbuilt 2, interface 1, boundary 1).") in rep
    assert "left as is" not in rep


def test_a_copied_library_of_many_folders_is_one_row_of_the_surveyors_brief(ws):
    """jsonnet: doc/third_party/ (MathJax, CodeMirror, js-yaml) is 3,232 files in 1,029 folders. The brief's table
    of the other files has a row per folder (103 KB there, when another analyst called the folder `material`);
    the kept files have a row per entry of the analysis."""
    for i in range(300):
        put(ws.source, f"doc/third_party/mj/d{i}/x.js", f"var x{i};\n")
    put(ws.source, "doc/index.html", "<script src=third_party/mj/d0/x.js></script>\n")
    analysis(ws, [*KEPT[:3], {"path": "doc/", "role": "material"},
                  {"path": "doc/third_party/", "role": "vendored", "reason": "MathJax"}])
    ws.set_phase("materials")
    code_done(ws)
    nxt(ws)
    assert len(materials.kept(materials.inventory(ws))) == 300
    b = brief(ws, "materials", "plan")
    assert "| `doc/third_party/` | vendored | 300 | 2 KB | MathJax |" in b and b.count("third_party") == 1
    write_json(ws.tak / "materials" / "plan.json", {"entries": [
        {"path": "Makefile", "verdict": "drop", "reason": "cargo"}, {"path": "doc/", "verdict": "copy", "reason": "site"}]})
    assert tak(ws, "verify", "materials", "plan") == 0           # one entry of the plan covers them all
    nxt(ws)
    assert (ws.target / "doc/third_party/mj/d299/x.js").read_text() == "var x299;\n"


def test_a_repo_with_no_file_left_as_it_is_gets_the_inventory_and_the_brief_it_got(ws):
    """Roles with nothing to carry (the common case: 25 of 40 old runs): no file has a "role", the brief has no
    second table, the report no sentence."""
    materials_ws(ws)
    analysis(ws, [*KEPT[:3], {"path": "README.md", "role": "material"}, {"path": "LICENSE", "role": "material"},
                  {"path": "docs/", "role": "material"}, {"path": "img/", "role": "material"},
                  {"path": ".DS_Store", "role": "material"}])
    code_done(ws)
    nxt(ws)
    inv = materials.inventory(ws)
    assert len(inv["files"]) == 7 and all(set(f) == {"path", "size", "binary"} for f in inv["files"])
    b = brief(ws, "materials", "plan")
    assert "also has 7 files that are not code" in b and "The inventory also lists" not in b
    assert materials.kept_note(ws) == ""
