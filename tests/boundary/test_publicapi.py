"""Preserve all functions declared by kept public headers and all exported shared-library names, including untested ones."""

import glob
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import analysis, configure
from helpers.acceptance import plan_calc
from helpers.flow import nxt, plan

from tak.boundary import design
from tak.cli import main
from tak.core.util import read_json, write_json
from tak.run import delivercontract
from tak.testing import deliver

HEADERS = ["src/lexer.h", "src/parser.h", "src/eval.h"]
ALL = {"lexer_init", "lexer_next", "parse_expr", "node_free", "eval_node"}

# the old build: a shared library of the three files, and one more exported function no header declares (cmark's
# cmark_node_check, declared in an internal header the delivery deletes)
INSTALL = """set -e
mkdir -p "$1/lib" "$1/include"
printf 'int calc_debug(void) { return 0; }\\n' > debug.c
cc -shared -fPIC -o "$1/lib/libcalc.so.1" src/lexer.c src/parser.c src/eval.c debug.c
ln -s libcalc.so.1 "$1/lib/libcalc.so"
cp src/parser.h "$1/include/"
"""


def contract(ws, keep, commands=('sh install.sh {prefix}',), abi=True):
    (ws.source / "install.sh").write_text(INSTALL)
    c = ws.root.parent / "contract.toml"
    c.write_text('[deliver]\ndelete = ["**/*.c"]\nkeep = ' + json.dumps(keep) + '\nignore = ["debug.c"]\n'
                 + ("" if abi else "abi = false\n")
                 + '[[deliver.build]]\nname = "main"\ncommands = ' + json.dumps(list(commands)) + "\n")
    delivercontract.copy_contract(ws, c)


def analysed(ws):
    for f in glob.glob(str(ws.source_docs / "temp" / "dependency_graphs" / "*.json")):   # CodeWiki gives the kind
        g = json.loads(Path(f).read_text())
        write_json(Path(f), {k: {**v, "component_type": "struct" if k.endswith(("::Node", "::Token")) else "function"}
                             for k, v in g.items()})
    analysis(ws, [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
                  {"path": "Makefile", "role": "build"}])         # no kept suite: no caller in the repo


def surface(ws):
    from tak.boundary.callers import callers
    return {x["name"] for e in callers(ws) if e.get("public_api") for x in e["surface"]}


def test_a_kept_name_inside_a_deleted_folder_is_no_public_header(ws):
    """The kept headers are the public API. A header name the contract keeps (`eval.h`, at any depth) also matches a
    copy inside a folder the contract deletes whole: that copy is deleted, so it is no API of the delivered repo."""
    from tak.boundary import publicapi
    (ws.source / "old" / "z").mkdir(parents=True)
    (ws.source / "old" / "z" / "eval.h").write_text("int old_eval(void);\n")
    (ws.source / "install.sh").write_text(INSTALL)
    c = ws.root.parent / "contract.toml"
    c.write_text('[deliver]\ndelete = ["**/*.c", "old/**"]\nkeep = ["eval.h", "src/lexer.h"]\n'
                 '[[deliver.build]]\nname = "main"\ncommands = ["sh install.sh {prefix}"]\n')
    delivercontract.copy_contract(ws, c)
    assert publicapi._matched(ws) == ["src/eval.h", "src/lexer.h"]
    assert [x[0] for x in read_json(delivercontract.overridden_path(ws))["files"]] == ["old/z/eval.h"]


