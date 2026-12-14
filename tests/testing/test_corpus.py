"""Compare corpus inputs, byte variants, and option sets against recorded source answers; group failures by difference.
The fixture contrasts byte-preserving output with a lossy UTF-8 conversion."""

import json
import os

from helpers.flow import write_exe

from tak.core import octets
from tak.core.util import read_json, write_json
from tak.run import sandbox
from tak.testing.acceptance import run as accrun
from tak.testing.diff import corpus, difftest, variants
from tak.testing.diff.harnesscheck import verify_harness

OLD = "#!/bin/sh\nprintf 'in:'\ncat\n"
OLD_FILE = "#!/bin/sh\nprintf 'in:'\ncat \"$1\"\n"
LOSSY = ("#!/usr/bin/env python3\nimport sys\nd = sys.stdin.buffer.read()\n"
         "sys.stdout.buffer.write(b'in:' + d.decode('utf-8', 'replace').encode())\n")


def setup(ws, new=OLD, corpus_cfg=None, cases=5, **cfg):
    """The old program in the source (copied into the scratch copy as it is), the new one in the target; `cases`
    hand-written cases, and the corpus config."""
    write_exe(ws.source / "tools" / "old", OLD)
    write_exe(ws.source / "tools" / "oldf", OLD_FILE)
    write_exe(ws.target / "bin" / "new", new)
    (ws.source / "samples").mkdir(exist_ok=True)
    (ws.source / "samples" / "a.txt").write_text("hello é world\n")
    (ws.source / "samples" / "b.txt").write_text("x*y\n")
    dt = difftest.dt_dir(ws)
    write_json(dt / "config.json", {"source_build": "", "target_build": "",
                                    "programs": {"p": {"source": "tools/old", "target": "bin/new"}},
                                    **({"corpus": corpus_cfg} if corpus_cfg is not None else {}), **cfg})
    for i in range(cases):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "stdin": f"line {i}\n"})


SPEC = [{"id": "samples", "program": "p", "inputs": {"glob": "samples/*.txt"}, "args": [[], ["-v"]]}]


# ---------------------------------------------------------------- bytes
def test_a_case_printing_bytes_that_are_not_utf8_is_recorded_and_compared_byte_for_byte(ws):
    setup(ws, new=LOSSY, corpus_cfg=[], corpus_none_reason="cases only here")
    write_json(difftest.dt_dir(ws) / "cases" / "bad.json", {"id": "bad", "stdin": {"hex": "61ff80"}})
    write_json(difftest.dt_dir(ws) / "cases" / "b64.json", {"id": "b64", "stdin": {"b64": "YoBj"}})
    data = difftest.run_cases(ws, 0)
    bad = {m["id"]: m for m in data["mismatches"]}
    assert set(bad) == {"bad", "b64"} and data["matched"] == 5           # Preserve non-UTF-8 output bytes.
    assert bad["bad"]["expected"]["stdout"] == "in:a\\xff\\x80"             # shown to the fixer as \xNN
    assert bad["bad"]["actual"]["stdout"] == "in:a��"
    assert read_json(difftest.dt_dir(ws) / "results_0.json")["mismatches"]  # the file holds it (valid UTF-8 JSON)
    write_exe(ws.target / "bin" / "new", OLD)
    assert difftest.run_cases(ws, 1)["matched"] == 7


def test_byte_inputs_are_checked(ws):
    setup(ws, corpus_cfg=[], corpus_none_reason="cases only here")
    write_json(difftest.dt_dir(ws) / "cases" / "x.json", {"id": "x", "stdin": {"hex": "zz"}})
    assert any("case x: stdin: bad bytes" in e for e in verify_harness(ws)["errors"])


def test_a_kept_suite_no_longer_takes_u_fffd_for_the_byte_it_replaced(ws):
    old = sandbox.sh("printf 'a\\200'", ws.root, dict(os.environ), reap=True)
    new = sandbox.sh("printf 'a\\357\\277\\275'", ws.root, dict(os.environ), reap=True)
    assert old["stdout"] == "a\udc80" and old["stdout"] != new["stdout"]   # errors="replace": both were "a�"
    assert sandbox.sh("printf 'a\\200'", ws.root, dict(os.environ))["stdout"] == "a�"   # a build: as before


