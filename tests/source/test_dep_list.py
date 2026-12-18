"""The full list of third-party packages: the rules' draft, the dep-lister's answer, tak's check of its
lines, the final list and the book of drafts overruled."""

import json
import subprocess

from helpers.deps import write_list

from tak.cli import main
from tak.phases.deps import depsmd
from tak.source import deps

WHY = "the rules took yaml for the repo's own folder docs/yaml/"
ADD_YAML = {"action": "resolve", "imports": ["yaml"], "at": ["tinypy/config.py:3"], "why": WHY}


def scan(ws):
    assert main(["deps", "scan", "--ws", str(ws.root)]) == 0
    return {p["name"]: p for p in deps.draft(ws)["packages"]}


def writable(ws):
    """The test edits the source (tak keeps it read-only)."""
    subprocess.run(["chmod", "-R", "u+w", str(ws.source)], check=True)
    return ws.source


def hide_yaml(ws):
    """No manifest names PyYAML, and a folder of the repo is named yaml: the rules take `import yaml` for the repo's
    own code."""
    src = writable(ws)
    (src / "pyproject.toml").write_text((src / "pyproject.toml").read_text().replace('"PyYAML>=6", ', ""))
    (src / "docs" / "yaml").mkdir(parents=True)
    (src / "docs" / "yaml" / "build_docs.py").write_text("print('docs')\n")


def errors(ws):
    r = deps.verify_list(ws)
    return "\n".join(r["errors"])


def drafts(ws):
    """The advice of the lint checks on the list (never an error: tak/core/checks.py)."""
    return "\n".join(d["text"] for d in (ws.receipt("deps", deps.LIST_UID) or {}).get("lint") or [])


def test_a_package_the_rules_hide_is_added_with_its_lines_and_read_like_any_other(pyws):
    hide_yaml(pyws)
    draft = scan(pyws)
    assert "PyYAML" not in draft and "yaml" not in draft and "yaml" in deps.draft(pyws)["local"]   # lost silently
    write_list(pyws, {"PyYAML": ADD_YAML})
    assert main(["verify", "deps", "list", "--ws", str(pyws.root)]) == 0
    r = deps.finalize(pyws)
    assert r["added"] == ["PyYAML"]
    pk = deps.packages(pyws)
    y = pk["PyYAML"]
    assert y["listed_by"] == "agent" and y["action"] == "resolve" and y["at"] == ["tinypy/config.py:3"]
    assert {s["symbol"] for s in y["surface"]} == {"yaml.safe_load", "yaml.dump"}     # as if the rules saw it
    assert y["files"] == ["tinypy/config.py"] and not y["test_only"]
    assert pk["click"]["listed_by"] == "rule" and "draft_action" not in pk["click"]