def test_a_kept_header_makes_the_plan_export_what_no_test_calls(ws):
    from tak.boundary.callers import callers
    from tak.boundary.exportlayer import export_unit
    from tak.phases.build.verify import verify_plan
    from tak.phases.table import brief
    from tak.testing import apiround
    analysed(ws)
    assert callers(ws) == [] and "**/src/ffi/**" not in design.forbidden_allowed_in(ws)   # No public API callers.
    contract(ws, HEADERS + ["Makefile"])
    (e,) = callers(ws)
    assert e["public_api"] and e["kind"] == "c-abi" and sorted(e["headers"]) == sorted(HEADERS) and not e["libraries"]
    assert surface(ws) == ALL                               # macros (EVAL_OK) and types (Node, Token) are no symbols
    assert "**/src/ffi/**" in design.forbidden_allowed_in(ws)   # the export layer may use unsafe
    plan_calc(ws)
    r = verify_plan(ws, "ROOT")
    assert not [x for x in r["errors"] if "export" in x]       # no exports: advice, the steps after read it
    assert any('ROOT lists no "exports"' in x["text"] and "lexer_init" in x["text"] for x in r["lint"])
    b = brief(ws, "plan", "ROOT")
    assert "programs outside the repo call this library through `c-abi`" in b and "lexer_init" in b
    root = json.loads(ws.plan_json("ROOT").read_text())
    used = ("parse_expr", "eval_node", "node_free")            # what the repo's own test calls
    plan(ws, "ROOT", {**root, "owned_files": ["calc/src/ffi/mod.rs"], "api": [],
                      "exports": [{"name": n, "file": "calc/src/ffi/mod.rs"} for n in used]})
    r = verify_plan(ws, "ROOT")
    assert not [x for x in r["errors"] if "export" in x]        # which names: advice
    (err,) = [x["text"] for x in r["lint"] if x["check"] == "plan.exports"]
    assert "miss 2 names" in err and "lexer_init" in err and "lexer_next" in err and "2 of them are the public API" in err
    plan(ws, "ROOT", {**root, "owned_files": ["calc/src/ffi/mod.rs"], "api": [],
                      "exports": [{"name": n, "file": "calc/src/ffi/mod.rs"} for n in sorted(ALL)]})
    assert not [x for x in verify_plan(ws, "ROOT")["errors"] if "export" in x]

    # a test round: the target's static library lacks two names -> one item, to the unit of the export layer
    write_json(apiround.results_path(ws, 0), {"missing": ["lexer_init", "lexer_next"], "error": "", "checked": 5})
    (item,) = apiround.failures(ws, 0)
    assert item["kind"] == "exports" and "lexer_init" in item["detail"]
    assert item["candidates"][0]["unit"] == export_unit(ws) and export_unit(ws)


def test_a_contract_that_keeps_no_abi_keeps_its_headers_as_documents(ws):
    """With abi=false, retained headers serve as specification material without requiring callable ABI exports.
    The default contract continues to preserve the public ABI."""
    from tak.boundary import publicapi
    from tak.boundary.callers import callers
    analysed(ws)
    contract(ws, HEADERS + ["Makefile"])
    assert [e["kind"] for e in callers(ws)] == ["c-abi"] and publicapi.kinds(ws)
    contract(ws, HEADERS + ["Makefile"], abi=False)
    write_json(delivercontract.baseline_path(ws, "main"), {"exports": {"lib/libcalc.so.1": sorted(ALL)}})
    assert callers(ws) == [] and publicapi.kinds(ws) == set() and publicapi.libraries(ws) == {}
    assert delivercontract.contract(ws)["abi"] is False
    old = {"exports": {"lib/libcalc.so.1": sorted(ALL)}}
    new = {"exports": {}, "needs": {}, "imports": {}, "loads": {}}
    assert not [p for p in deliver.libraries.library_problems(ws, old, new) if "export" in p]
    contract(ws, HEADERS + ["Makefile"])
    assert any("does not export" in p for p in deliver.libraries.library_problems(ws, old, {**new, "exports": {
        "lib/libcalc.so.1": ["parse_expr"]}}))
    assert "abi" in " ".join(delivercontract.contract_errors({"abi": "no", "build": [{"name": "x", "commands": ["true"]}]}))