def test_an_acceptance_case_with_bytes_records_and_grades(ws, tmp_path):
    write_exe(tmp_path / "old", OLD)
    write_exe(tmp_path / "lossy", LOSSY)
    c = {"id": "u", "kind": "cli", "stdin": {"hex": "c3"}, "files": {"in.bin": {"hex": "00ff"}},
         "judge": {"mode": "exact", "compare": ["stdout", "exit_code"], "expect_files": ["in.bin"]}}
    exp = accrun.execute(ws, c, "source", {}, exe=tmp_path / "old")
    assert exp["stdout"] == "in:\udcc3" and exp["files"]["in.bin"] == "\x00\udcff"
    write_json(tmp_path / "exp.json", exp)
    exp = read_json(tmp_path / "exp.json")
    assert accrun.grade(c, exp, accrun.execute(ws, c, "target", {}, exe=tmp_path / "old"))["status"] == "pass"
    g = accrun.grade(c, exp, accrun.execute(ws, c, "target", {}, exe=tmp_path / "lossy"))
    assert g["status"] == "fail" and g["expected"]["stdout"] == "in:\\xc3"


# ---------------------------------------------------------------- the corpus
def test_corpus_from_a_glob_and_from_a_command_gives_every_run(ws):
    cmd = 'for i in 1 2 3; do printf "ex $i\\n" > "$TAK_CORPUS_OUT/ex$i.md"; done'
    setup(ws, corpus_cfg=[*SPEC, {"id": "spec", "program": "p", "inputs": {"cmd": cmd}},
                          {"id": "plain", "program": "p", "inputs": {"glob": "samples/a.txt"}, "variants": False,
                           "variants_off_reason": "test"}])
    r = verify_harness(ws)
    assert r["ok"], r["errors"]
    rec = read_json(corpus.expected_path(ws))
    per_input = 1 + len(variants.KINDS) - 1                # as it is + each variant but `empty`
    # samples: 2 inputs x 10 + 1 empty, x 2 option sets; spec: 3 x 10 + 1; plain: 1 input, as it is
    assert rec["inputs"] == {"samples": 2, "spec": 3, "plain": 1}
    assert rec["sampled_of"] == (2 * per_input + 1) * 2 + (3 * per_input + 1) + 1 == len(rec["runs"])
    assert {r["v"] for r in rec["runs"] if r["e"] == "plain"} == {"orig"}
    assert sorted(p.name for p in (corpus.corpus_dir(ws) / "spec" / "inputs").iterdir()) == ["ex1.md", "ex2.md", "ex3.md"]
    assert r["corpus"]["runs"] == len(rec["runs"])
    stamp = rec["at"]
    assert verify_harness(ws)["ok"] and read_json(corpus.expected_path(ws))["at"] == stamp   # recorded once


def test_answers_are_recorded_again_when_the_old_side_s_own_files_change(ws):
    """Invalidate recorded corpus answers when source-side files change, even if the config is unchanged."""
    setup(ws, corpus_cfg=SPEC)
    drv = difftest.dt_dir(ws) / "driver" / "dump.sh"
    write_exe(drv, "#!/bin/sh\necho one\n")
    assert verify_harness(ws)["ok"]
    cfg = difftest.config(ws)
    assert corpus.recorded(ws, cfg)
    write_json(difftest.dt_dir(ws) / "cases" / "c0.json", {"id": "c0", "stdin": "other\n"})
    assert corpus.recorded(ws, cfg)                                     # a case: the answers stand
    write_exe(drv, "#!/bin/sh\necho == options\necho one\n")
    assert corpus.recorded(ws, cfg) is None                             # the old side changed: asked again
    key = read_json(corpus.expected_path(ws))["cfg_key"]
    assert verify_harness(ws)["ok"] and corpus.recorded(ws, cfg)
    assert read_json(corpus.expected_path(ws))["cfg_key"] != key