def test_the_list_holds_each_package_once_with_lines_that_hold_the_name(pyws):
    """The list's form and its lines are checked; the draft is a hint: a package of it left out, a not_a_package for
    a name it does not have, an import name it gives another package are never errors, only the receipt's
    `lint` (one line of the warnings book), as are a short reason, the same package twice and a cited line that
    does not hold the name."""
    scan(pyws)
    root = str(pyws.root)
    assert "deps.list_shape" in errors(pyws) and "missing or not of the form" in errors(pyws)    # no list.json
    write_list(pyws, {"click": None})
    assert errors(pyws) == "" and "1 packages of the draft are not in the list" in drafts(pyws) \
        and "'click'" in drafts(pyws)
    write_list(pyws)
    items = json.loads(deps.list_path(pyws).read_text())["packages"]
    deps.list_path(pyws).write_text(json.dumps({"packages": items + [items[0]]}))
    assert errors(pyws) == "" and "[deps.list_form]" in drafts(pyws) and "the same package again" in drafts(pyws)

    def bad(name, item, text, check="deps.list_shape"):
        write_list(pyws, {name: item})
        e = errors(pyws)
        assert text in e and f"[{check}]" in e, e
        assert main(["verify", "deps", "list", "--ws", root]) == 1

    def advice(name, item, text, check):
        write_list(pyws, {name: item})
        assert errors(pyws) == "" and text in drafts(pyws) and f"[{check}]" in drafts(pyws), drafts(pyws)
        assert main(["verify", "deps", "list", "--ws", root]) == 0
    bad("click", {"action": "keep"}, '"action" is resolve | drop | not_a_package')
    bad("black", {"action": "drop"}, 'give the "why"')
    advice("black", {"action": "drop", "why": "a tool"}, 'give the "why"', "deps.list_form")
    # what the steps after do not need is advice: lines for a not_a_package, the import
    # names and lines of an added package (its used names are then read from nothing: the resolver searches)
    write_list(pyws, {"PyYAML": {"action": "not_a_package", "why": WHY}})     # a reason is enough
    assert errors(pyws) == "" and drafts(pyws) == ""
    advice("toml", {"action": "resolve", "why": WHY}, 'is best given "imports"', "deps.list_form")
    advice("toml", {"action": "not_a_package", "at": ["tinypy/config.py:3"], "why": WHY},
           "not_a_package for a name that is not in the draft", "deps.draft_answered")
    advice("toml", {"action": "not_a_package", "imports": ["toml"], "at": ["tinypy/config.py:3"], "why": WHY},
           "not_a_package for a name that is not in the draft", "deps.draft_answered")
    advice("toml", {"action": "resolve", "imports": ["toml"], "at": ["tinypy/config.py:3"], "why": WHY},
           "`toml` is not on line 3", "cite.name")
    bad("toml", {"action": "resolve", "imports": ["toml"], "at": ["tinypy/config.py:99"], "why": WHY},
        "has 15 lines", "deps.list")
    bad("toml", {"action": "resolve", "imports": ["toml"], "at": ["nowhere.py:1"], "why": WHY}, "no such file", "deps.list")
    write_list(pyws, {"PyYAML2": {"action": "resolve", "imports": ["yaml"], "at": ["tinypy/config.py:3"], "why": WHY}})
    errors(pyws)
    assert "the draft gives `yaml` (PyYAML) to another package" in drafts(pyws)


def test_the_lister_may_drop_a_package_the_code_imports_with_its_reason(pyws):
    """The lister may drop a package the code imports, with its reason: the lister's call, no advice against it (the
    resolver and the tests show what a drop costs)."""
    from tak.run import trust
    draft = scan(pyws)
    assert draft["pytest"]["test_only"] and draft["pytest"]["draft_action"] == "drop"
    write_list(pyws, {"PyYAML": {"action": "drop", "why": "the target reads its settings another way"}})
    assert errors(pyws) == "" and "PyYAML" not in drafts(pyws)
    assert not [w for w in trust.lines(pyws) if w["unit"] == deps.LIST_UID and "PyYAML" in json.dumps(w)]
    write_list(pyws, {"pytest": {"action": "drop", "why": "only the tests import it: the target's test framework"}})
    assert deps.verify_list(pyws)["ok"]
    deps.finalize(pyws)
    assert deps.load_decision(pyws, "pytest")["strategy"] == "drop"


def test_names_that_are_no_package_need_only_a_reason(pyws):
    """Accept a dependency lister's reason for rejecting a false package match without requiring a citation."""
    hide_yaml(pyws)                       # the package the rules miss: PyYAML
    scan(pyws)
    d = deps.draft(pyws)
    for junk in (" + ", " and "):
        d["packages"].append({"name": junk, "imports": [junk], "declared_in": [], "dev": False, "imported": True,
                              "test_only": False, "files": ["tinypy/cli.py"], "n_sites": 1, "surface": [],
                              "draft_action": "resolve"})
    deps.draft_path(pyws).write_text(json.dumps(d))
    hide = {" + ": {"action": "not_a_package", "why": "a piece of a string the code concatenates, not an import"},
            " and ": {"action": "not_a_package", "why": "a word of an error message the scan read as an import"},
            "PyYAML": ADD_YAML}
    write_list(pyws, hide)
    r = deps.verify_list(pyws)
    assert r["ok"] and r["not_a_package"] == 2, r
    assert r.get("lint") in (None, []), r["lint"]
    got = deps.finalize(pyws)
    assert sorted(got["not_packages"]) == [" + ", " and "] and got["added"] == ["PyYAML"]
    inv = deps.inventory(pyws)
    assert {x["name"]: x["at"] for x in inv["not_packages"]} == {" + ": [], " and ": []}
    assert "## Not packages (2" in depsmd.render_dropped(pyws, deps.assemble(pyws))