def test_the_config_names_the_public_headers_without_a_contract(ws):
    analysed(ws)
    configure(ws, public_api=["src/lexer.h"])
    assert surface(ws) == {"lexer_init", "lexer_next"}
    configure(ws, public_api=[])
    assert surface(ws) == set()


@pytest.mark.skipif(not shutil.which("cc") or not shutil.which("nm"), reason="needs cc and nm")
def test_the_old_library_decides_which_names_users_link(ws):
    """The baseline (before the plan) reads what the installed shared library exports: calc_debug, which no kept
    header declares, is required; extra_only, which a kept header declares and the library does not export (another
    platform's function), is not, since the delivered library must export the old one's names exactly."""
    from tak.boundary import publicapi
    analysed(ws)
    (ws.source / "src" / "extra.h").write_text("int extra_only(void);\n")
    contract(ws, HEADERS + ["src/extra.h"])
    ws.set_phase("plan")
    a = nxt(ws)
    assert a["action"] == "job" and "deliver baseline" in a["cmd"]          # the plan waits for the baseline
    assert main(["deliver", "baseline", "--ws", str(ws.root)]) == 0
    base = read_json(delivercontract.baseline_path(ws, "main"))
    assert base["ok"] and base["exports"] == {"lib/libcalc.so.1": sorted(ALL | {"calc_debug"})}   # not the symlink
    assert surface(ws) == ALL | {"calc_debug"}
    i = publicapi.required(ws)
    assert i["not_exported"] == ["extra_only"] and i["libraries"] == ["lib/libcalc.so.1"]
    assert next(x for x in i["entries"] if x["name"] == "lexer_init")["file"] == "src/lexer.h"
    assert "file" not in next(x for x in i["entries"] if x["name"] == "calc_debug")


def test_the_delivered_library_exports_exactly_the_old_names():
    want = {"lib/libcalc.so.1": ["a", "b"]}
    assert deliver.libraries.export_problems(want, {"lib/libcalc.so.1": ["a", "b"]}) == []
    assert deliver.libraries.export_problems(want, {}) == []                       # gone: the install tree check says so
    (miss,) = deliver.libraries.export_problems(want, {"lib/libcalc.so.1": ["a"]})
    assert "does not export 1 names" in miss and "['b']" in miss
    (more,) = deliver.libraries.export_problems(want, {"lib/libcalc.so.1": ["a", "b", "rust_helper"]})
    assert "exports 1 names the source's library does not" in more and "rust_helper" in more
    assert more.endswith("exports exactly its names")       # the target's face says no way to hide one: no advice
    (more,) = deliver.libraries.export_problems(want, {"lib/libcalc.so.1": ["a", "b", "x"]}, "a version script")
    assert more.endswith("(hide the others: a version script)")


@pytest.mark.skipif(not all(map(shutil.which, ("cc", "nm", "readelf"))), reason="needs cc, nm and readelf")
def test_the_delivered_library_needs_no_more_libraries_and_loads(ws, tmp_path):
    """Reject delivered libraries with new runtime dependencies or unresolved symbols relative to the baseline."""
    analysed(ws)
    contract(ws, HEADERS)
    assert main(["deliver", "baseline", "--ws", str(ws.root)]) == 0
    base = read_json(delivercontract.baseline_path(ws, "main"))
    assert base["needs"] == {"lib/libcalc.so.1": ["libc.so.6"]} and base["loads"] == {"lib/libcalc.so.1": ""}
    c = delivercontract.contract(ws)
    (b,) = c["build"]

    def delivered(name, debug, flags=""):
        tree = tmp_path / name
        shutil.copytree(ws.source, tree)
        (tree / "install.sh").write_text(INSTALL.replace("int calc_debug(void) { return 0; }", debug)
                                         .replace("eval.c debug.c\n", f"eval.c debug.c {flags}\n"))
        r = deliver.install.run_build(ws, c, b, name, tree)
        assert r["built"], r["errors"]
        return r, deliver.libraries.library_problems(ws, base, r)

    r, probs = delivered("same", "int calc_debug(void) { return 0; }")
    assert probs == [] and r["needs"] == base["needs"] and r["loads"] == base["loads"]
    r, (p,) = delivered("more", "int calc_debug(void) { return 0; }", "-Wl,--no-as-needed -lm")
    assert "libm.so.6" in p and "which the source's library does not" in p and "fake: link with cc" in p
    r, probs = delivered("unresolved", "int calc_missing(void); int calc_debug(void) { return calc_missing(); }")
    (p,) = [x for x in probs if "does not load" in x]
    assert "calc_missing" in p and "fake: link with cc" in p
    assert r["needs"] == base["needs"]                     # the same libraries: only loading shows it