def test_byte_variants_catch_a_new_program_that_turns_bad_bytes_into_u_fffd(ws):
    setup(ws, new=LOSSY, corpus_cfg=SPEC)
    assert verify_harness(ws)["ok"]
    data = difftest.run_cases(ws, 0)
    c = data["corpus"]
    assert c["runs"] == 2 * (2 * 10 + 1) and c["failed"] > 0
    whats = {g["what"] for g in c["groups"]}
    assert "bytes that are not UTF-8 turned into U+FFFD" in whats
    # the inputs as they are, the empty one and a BOM in front are valid UTF-8: those runs agree (a NUL or a cut may
    # land inside the two bytes of the input's é and break it)
    assert not any({"orig", "empty", "bom"} & g["variants"].keys() for g in c["groups"])
    g = c["groups"][0]
    ex = g["examples"][0]
    assert os.path.exists(ex["input_file"]) and "\\x" in ex["expected"] and "�" in ex["actual"]
    assert ex["cmd"].startswith("bin/new") and "<" in ex["cmd"]
    items = difftest.failures(ws, 0)
    assert {i["kind"] for i in items} == {"corpus"} and len(items) == len(c["groups"])
    assert items[0]["key"].startswith("corpus:samples:")
    # the old program's answers were recorded once: a round runs only the new one
    write_exe(ws.target / "bin" / "new", OLD)
    ok = difftest.run_cases(ws, 1)["corpus"]
    assert ok["failed"] == 0 and ok["matched"] == ok["runs"] == c["runs"] and not difftest.failures(ws, 1)


def test_an_input_given_as_a_file(ws):
    cfg = [{"id": "f", "program": "pf", "inputs": {"glob": "samples/*.txt"}, "feed": "file:in.txt",
            "args": [["{file}"]]}]
    setup(ws, corpus_cfg=cfg)
    c = read_json(difftest.dt_dir(ws) / "config.json")
    c["programs"]["pf"] = {"source": "tools/oldf", "target": "bin/newf"}
    write_json(difftest.dt_dir(ws) / "config.json", c)
    write_exe(ws.target / "bin" / "newf", OLD_FILE.replace("cat", "tr x X <"))
    assert verify_harness(ws)["ok"]
    gs = difftest.run_cases(ws, 0)["corpus"]["groups"]
    assert gs and gs[0]["what"] == "text changed" and "in.txt" in gs[0]["examples"][0]["cmd"]


def test_the_budget_keeps_every_option_set_and_variant(ws):
    names = {"e": [f"i{n}" for n in range(50)]}
    cfg = {"corpus": [{"id": "e", "program": "p", "inputs": {"glob": "*"}, "args": [[], ["-a"], ["-b"]]}],
           "corpus_budget": {"runs": 40}}
    runs, total = corpus.plan(cfg, names)
    assert total == 3 * (50 * 10 + 1) and len(runs) == 40
    assert {(r["k"], r["v"]) for r in runs} == {(k, v) for k in range(3) for v in ["orig", *variants.KINDS]}
    assert corpus.plan(cfg, names)[0] == runs                                 # the same set every round


def _write_outputs(ws, eid, outs: dict) -> None:
    import gzip
    p = corpus.outputs_path(ws, eid)
    p.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(p, "wt", encoding="ascii") as f:
        for i, o in outs.items():
            f.write(json.dumps({"id": i, "out": o}) + "\n")


