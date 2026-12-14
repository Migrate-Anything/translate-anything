"""the program way works for every pair, with no card and no face. A kept C suite (tiny-c's
tests/test_eval.c, run as it is) reaches code of a target that says nothing of how it is called: a small program of
the target reads one JSON request a line on stdin and writes one reply a line, and a C shim keeps the old functions
(parse_expr, eval_node, node_free) and forwards each call to it. The fake target here (the tests' `rust`) has no out
face, so the answer's build words are all the kit has."""
import os
import shutil
import stat

import pytest
from conftest import analysis
from helpers.kept import ROLES, SUITE
from helpers.process_layer import BUILD, LAYER, LINK, SERVER, SHIM

from tak.boundary import design
from tak.core.util import write_json
from tak.profiles import cards
from tak.testing import kepttarget


@pytest.mark.skipif(not shutil.which("cc"), reason="needs a C compiler")
def test_a_kept_c_suite_runs_through_a_program_of_a_target_with_no_face(ws, monkeypatch):
    assert cards.target_faces("rust") == []                 # the tests' fake target: no out face
    analysis(ws, ROLES, [SUITE])
    monkeypatch.setattr("tak.boundary.callers.callers", lambda w: [{"from": "the kept test suite tests/", "to": "root",
                                                     "kind": "c-abi", "kept_suite": "tests/", "surface": []}])
    group = {"callers": ["the kept test suite tests/"], "way": "subprocess", "layer_files": LAYER,
             "notes": "a program of the target, one JSON line in and out; a C shim keeps the old functions",
             "build_cmd": BUILD, "artifact": "calcsrv"}
    write_json(design.answer_path(ws), {"groups": [group]})
    assert design.verify(ws)["ok"]
    assert design.builds(ws) == [(design.groups(ws)[0], {"build_cmd": group["build_cmd"], "artifact": "calcsrv"})]
    assert "makes `$TAK_TARGET_DIR/calcsrv`" in design.notes_text(ws)

    (ws.target / "layer").mkdir(parents=True)
    (ws.target / "layer" / "calcsrv.py").write_text(SERVER)
    os.chmod(ws.target / "layer" / "calcsrv.py", stat.S_IRWXU)
    (ws.target / "layer" / "shim.c").write_text(SHIM)
    cfg = {"suite": "tests/", "needs": ["cc"], "source_build": "true",
           "target_prebuild": group["build_cmd"],
           "target_build": LINK,
           "cases": [{"id": "eval", "cmd": "./test_eval", "check": "exit", "files": ["tests/test_eval.c"]}]}
    base = {"eval": {"cmd": "./test_eval", "check": "exit", "files": ["tests/test_eval.c"], "stdout": "ok\n",
                     "exit_code": 0}}
    data = {"total": 0, "passed": 0, "failures": [], "build_errors": [], "suites": {}}
    kepttarget.target_run(ws, "tests", ws.tak / "kept" / "process", cfg, base, ws.source, data)
    assert not data["build_errors"] and (data["total"], data["passed"]) == (1, 1), data

    # the same suite on a program that answers wrong fails: the cases measure the program, not the shim
    (ws.target / "layer" / "calcsrv.py").write_text(SERVER.replace('float(eval(src))', 'float(eval(src)) + 1'))
    data = {"total": 0, "passed": 0, "failures": [], "build_errors": [], "suites": {}}
    kepttarget.target_run(ws, "tests", ws.tak / "kept" / "process2", cfg, base, ws.source, data)
    assert data["passed"] == 0 and data["failures"][0]["id"] == "eval"
