"""A std_only run (config): the target uses its standard library only. No deps strategy with packages, no ROOT
extra_packages, no export layer's crate (c-abi: libc), and no manifest of the target names a package from outside
the workspace. It is the user's word: it fails the unit that adds the package (check std_only, protocol)."""

from pathlib import Path

import pytest
from helpers.deps import finish_list

from tak.cli import main
from tak.core.util import read_json, write_json
from tak.phases.deps import depsmd
from tak.run import targetpkgs
from tak.source import deps


def std_only(ws, on=True):
    st = read_json(ws.state_path)
    st["config"]["std_only"] = on
    write_json(ws.state_path, st)
    ws._state = None


def entry(ws, name):
    return deps.packages(ws)[name]


def test_std_only_deps_decisions_and_plan(pyws):
    from helpers.flow import plan

    from tak.phases.build.verify import verify_plan
    from tak.phases.table import brief
    ws = pyws
    assert main(["deps", "scan", "--ws", str(ws.root)]) == 0
    finish_list(ws)
    e = entry(ws, "PyYAML")
    swap = {"dep": "PyYAML", "category": "library", "strategy": "swap", "packages": [{"name": "serde_yaml",
            "version": "0.9"}], "facade": True, "surface": [{"symbol": "yaml.*", "target": "x"}], "gaps": [],
            "io": "none", "rationale": "r"}
    assert deps.validate_decision(swap, e) == []                                    # off: as before
    assert "allows no crate" in " ".join(deps.validate_decision(swap, e, std_only=True, word="crate"))
    assert "allows no crate" in " ".join(deps.validate_decision({**swap, "strategy": "rewrite"}, e, std_only=True, word="crate"))
    assert deps.validate_decision({**swap, "strategy": "rewrite", "packages": []}, e, std_only=True) == []
    assert deps.validate_decision({**swap, "strategy": "std", "packages": [], "facade": False}, e, std_only=True) == []
    plan(ws, "ROOT", {"target_module": "", "integration_files": ["Cargo.toml"], "extra_packages": ["thiserror"]})
    assert not any("std_only" in x for x in verify_plan(ws, "ROOT")["errors"])
    # A run that may use packages is not told "the standard library only" among the target's rules on clean code:
    # the agent that decides on a library read those words as a rule of its run and rewrote the library by hand.
    off = brief(ws, "deps", "dep.PyYAML")
    assert "no foreign-function calls, and every ban" in off and "the standard library only" not in off
    std_only(ws)
    assert "no foreign-function calls, the standard library only, and every ban" in brief(ws, "deps", "dep.PyYAML")
    rc = verify_plan(ws, "ROOT")          # the user's word: it fails the plan
    assert not rc["ok"] and any(x.startswith("[std_only] ") for x in rc["errors"])
    b = brief(ws, "deps", "dep.PyYAML")
    assert "| `swap` |" not in b and "| `rewrite` |" in b and "fake: std only" in b
    assert "`c-abi`: fake: core::ffi, malloc declared by hand" in b                # the export layer's way, too
    assert "No \"extra_packages\"" in brief(ws, "plan", "ROOT")
    depsmd.freeze(ws)                                                                 # no decision: fallbacks
    lock = deps.load_lock(ws)
    assert lock["std_only"] and lock["target_packages"] == {}
    assert "allows no crate at all (std_only)" in deps.deps_md(ws).read_text()