def test_thousands_of_failures_become_a_few_groups_and_each_unit_gets_a_few(ws, tmp_path):
    cfg = {"programs": {"p": {"source": "o", "target": "n"}},
           "corpus": [{"id": "e", "program": "p", "inputs": {"glob": "*"}, "args": [[], ["-x"]]}]}
    failed = []
    for i in range(3000):
        k, v = i % 2, ["cont", "lead", "big"][i % 3]
        exp = f"text {i} \udc80 end" if i % 5 else f"text {i}"
        act = f"text {i} � end" if i % 5 else f"text {i} more"
        failed.append({"r": {"e": "e", "input": f"i{i}", "v": v, "k": k, "id": f"e:i{i}:{v}:{k}"},
                       "field": "stdout", "actual": act, "stderr": "", "no_start": False, "size": i, "data": b"x",
                       "_exp": exp})
    _write_outputs(ws, "e", {x["r"]["id"]: {"stdout": x.pop("_exp")} for x in failed})
    corpus._classify(ws, failed)
    gs = corpus._groups(ws, cfg, failed, tmp_path / "ex")
    assert len(gs) == 2 and sum(g["count"] for g in gs) == 3000          # one per option set: the kind is a label
    assert {g["what"] for g in gs} == {"bytes that are not UTF-8 turned into U+FFFD"}
    assert all(set(g["kinds"]) == {"bytes that are not UTF-8 turned into U+FFFD", "text added"} for g in gs)
    assert all(len(g["examples"]) == 2 for g in gs)

    class OneUnit:
        def rank(self, text, key=None):
            return [{"unit": "U", "score": 1.0}]
    many = [{**gs[0], "gid": f"g{n}", "count": 100 - n} for n in range(20)]
    items = corpus.failures({"corpus": {"groups": many}}, OneUnit())
    assert len(items) == 20                       # every group goes to the route (the cut comes after it)


def test_what_changed():
    assert corpus.what_changed("a\udc80b", "a�b") == "bytes that are not UTF-8 turned into U+FFFD"
    assert corpus.what_changed("a\udc80b", "a") == "text with bytes that are not UTF-8 lost"
    assert corpus.what_changed("abc", "ac") == "text lost"
    assert corpus.what_changed("ac", "abc") == "text added"
    assert corpus.what_changed("abc", "axc") == "text changed"
    assert corpus.what_changed(0, 1) == "0 -> 1"


# ---------------------------------------------------------------- verify harness
def test_the_harness_needs_a_corpus_or_a_reason(ws):
    setup(ws)
    assert any("no `corpus`" in e for e in verify_harness(ws)["errors"])
    setup(ws, corpus_none_reason="it reads no input")
    assert verify_harness(ws)["ok"]
    setup(ws, corpus_cfg=[{"id": "x", "program": "p", "inputs": {"glob": "samples/*"}, "variants": False}])
    assert any("variants_off_reason" in e for e in verify_harness(ws)["errors"])
    setup(ws, corpus_cfg=[{"id": "x", "program": "q", "inputs": {"glob": "nothing/*"}}])
    errs = verify_harness(ws)["errors"]
    assert any("program `q` is not in programs" in e for e in errs)
    setup(ws, corpus_cfg=[{"id": "x", "program": "p", "inputs": {"glob": "nothing/*"}}])
    assert any("corpus `x`: no input" in e for e in verify_harness(ws)["errors"])


def test_a_weak_corpus_entry_goes_back(ws):
    setup(ws, corpus_cfg=SPEC)
    write_exe(ws.source / "tools" / "old", "#!/bin/sh\nexit 0\n")              # prints nothing: a stand-in passes
    for i in range(5):                                                       # cases that are not weak
        write_json(difftest.dt_dir(ws) / "cases" / f"c{i}.json", {"id": f"c{i}", "args": [], "compare": ["exit_code"],
                                                                  "env": {}})
    errs = verify_harness(ws)["errors"]
    assert any("corpus `samples`: weak" in e for e in errs)