def test_not_a_package_and_an_answer_against_the_draft_are_shown(pyws):
    scan(pyws)
    write_list(pyws, {"click": {"action": "not_a_package", "at": ["tinypy/cli.py:1"],
                                "why": "a test of this kit pretends click is the repo's own code"},
                      "black": {"action": "resolve"}})
    assert deps.verify_list(pyws)["ok"]
    r = deps.finalize(pyws)
    assert r["not_packages"] == ["click"] and r["dropped"] == ["pytest"]
    inv = deps.inventory(pyws)
    assert "click" not in deps.packages(pyws) and "click" in inv["local"]
    assert inv["not_packages"] == [{"name": "click", "why": "a test of this kit pretends click is the repo's own code",
                                    "at": ["tinypy/cli.py:1"]}]
    assert not deps.decision_path(pyws, "black").exists()                       # a resolver decides it
    assert deps.load_decision(pyws, "pytest")["by"] == "dep-lister"
    md = depsmd.render(pyws, deps.assemble(pyws), draft=True)
    assert "Not packages (1" in md and "Dropped at listing (1" in md and "- **" not in md     # a line each
    out = depsmd.render_dropped(pyws, deps.assemble(pyws))
    assert "## Not packages (1" in out and "- **click**: a test of this kit" in out
    assert "## Dropped at listing (1" in out and "- **pytest**:" in out


def test_a_library_only_a_build_file_names_is_added_as_declared_there(pyws):
    (writable(pyws) / "Makefile").write_text("all:\n\tcc -o tool tool.c -lz\n")
    scan(pyws)
    write_list(pyws, {"zlib": {"action": "resolve", "imports": ["-lz"], "at": ["Makefile:2"],
                               "why": "the build links zlib; no rule reads a Makefile of a Python repo"}})
    assert deps.verify_list(pyws)["ok"], errors(pyws)
    deps.finalize(pyws)
    z = deps.packages(pyws)["zlib"]
    assert z["declared_in"] == ["Makefile"] and not z["imported"] and z["listed_by"] == "agent"


def test_a_build_file_cited_in_another_spelling_is_the_same_file(pyws):
    """`./Makefile` and the file's whole path name the file the repo's list calls `Makefile`: the list of manifests a
    package is declared in holds it once, under that name."""
    src = writable(pyws)
    (src / "Makefile").write_text("all:\n\tcc -o tool tool.c -lz\n")
    scan(pyws)
    write_list(pyws, {"zlib": {"action": "resolve", "imports": ["-lz"], "at": ["./Makefile:2", f"{src}/Makefile:2"],
                               "why": "the build links zlib; no rule reads a Makefile of a Python repo"}})
    assert deps.verify_list(pyws)["ok"], errors(pyws)
    deps.finalize(pyws)
    assert deps.packages(pyws)["zlib"]["declared_in"] == ["Makefile"]


def test_the_lister_is_asked_even_when_the_draft_is_empty(pyws):
    from helpers.flow import units_of

    from tak.phases.machine import next_action
    src = writable(pyws)
    (src / "pyproject.toml").write_text('[project]\nname = "tinypy"\nversion = "0.1.0"\n')
    for f in ("tinypy/config.py", "tinypy/cli.py", "tests/test_util.py"):
        (src / f).write_text("import os\n")
    assert scan(pyws) == {}
    pyws._state = None
    a = next_action(pyws)
    assert [u["agent"] for u in units_of(a)] == ["dep-lister"]
    write_list(pyws)
    assert deps.verify_list(pyws)["ok"]
    pyws._state = None
    next_action(pyws)
    assert deps.inventory(pyws)["packages"] == [] and pyws.state["phase"] == "plan"
