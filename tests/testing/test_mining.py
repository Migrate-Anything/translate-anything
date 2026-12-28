"""Identify downstream use through imports and require case citations to real lines in the selected repository."""

import dataclasses
import json

from helpers.flow import tak, write
from testing.test_acceptance import plan_py

from tak.core.util import read_json, write_json
from tak.phases.table import brief
from tak.testing import acceptance
from tak.testing.acceptance import mining


def _clone(root, name, files: dict):
    d = root / name
    for rel, text in files.items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(text)
    return d


def _lib(ws):
    plan_py(ws)
    ws.set_phase("testfix")
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "README: import tinypy",
                                                   "package": "tinypy", "modules": ["CLI", "Config", "Util"]})


def test_the_draft_is_the_profiles_import_reader(pyws, tmp_path):
    ws = pyws
    _lib(ws)
    talk = _clone(tmp_path, "talk", {"app.py": "# works with tinypy too\nimport tinypyx\nNAME = 'tinypy'\n"})
    real = _clone(tmp_path, "real", {"a.py": "x = 1\n", "app.py": "import os\nfrom tinypy.config import load\n"})
    old = _clone(tmp_path, "old", {"app.py": "import tinypy\nprint 'python 2'\n", "b.py": "print 'no use'\n"})
    assert mining.uses(ws, talk, "tinypy")["files"] == []                       # A substring match alone is not a package import.
    u = mining.uses(ws, real, "tinypy")
    assert u["files"] == ["app.py"] and u["imports"] == ["app.py:2"] and u["draft"] == "imports"
    u = mining.uses(ws, old, "tinypy")             # the reader cannot read Python 2: the substring, for that file
    assert u["files"] == ["app.py"] and u["unreadable"] == 2 and u["imports"] == []


def test_a_package_name_is_folded_only_as_its_language_folds_it(pyws, tmp_path, monkeypatch):
    """`tiny-calc` is `tiny_calc` in code only in a language whose build turns `-` into `_` (the profile's
    name_fold); in any other, `left_pad` is another package than `left-pad`."""
    ws = pyws
    _lib(ws)
    one = _clone(tmp_path, "one", {"app.py": "import left_pad\n", "old.py": "import left_pad\nprint 'python 2'\n"})
    assert not ws.profile.source.name_fold
    assert mining.uses(ws, one, "left-pad")["files"] == []
    prof = ws.profile
    folds = dataclasses.replace(prof, source=dataclasses.replace(prof.source, name_fold="-"))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: folds))
    two = _clone(tmp_path, "two", {"app.py": "from tiny_calc.fmt import show\n", "b.py": "import tiny\n",
                                   "old.py": "import tiny_calc\nprint 'python 2'\n"})
    assert mining.uses(ws, two, "tiny-calc")["files"] == ["app.py", "old.py"]


def test_a_python_library_is_found_by_the_name_its_code_writes(tmp_path):
    """The kit's Python profile folds `-`: a library whose manifest says tiny-calc is used by `import tiny_calc`."""
    from conftest import make_ws
    ws = make_ws(tmp_path, "tiny-py", "python-rust", kit_profiles=True)
    d = _clone(tmp_path, "down", {"app.py": "from tiny_calc.fmt import show\n", "b.py": "import tiny\n",
                                  "c.py": "import tiny_calcs\n"})
    assert mining.uses(ws, d, "tiny-calc", own=set())["files"] == ["app.py"]


def test_a_name_is_under_the_package_by_what_joins_names_in_its_language(tmp_path):
    """What joins a name to the package it is under is the profile's: `.` where names are dotted, else `/`, and
    the language's own mark (import_sep). In JS `lodash.merge` is another package than `lodash`; in PHP, whose
    profile says `\\`, `Monolog\\Handler` is under `Monolog`."""
    from conftest import make_ws
    ws = make_ws(tmp_path, "tiny-js", "js-rust", docs=None, kit_profiles=True)
    d = _clone(tmp_path, "down", {"a.js": "const m = require('lodash.merge')\n", "b.js": "import x from 'lodash/fp'\n",
                                  "c.js": "import _ from 'lodash'\n", "d.js": "import y from 'lodashx/fp'\n"})
    assert mining.uses(ws, d, "lodash", own=set())["files"] == ["b.js", "c.js"]
    ws = make_ws(tmp_path / "p", "tiny-php", "php-rust", docs=None, kit_profiles=True)
    d = _clone(tmp_path, "php", {"a.php": "<?php\nuse Monolog\\Handler\\StreamHandler;\n",
                                 "b.php": "<?php\nuse Monolog\\Logger;\n",
                                 "c.php": "<?php\nuse Monologue\\Handler\\X;\n"})
    assert mining.uses(ws, d, "Monolog", own=set())["files"] == ["a.php", "b.php"]


def test_a_profile_with_no_import_reader_keeps_the_substring_and_says_so(pyws, tmp_path, monkeypatch):
    ws = pyws
    _lib(ws)
    prof = ws.profile
    bare = dataclasses.replace(prof, source=dataclasses.replace(prof.source, import_scanner="syntax", syntax={}))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: bare))
    talk = _clone(tmp_path, "talk", {"app.py": "# works with tinypy too\n"})
    assert mining.uses(ws, talk, "tinypy")["files"] == ["app.py"] and mining.reader(bare.source) is None
    dl = _clone(tmp_path, "dl", {"talk/app.py": "# works with tinypy too\n"})
    deps = tmp_path / "deps.txt"
    deps.write_text(json.dumps({"repo": "x/talk", "path": str(dl / "talk"), "stars": 1}) + "\n")
    bare.source.dependents = f"cat {deps}  # {{pkg}}"
    assert tak("acceptance", "mine", "--ws", str(ws.root)) == 0
    st = read_json(acceptance.base.mined_dir(ws) / "status.json")
    assert st["draft"] == "substring" and "no import reader" in st["draft_why"]