def test_a_library_needs_an_api_dump_driver_in_a_corpus(ws):
    setup(ws, corpus_cfg=SPEC)
    write_json(ws.tak / "acceptance" / "features.json", {"kind": "library", "modules": []})
    assert any('"api_dump": true' in e for e in verify_harness(ws)["errors"])
    c = read_json(difftest.dt_dir(ws) / "config.json")
    c["programs"]["dump"] = {"source": "tools/old", "target": "bin/new", "api_dump": True, "target_files": []}
    write_json(difftest.dt_dir(ws) / "config.json", c)
    assert any("is in no corpus entry" in e for e in verify_harness(ws)["errors"])
    # a driver says where its code is: here one file built against both sides
    assert any("program `dump` is a driver written for this measure" in e for e in verify_harness(ws)["errors"])
    one = str(ws.source / "tools" / "old")
    c["programs"]["dump"]["driver"] = {"source": [one], "target": [one]}
    c["corpus"].append({"id": "tree", "program": "dump", "inputs": {"glob": "samples/*.txt"}})
    write_json(difftest.dt_dir(ws) / "config.json", c)
    assert verify_harness(ws)["ok"]
    write_json(ws.tak / "acceptance" / "features.json", {"kind": "app", "features": []})
    c["programs"].pop("dump")
    c["corpus"].pop()
    write_json(difftest.dt_dir(ws) / "config.json", c)
    assert verify_harness(ws)["ok"]                                          # an app needs none


def test_a_driver_names_its_files_in_the_target_and_they_are_no_units(ws, monkeypatch):
    """the delivery leaves a driver's target files out, so the harness-builder names them; an
    api_dump program must (it is a driver), a path must be in the target, and a plan unit's file is the product."""
    from tak.units import plan as uplan
    setup(ws, corpus_cfg=SPEC)
    c = read_json(difftest.dt_dir(ws) / "config.json")
    c["programs"]["dump"] = {"source": "tools/old", "target": "bin/new", "api_dump": True}
    write_json(difftest.dt_dir(ws) / "config.json", c)
    assert any("is an api_dump driver: list its files" in e for e in difftest.target_files_problems(ws, c))
    c["programs"]["dump"]["target_files"] = []
    assert difftest.target_files_problems(ws, c) == []                      # none in the target: said so
    (ws.target / "cmd" / "dump").mkdir(parents=True)
    (ws.target / "cmd" / "dump" / "main.go").write_text("package main\n")
    for bad, why in [("cmd/nodump/", "is not in the target"), ("../x", "is not a path inside"),
                     ("/abs", "is not a path inside")]:
        c["programs"]["dump"]["target_files"] = [bad]
        assert any(why in e for e in difftest.target_files_problems(ws, c)), bad
    c["programs"]["dump"]["target_files"] = ["cmd/dump"]                    # a folder, with or without its /
    assert difftest.target_files_problems(ws, c) == []
    monkeypatch.setattr(uplan, "file_owners", lambda w: {"cmd/dump/main.go": "ROOT__cli"})
    assert any("files of the plan's units" in e for e in difftest.target_files_problems(ws, c))
    c["programs"]["p"]["target_files"] = ["bin/new"]                       # a plain program may name its own too
    c["programs"]["dump"]["target_files"] = []
    assert difftest.target_files_problems(ws, c) == []


def test_a_file_of_a_measure_is_given_to_no_unit_and_who_only_asks(ws, capsys):
    """Query ownership with tak who and reject attempts to assign measurement files through tak own."""
    from tak.cli import main
    setup(ws, corpus_cfg=SPEC)
    c = read_json(difftest.dt_dir(ws) / "config.json")
    c["programs"]["dump"] = {"source": "tools/old", "target": "bin/new", "target_files": ["acc_driver/api/"]}
    write_json(difftest.dt_dir(ws) / "config.json", c)
    (ws.target / "acc_driver" / "api").mkdir(parents=True)
    (ws.target / "acc_driver" / "api" / "main.go").write_text("package main\n")
    assert difftest.measure_owner(ws, "acc_driver/api/main.go") == "dump"
    assert difftest.measure_owner(ws, "acc_driver/apix.go") is None and difftest.measure_owner(ws, "bin/new") is None
    capsys.readouterr()
    assert main(["who", "acc_driver/api/main.go", "bin/new", "--ws", str(ws.root)]) == 0
    got = json.loads(capsys.readouterr().out)
    assert "dump" in got["acc_driver/api/main.go"] and got["bin/new"] is None
    assert main(["own", "ROOT", "acc_driver/api/main.go", "--ws", str(ws.root)]) != 0
    # the file is asked of, not the string typed: the same file named from the workspace's folder
    assert main(["own", "ROOT", "target/acc_driver/api/main.go", "--ws", str(ws.root)]) != 0
    capsys.readouterr()
    assert main(["who", "target/acc_driver/api/main.go", "--ws", str(ws.root)]) == 0
    assert "dump" in json.loads(capsys.readouterr().out)["target/acc_driver/api/main.go"]
    assert not list((ws.tak / "owners").glob("*.json")) if (ws.tak / "owners").exists() else True