@pytest.mark.skipif(not all(map(shutil.which, ("cc", "nm"))), reason="needs cc and nm")
def test_the_delivered_library_takes_no_more_names_than_the_old_one(ws, tmp_path):
    """Check new imported symbols against baseline groups, explicit reasons, and allowed runtime dependencies."""
    from tak.phases.table import brief
    analysed(ws)
    contract(ws, HEADERS)
    assert main(["deliver", "baseline", "--ws", str(ws.root)]) == 0
    base = read_json(delivercontract.baseline_path(ws, "main"))
    old = base["imports"]["lib/libcalc.so.1"]
    assert old and "execvp" not in old and not any("@" in x for x in old)
    c = delivercontract.contract(ws)
    (b,) = c["build"]

    def delivered(name, debug):
        tree = tmp_path / name
        shutil.copytree(ws.source, tree)
        (tree / "install.sh").write_text(INSTALL.replace("int calc_debug(void) { return 0; }", debug))
        r = deliver.install.run_build(ws, c, b, name, tree)
        assert r["built"], r["errors"]
        return r, deliver.libraries.library_problems(ws, base, r)

    r, probs = delivered("same", "int calc_debug(void) { return 0; }")
    assert probs == [] and r["imports"] == base["imports"]
    _, probs = delivered("runtime", "void *malloc(unsigned long); int calc_debug(void) { return !malloc(1); }")
    assert probs == []                                     # the target runtime's name
    _, (p,) = delivered("exec", "int execvp(const char *, char *const *); "
                                "int calc_debug(void) { return execvp(\"x\", 0); }")
    assert "runs other programs" in p and "execvp" in p and "fake: link with cc" in p
    write_json(deliver.commands.notes_path(ws), {"execvp": "the old tool did it too", "getppid": "the C code asked its parent"})
    from tak.core import checks
    with checks.capture() as adv:
        _, probs = delivered("exec2", "int execvp(const char *, char *const *); "
                                      "int calc_debug(void) { return execvp(\"x\", 0); }")
    assert probs == []                                     # a reason lets it in, as advice
    (a,) = adv
    assert a["check"] == "deliver.imports_group" and "runs other programs" in a["text"] \
        and "the old tool did it too" in a["text"]
    other = "int getppid(void); int calc_debug(void) { return getppid(); }"
    _, probs = delivered("reason", other)
    assert probs == []
    write_json(deliver.commands.notes_path(ws), {})
    _, (p,) = delivered("noreason", other)
    assert "['getppid']" in p and str(deliver.commands.notes_path(ws)) in p and "fake: link with cc" in p
    txt = brief(ws, "deliver", "deliver")
    assert "### `deliver.library`" in txt.split("\n## Hints\n")[1] and "soname" not in txt.split("\n## Hints\n")[0]
    assert f"takes only these {len(old)} names" in txt and str(deliver.commands.notes_path(ws)) in txt
    assert "runs other programs (exec*" in txt