def test_a_repos_cases_cite_the_lines_they_come_from(pyws, tmp_path):
    ws = pyws
    root = str(ws.root)
    _lib(ws)
    d = _clone(tmp_path, "real", {"app.py": "import os\nfrom tinypy.config import load\nload('a.yml')\nprint(1)\n"})
    write_json(acceptance.base.acc_dir(ws) / "repos.json", {"acc.repo.real": {
        "unit": "acc.repo.real", "repo": "x/real", "dir": str(d), "aim": ["Util"], "stars": 1,
        "imports": ["app.py:2"]}})
    b = brief(ws, "tests", "acc.repo.real")
    assert "`app.py:2`" in b and '"from": ["<file>:<line>"' in b

    def case(**kw):
        fx = acceptance.base.acc_dir(ws) / "fixtures" / "cfg"
        fx.mkdir(parents=True, exist_ok=True)
        (fx / "use.py").write_text("print('ok')\n")
        write(ws, "tp/examples/acc_cfg.sh", "echo ok\n")
        write_json(acceptance.base.cases_dir(ws) / "cfg.json", {
            "id": "cfg", "unit": "acc.repo.real", "task": "load a config", "kind": "snippet",
            "source_snippet": "fixtures/cfg/use.py", "target_snippet": "tp/examples/acc_cfg.sh", "covers": {"modules": ["Config"]}, "judge": {"mode": "exact"},
            **kw})

    def errors():
        assert tak("verify", "acceptance", "acc.repo.real", "--ws", root) == 1
        return ws.receipt("tests", "acc.repo.real")["errors"]
    case()
    assert any(e.startswith("[acc.from] cfg: give \"from\"") for e in errors())   # Reject missing case provenance.
    case(**{"from": ["app.py:9"]})
    assert any("app.py has 4 lines" in e for e in errors())
    case(**{"from": ["app.py:4"]})                  # a line that does not hold the name: advice, not an error
    assert tak("verify", "acceptance", "acc.repo.real", "--ws", root) == 0
    assert any(x["check"] == "cite.name" and "is not on line 4" in x["text"]
               for x in ws.receipt("tests", "acc.repo.real")["lint"])
    case(**{"from": ["../real/app.py:2"]})
    assert any("no such file" in e for e in errors())
    case(**{"from": ["app.py:2-3"]})
    assert tak("verify", "acceptance", "acc.repo.real", "--ws", root) == 0


def test_a_repo_with_nothing_usable_says_why(pyws, tmp_path):
    ws = pyws
    root = str(ws.root)
    _lib(ws)
    d = _clone(tmp_path, "real", {"app.py": "import tinypy\n"})
    write_json(acceptance.base.acc_dir(ws) / "repos.json", {"acc.repo.real": {
        "unit": "acc.repo.real", "repo": "x/real", "dir": str(d), "aim": ["Util"], "stars": 1}})
    notes = acceptance.base.api_notes_path(ws, "acc.repo.real")
    assert tak("verify", "acceptance", "acc.repo.real", "--ws", root) == 1
    write_json(notes, {"why": "short"})
    assert tak("verify", "acceptance", "acc.repo.real", "--ws", root) == 1
    write_json(notes, {"why": "it imports the package and never calls it", "seen": ["app.py:7"]})
    assert tak("verify", "acceptance", "acc.repo.real", "--ws", root) == 1
    write_json(notes, {"why": "it imports the package and never calls it", "seen": ["app.py:1"]})
    assert tak("verify", "acceptance", "acc.repo.real", "--ws", root) == 0
    notes.unlink()
    notes.with_suffix(".txt").write_text("nothing usable\n")                # no reason in its form: refused
    assert tak("verify", "acceptance", "acc.repo.real", "--ws", root) == 1


def test_an_import_names_the_library_by_its_package_or_its_files():
    dot, slash = (".",), ("/",)
    assert mining._names_lib("tinypy.config", {"tinypy"}, set(), dot)
    assert mining._names_lib("semver/ranges/x", {"semver"}, set(), slash)
    assert not mining._names_lib("tinypyx", {"tinypy"}, set(), dot)
    assert not mining._names_lib("./semver", {"semver"}, set(), slash)
    assert not mining._names_lib("semver.ranges", {"semver"}, set(), slash)         # a dot joins nothing there
    assert mining._names_lib("tiny_calc::fmt", {"tiny_calc"}, set(), ("/", "::"))     # the profile's import_sep
    # a repo that keeps a copy of the library includes it by a relative path (cJSON-rust-sbx: 2 such repos)
    assert mining._names_lib("../../vendor/cjson/cJSON.h", {"cJSON"}, {"cJSON.h"}, slash)
    assert mining._names_lib("cjson/cJSON.h", {"cJSON"}, {"cJSON.h"}, slash)
    assert not mining._names_lib("../ccjson.h", {"cJSON"}, {"cJSON.h"}, slash)