def test_json_keeps_bytes_and_shows_them(tmp_path):
    s = octets.decode(b"a\x80\xff\r\nb")
    write_json(tmp_path / "x.json", {"s": s})
    assert read_json(tmp_path / "x.json")["s"] == s and octets.encode(s) == b"a\x80\xff\r\nb"
    assert "\\udc80" in (tmp_path / "x.json").read_text()
    assert octets.show(s) == "a\\x80\\xff\r\nb"
    assert octets.unpack({"hex": "80"}) == "\udc80" and octets.unpack({"b64": "gA=="}) == "\udc80"
    assert octets.bad_input({"b64": "%%"}) and octets.bad_input(3) and not octets.bad_input(None)


# Compare complete outputs.
LATE = ("#!/usr/bin/env python3\nimport sys\nd = sys.stdin.buffer.read()\n"
        "d = d[:4997] + b'X' + d[4998:] if len(d) > 4997 else d\n"
        "sys.stdout.buffer.write(b'in:' + d)\nsys.stderr.write('note\\n')\n")


def test_a_difference_past_4000_characters_is_found_where_it_is(ws):
    """Find the differing field and output windows using complete recorded output, including differences beyond the excerpt."""
    setup(ws, new=LATE, corpus_cfg=[{"id": "big", "program": "p", "inputs": {"glob": "big/*.txt"},
                                     "compare": ["stderr", "stdout"], "variants": False,
                                     "variants_off_reason": "one long input is enough here"}])
    (ws.source / "big").mkdir()
    (ws.source / "big" / "a.txt").write_text("a" * 6000)
    write_exe(ws.source / "tools" / "old", OLD.replace("cat\n", "cat; echo note >&2\n"))
    assert verify_harness(ws)["ok"]
    rec = read_json(corpus.expected_path(ws))
    assert "out" not in rec["runs"][0] and set(rec["runs"][0]["hf"]) == {"stderr", "stdout"}
    assert corpus.outputs(ws, "big", {rec["runs"][0]["id"]})[rec["runs"][0]["id"]]["stdout"] == "in:" + "a" * 6000
    g = difftest.run_cases(ws, 0)["corpus"]["groups"]
    assert len(g) == 1 and g[0]["field"] == "stdout"            # Find the first field whose complete output differs.
    assert g[0]["what"] == "text changed"
    ex = g[0]["examples"][0]
    assert ex["first_difference_at"] == 5000 and ex["expected"] != ex["actual"]
    from tak.core import logs
    text = logs.text_of(logs.find(ws, ex["log"])[-1])
    assert "in:" + "a" * 6000 in text and "a" * 4997 + "X" in text      # the two whole outputs


def test_a_corpus_entry_whose_rules_erase_the_output_is_weak(ws):
    erase = [["(?s).+", "X", "the whole output is a time stamp here"]]
    setup(ws, corpus_cfg=[{**SPEC[0], "normalize": erase}])
    errs = verify_harness(ws)["errors"]
    assert any(e.startswith("[diff.normalize] corpus `samples`: weak") for e in errs)
    setup(ws, corpus_cfg=[{**SPEC[0], "normalize": [["(?s).+", "X"]]}])
    assert any("has no `why`" in e for e in verify_harness(ws)["errors"])