def test_std_only_fails_the_unit_that_adds_a_crate(pyws):
    from helpers.flow import plan, write

    from tak.phases.build.verify import code_advice, dep_problems, with_advice
    from tak.units.plan import Unit
    ws = pyws
    assert main(["deps", "scan", "--ws", str(ws.root)]) == 0
    finish_list(ws)
    depsmd.freeze(ws)
    plan(ws, "ROOT", {"target_module": "", "integration_files": ["Cargo.toml", "Cargo.lock"]})
    plan(ws, "Config", {"target_module": "src/config.rs", "owned_files": ["src/config.rs", "src/ffi/mod.rs"]})
    write(ws, "Cargo.toml", '[package]\nname = "t"\n[dependencies]\nlocal = { path = "local" }\n')
    write(ws, "local/Cargo.toml", '[package]\nname = "local"\n')
    write(ws, "Cargo.lock", 'version = 3\n[[package]]\nname = "t"\nversion = "0.1.0"\n'
                            '[[package]]\nname = "local"\nversion = "0.1.0"\n')
    write(ws, "src/config.rs", "pub fn load() {}\n")
    write(ws, "src/ffi/mod.rs", "use core::ffi::c_char;\nextern \"C\" { fn malloc(n: usize) -> *mut u8; }\n"
                                "// libc::free is not used\n")
    root, cfg = Unit("int.ROOT", "int", "ROOT", ["Cargo.toml", "Cargo.lock"]), \
        Unit("Config", "impl", "Config", ["src/config.rs", "src/ffi/mod.rs"])
    std_only(ws)
    assert dep_problems(ws, root) == [] and dep_problems(ws, cfg) == []                            # members only
    # each way a crate gets in: a manifest, a manifest no unit holds, the export layer's crate in code
    write(ws, "Cargo.toml", '[package]\nname = "t"\n[dependencies]\nlocal = { path = "local" }\nlibc = "0.2"\n')
    write(ws, "Cargo.lock", 'version = 3\n[[package]]\nname = "t"\nversion = "0.1.0"\n[[package]]\nname = "libc"\n'
                            'version = "0.2.170"\nsource = "registry+https://github.com/rust-lang/crates.io-index"\n')
    write(ws, "native/g/Cargo.toml", '[package]\nname = "native-g"\n[build-dependencies]\ncc = "1"\n')
    write(ws, "target/release/build/x/Cargo.toml", '[dependencies]\nserde = "1"\n')   # build output: not read
    write(ws, "src/ffi/mod.rs", "use libc::c_char;\n")
    # the user's word: an error of the unit that can change it; a lockfile's pin comes with a manifest's crate
    probs = dep_problems(ws, root)
    assert any("Cargo.toml depends on `libc`" in p for p in probs)
    assert any("native/g/Cargo.toml depends on `cc`" in p for p in probs)      # no unit holds it: ROOT does
    assert not any("serde" in p or "Cargo.lock" in p for p in probs)
    assert all(p.check == "std_only" for p in probs) and len(probs) == 2
    assert [p.check for p in dep_problems(ws, cfg)] == ["std_only"]
    assert "src/ffi/mod.rs uses crate 'libc'" in dep_problems(ws, cfg)[0]
    # a native group's crate is its own unit's (tak/boundary/native.py), not ROOT's
    from tak.boundary import native
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(native, "units", lambda w: {"native.g": {}})
        assert not any("native/g" in p for p in dep_problems(ws, root))
    assert "int.ROOT" in code_advice(ws) and "Config" in code_advice(ws)
    std_only(ws, on=False)                                                          # off: none of this is read
    assert not any("std_only" in p for p in with_advice(dep_problems, ws, root) + with_advice(dep_problems, ws, cfg))


def test_foreign_packages_outside_a_git_repo(pyws, tmp_path):
    """The delivered repo, a native group's crate folder: no git there, the build output's folder is left out."""
    d = tmp_path / "copy"
    (d / "target" / "debug").mkdir(parents=True)
    (d / "target" / "debug" / "Cargo.lock").write_text('[[package]]\nname = "x"\nsource = "git+https://e/x"\n')
    (d / "Cargo.lock").write_text('[[package]]\nname = "y"\nversion = "1.0.0"\nsource = "git+https://e/y#abc"\n')
    assert targetpkgs.foreign_packages(pyws, d) == ["Cargo.lock pins `y` 1.0.0 from git"]
    assert targetpkgs.foreign_packages(pyws, Path(tmp_path / "missing")) == []


def test_std_only_and_a_way_that_needs_a_package_fails_the_answer(ws, monkeypatch):
    """A way that needs a package fails the boundary-designer's answer in a std_only run; taken after its tries, it
    is in REPORT.md's Contracts."""
    from tak.boundary import design
    from tak.core.util import write_json
    from tak.phases.build import designreport
    from tak.profiles import cards
    real = cards.load_boundary
    monkeypatch.setattr(cards, "boundary_kinds", lambda: ["binding", "c-abi"])
    monkeypatch.setattr(cards, "load_boundary", lambda k, t="": cards.Boundary(kind=k, dir=Path("."), crates=["cxx"])
                        if k == "binding" else real(k, t))
    edges = [{"from": "the kept test suite tests/", "to": "root", "kind": "c-abi", "surface": []},
             {"from": "cli", "to": "root", "kind": "binding", "surface": []}]
    monkeypatch.setattr("tak.boundary.callers.callers", lambda w: edges)
    write_json(design.answer_path(ws), {"groups": [{"callers": ["the kept test suite tests/"], "way": "c-abi"},
                                                   {"callers": ["cli"], "way": "binding"}]})
    assert design.verify(ws)["ok"]                                                                   # off
    std_only(ws)
    r = design.verify(ws)
    assert not r["ok"] and [x for x in r["errors"] if x.startswith("[boundary.std_only] ")] == [
        ("[boundary.std_only] the kit's card of way `binding` needs ['cxx'] and this run allows none (std_only): "
         "pick a way that needs none")]
    assert designreport.contract_lines(ws) == [
        ("- boundary `root`: the kit's card of way `binding` needs ['cxx'] and this run allows none (std_only): pick "
         "a way that needs none")]
    write_json(design.answer_path(ws), {"groups": [{"callers": ["the kept test suite tests/"], "way": "c-abi"},
                                                   {"callers": ["cli"], "way": "subprocess", "needs": ["serde"]}]})
    assert [x.split("] ", 1)[0] for x in design.verify(ws)["errors"]] == ["[boundary.std_only"]