def test_a_delivered_library_takes_the_old_names_the_runtime_s_or_ones_with_a_reason():
    want = {"lib/libcalc.so.1": ["free", "memcpy"]}
    groups = {"runs other programs": ["exec*", "fork"], "looks up functions at run time": ["dlsym"]}

    def probs(have, why=None, old=want):
        return deliver.libraries.imports_problems(old, {"lib/libcalc.so.1": have}, ["pthread_*"], groups, why or {}, "fix",
                                        "notes.json")
    assert probs(["free", "memcpy"]) == []
    assert probs(["free", "memcpy", "pthread_create"]) == []             # the target's runtime
    assert deliver.libraries.imports_problems(want, {}, [], groups, {}) == []      # gone: the install tree check says so
    (p,) = probs(["free", "open64"])
    assert "['open64']" in p and "fix" in p and "notes.json" in p
    assert probs(["free", "open64"], {"open64": "reads the file the user names"}) == []
    adv: list[str] = []
    (p,) = deliver.libraries.imports_problems(want, {"lib/libcalc.so.1": ["execvp", "fork", "dlsym"]}, ["pthread_*"], groups,
                                    {"execvp": "why", "dlsym": "why"}, "fix", "notes.json", adv)
    assert "['fork']" in p and "runs other programs" in p        # no reason: refused, its group named
    assert len(adv) == 2 and any("looks up functions at run time" in a and "dlsym: why" in a for a in adv) \
        and any("runs other programs" in a and "['execvp']" in a for a in adv)   # a reason: advice
    old = {"lib/libcalc.so.1": ["execv", "free"]}                       # the old one runs programs: the group is open
    (p,) = probs(["execv", "execvp", "free"], old=old)
    assert "['execvp']" in p and "runs other programs" not in p
    assert probs(["execv", "execvp", "free"], {"execvp": "the old library ran programs too"}, old) == []


def test_the_delivered_library_needs_what_the_old_one_needs():
    want = {"lib/libcalc.so.1": ["libc.so.6"]}
    assert deliver.libraries.needs_problems(want, {"lib/libcalc.so.1": ["libc.so.6", "ld-linux-x86-64.so.2"]},
                                  ["ld-linux*"]) == []    # the loader: in every process
    assert deliver.libraries.needs_problems(want, {}, []) == []      # gone: the install tree check says so
    (p,) = deliver.libraries.needs_problems(want, {"lib/libcalc.so.1": ["libgcc_s.so.1", "libc.so.6"]}, ["ld-linux*"], "fix")
    assert "['libgcc_s.so.1']" in p and p.endswith("; fix")
    assert deliver.libraries.load_problems({"a.so": ""}, {"a.so": ""}) == []
    assert deliver.libraries.load_problems({"a.so": "no libfoo"}, {"a.so": "undefined symbol: x"}) == []   # nor the old one
    (p,) = deliver.libraries.load_problems({"a.so": ""}, {"a.so": "undefined symbol: _Unwind_Backtrace"})
    assert "does not load" in p and "_Unwind_Backtrace" in p


@pytest.mark.skipif(not shutil.which("cc") or not shutil.which("ar"), reason="needs cc and ar")
def test_a_test_round_reads_what_the_target_library_exports(ws, monkeypatch):
    """`tak check run`: the boundary's export check on the target's static library, against the public API."""
    from tak.testing import apiround
    monkeypatch.delenv("CARGO_TARGET_DIR", raising=False)
    analysed(ws)
    contract(ws, HEADERS)
    rel = ws.target / "target" / "release"
    rel.mkdir(parents=True)
    obj = rel / "lexer.o"
    subprocess.run(["cc", "-c", "-o", str(obj), str(ws.source / "src" / "lexer.c")], check=True)
    subprocess.run(["ar", "crs", str(rel / "libcalc.a"), str(obj)], check=True)   # only the lexer is exported
    out = apiround.check_round(ws, 0)
    assert out["checked"] == 5 and out["missing"] == ["eval_node", "node_free", "parse_expr"] and not out["error"]
    assert read_json(apiround.results_path(ws, 0))["missing"] == out["missing"]