def test_a_group_keeps_its_key_when_the_kind_of_change_turns_into_another(ws, tmp_path):
    """A fix that turns "text lost" into "text changed" leaves the case failing: same entry, option set and field,
    same key (so the ledger does not say "fixed")."""
    cfg = {"programs": {"p": {"source": "o", "target": "n"}},
           "corpus": [{"id": "e", "program": "p", "inputs": {"glob": "*"}, "args": [[]]}]}

    def one(act):
        x = {"r": {"e": "e", "input": "i", "v": "cont", "k": 0, "id": "e:i:cont:0"}, "field": "stdout", "actual": act,
             "stderr": "", "no_start": False, "size": 1, "data": b"x"}
        _write_outputs(ws, "e", {"e:i:cont:0": {"stdout": "abc def"}})
        corpus._classify(ws, [x])
        return corpus._groups(ws, cfg, [x], tmp_path / "ex")[0]
    lost, changed = one("abc"), one("abc xyz")
    assert lost["what"] != changed["what"] and lost["gid"] == changed["gid"]


# Compare parameter combinations and files produced by the program.
AB = ("#!/bin/sh\na=; b=\nfor x in \"$@\"; do [ \"$x\" = -a ] && a=1; [ \"$x\" = -b ] && b=1; done\n"
      "if [ -n \"$a\" ] && [ -n \"$b\" ]; then printf 'IN:'; else printf 'in:'; fi\ncat\n")
OLD_O = "#!/bin/sh\nif [ \"$1\" = -o ]; then cat > \"$2\"; else cat; fi\n"
NEW_O_UP = "#!/bin/sh\nif [ \"$1\" = -o ]; then tr a-z A-Z > \"$2\"; else cat; fi\n"
NEW_O_NONE = "#!/bin/sh\nif [ \"$1\" = -o ]; then cat > /dev/null; else cat; fi\n"


def test_all_pairs_covers_every_pair_and_stays_small():
    import itertools
    for sizes in ([3, 3, 3], [13, 3, 2], [2, 2, 2, 2, 2], [4, 1, 3]):
        rows = corpus._all_pairs(sizes)
        assert rows == corpus._all_pairs(sizes)                       # the same rows every time
        for a, b in itertools.combinations(range(len(sizes)), 2):
            assert {(r[a], r[b]) for r in rows} == set(itertools.product(range(sizes[a]), range(sizes[b])))
    assert len(corpus._all_pairs([3, 3, 3])) <= 12 and len(corpus._all_pairs([13, 3, 2])) <= 42
    assert len(corpus._all_pairs([2] * 5)) < 2 ** 5


def test_no_params_keep_the_old_option_sets_and_runs():
    e = {"id": "e", "args": [[], ["-a"], ["-b"]]}
    assert corpus.option_sets(e) == [[], ["-a"], ["-b"]]
    names = {"e": ["i0", "i1"]}
    runs, total = corpus.plan({"corpus": [e]}, names)
    assert total == 3 * (2 * 10 + 1) and {r["k"] for r in runs} == {0, 1, 2}
    p = {**e, "args": [["{file}"], ["-r", "{params}", "{file}"]], "params": {"x": [[], ["-x", "1"]]}}
    sets = corpus.option_sets(p)
    assert sorted(map(tuple, sets)) == sorted([("{file}",), ("-x", "1", "{file}"), ("-r", "{file}"),
                                               ("-r", "-x", "1", "{file}")])


def test_a_fault_only_two_flags_together_show_is_found_with_params(ws):
    setup(ws, new=AB, corpus_cfg=[{"id": "s", "program": "p", "inputs": {"glob": "samples/*.txt"},
                                   "args": [[], ["-a"], ["-b"]]}])
    assert verify_harness(ws)["ok"]
    assert difftest.run_cases(ws, 0)["corpus"]["groups"] == []        # one flag at a time: the fault never shows
    setup(ws, new=AB, corpus_cfg=[{"id": "s", "program": "p", "inputs": {"glob": "samples/*.txt"}, "args": [[]],
                                   "params": {"a": [[], ["-a"]], "b": [[], ["-b"]]}}])
    r = verify_harness(ws)
    assert r["ok"], r["errors"]
    gs = difftest.run_cases(ws, 1)["corpus"]["groups"]
    assert len(gs) == 1 and sorted(gs[0]["args"]) == ["-a", "-b"] and gs[0]["field"] == "stdout"


def _files_setup(ws, new, **entry):
    setup(ws, corpus_cfg=[{"id": "o", "program": "po", "inputs": {"glob": "samples/*.txt"}, "args": [[]],
                           "params": {"out": [[], ["-o", "out.txt"]]}, **entry}])
    write_exe(ws.source / "tools" / "oldo", OLD_O)
    write_exe(ws.target / "bin" / "newo", new)
    c = read_json(difftest.dt_dir(ws) / "config.json")
    c["programs"]["po"] = {"source": "tools/oldo", "target": "bin/newo"}
    write_json(difftest.dt_dir(ws) / "config.json", c)


def test_a_file_the_program_writes_is_compared(ws):
    _files_setup(ws, NEW_O_UP, expect_files=["out.txt"])
    r = verify_harness(ws)
    assert r["ok"], r["errors"]
    rec = corpus.recorded(ws, difftest.config(ws))
    assert rec["written"]["o"]["out.txt"] > 0 and rec["combos"]["o"] == {"planned": 2, "ran": 2}
    gs = difftest.run_cases(ws, 0)["corpus"]["groups"]
    assert len(gs) == 1 and gs[0]["field"] == "file:out.txt" and gs[0]["args"] == ["-o", "out.txt"]
    ex = gs[0]["examples"][0]
    assert gs[0]["what"] == "text changed" and ex["actual"] == ex["expected"].upper() != ex["expected"]
    _files_setup(ws, NEW_O_NONE, expect_files=["out.txt"])
    assert verify_harness(ws)["ok"]
    gs = difftest.run_cases(ws, 1)["corpus"]["groups"]
    assert gs[0]["what"] == "file not written" and gs[0]["examples"][0]["actual"] == difftest.NO_FILE


def test_a_hand_case_compares_its_files_and_one_never_written_comes_back(ws):
    setup(ws, corpus_cfg=None, corpus_none_reason="a test of files")
    write_exe(ws.source / "tools" / "old", OLD_O)
    write_exe(ws.target / "bin" / "new", NEW_O_UP)
    write_json(difftest.dt_dir(ws) / "cases" / "o.json", {"id": "o", "args": ["-o", "out.txt"], "stdin": "abc\n",
                                                          "expect_files": ["out.txt"]})
    r = verify_harness(ws)
    assert r["ok"], r["errors"]                    # a stand-in writes no file: the case is not weak
    m = [x for x in difftest.run_cases(ws, 0)["mismatches"] if x["id"] == "o"]
    assert m and m[0]["fields"] == ["file:out.txt"] and m[0]["actual"]["file:out.txt"].startswith("ABC")
    write_json(difftest.dt_dir(ws) / "cases" / "o.json", {"id": "o", "args": ["-o", "out.txt"], "stdin": "abc\n",
                                                          "expect_files": ["nope.txt"]})
    errs = verify_harness(ws)["errors"]
    assert any("expect_files `nope.txt`: the old program wrote no such file" in e for e in errs), errs


def test_params_and_expect_files_have_a_shape_and_rows_cut_by_the_budget_come_back(ws):
    bad = {"programs": {"p": {}}, "corpus": [{"id": "e", "program": "p", "inputs": {"glob": "*"},
                                              "params": {"x": [["-x"]]}, "expect_files": ["../up.txt"]}]}
    probs = corpus.config_problems(ws, bad)
    assert any("params must be" in p for p in probs) and any("without `..`" in p for p in probs)
    setup(ws, corpus_cfg=[{"id": "s", "program": "p", "inputs": {"glob": "samples/*.txt"}, "args": [[]],
                           "variants": False, "variants_off_reason": "test",
                           "params": {"a": [[], ["-a"], ["-aa"]], "b": [[], ["-b"], ["-bb"]]}}],
          corpus_budget={"runs": 4})
    errs = verify_harness(ws)["errors"]
    assert any("rows of option sets x params never ran inside the budget" in e for e in errs), errs
