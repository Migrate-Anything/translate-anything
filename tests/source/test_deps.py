"""Third-party dependency phase on tiny-py, with simulated agents (no LLM, fake toolchain)."""

import functools
import json
from pathlib import Path

from helpers import flow
from helpers.actions import units_of
from helpers.deps import write_list
from helpers.flow import run_job, tak

from tak.core.paths import rooted_glob
from tak.core.util import read_json, write_json
from tak.phases.common.reviews import pending_review
from tak.phases.deps import depsmd
from tak.source import deps, moduletree

nxt = functools.partial(flow.nxt, place=False, rows=False)     # `tak next`, the job of either route as it is


def decide(ws, name, **kw):
    entry = deps.packages(ws)[name]
    dec = {"dep": name, "category": "library", "strategy": "swap", "packages": [], "facade": True,
           "surface": [{"symbol": s["symbol"], "target": "x", "notes": ""} for s in entry["surface"]],
           "gaps": [], "io": "none", "env": [], "conventions": "", "slice": None, "rationale": "test", **kw}
    write_json(deps.decision_path(ws, name), dec)
    return dec


def test_a_decision_that_is_no_json_or_no_object_is_said_in_one_sentence(ws):
    """The sentence of a decision file cut short keeps its words (the decoder's own, no file name twice); a file that
    is not UTF-8, a folder in its place, and a JSON value that is no object are told the same way, where they raised."""
    p = deps.decision_path(ws, "libm")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{cut")
    assert deps.load_decision(ws, "libm") == {"_invalid": "decision is not valid JSON: Expecting property name "
                                                          "enclosed in double quotes: line 1 column 2 (char 1)"}
    p.write_bytes(b"\xff\xfe")
    assert deps.load_decision(ws, "libm")["_invalid"].startswith("decision is not valid JSON: 'utf-8' codec")
    for text in ("[1]", '"swap"', "null"):
        p.write_text(text)
        d = deps.load_decision(ws, "libm")
        assert d == {"_invalid": "decision must be a JSON object"}
        assert deps.validate_decision(d, {}) == ["decision must be a JSON object"]
    p.unlink()
    p.mkdir()
    assert deps.load_decision(ws, "libm")["_invalid"].startswith("decision is not valid JSON: ")


def _project(d: Path, crates, text="fn main() {}\n", manifest="Cargo.toml"):
    """A whole small project, as a dep-resolver writes it (tak fills no template): a build file
    naming the crates, and a program."""
    (d / "src").mkdir(parents=True, exist_ok=True)
    (d / manifest).write_text('[package]\nname = "s"\nversion = "0.0.0"\n\n[dependencies]\n'
                              + "".join(f'{c["name"]} = "{c["version"]}"\n' for c in crates))
    (d / "src" / "main.rs").write_text(text)


def spike(ws, name, text="fn main() {}\n"):
    _project(deps.spike_dir(ws, name), deps.chosen(deps.load_decision(ws, name) or {}), text)


def combined(ws):
    """The dep-architect's spike of every chosen crate together."""
    crates, _ = deps.merged_packages(deps.all_decisions(ws))
    _project(deps.deps_dir(ws) / "spikes" / "_combined", list(crates.values()))


def probe(ws, name, fname, code):
    p = deps.probes_dir(ws, name) / fname
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(code)


def listed(ws):
    """scan, then the full list as the draft answers it, checked and written (what the phase does after the
    dep-lister)."""
    assert tak("deps", "scan", "--ws", str(ws.root)) == 0
    write_list(ws)
    assert deps.verify_list(ws)["ok"]
    return deps.finalize(ws)


def to_resolvers(ws):
    """scan -> the dep-lister -> env -> first resolver workflow."""
    root = str(ws.root)
    a = nxt(ws)
    assert ws.state["phase"] == "deps" and "deps scan" in a["cmd"]
    assert tak("deps", "scan", "--ws", root) == 0
    a = nxt(ws)
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [("list", "dep-lister")]
    assert "tak verify deps list" in "\n".join(main_brief(ws, "list"))
    write_list(ws)
    assert tak("verify", "deps", "list", "--ws", root) == 0
    a = nxt(ws)
    assert "deps env" in a["cmd"]
    assert tak("deps", "env", "--ws", root) == 0
    return nxt(ws)


def resolve_all(ws, skip=()):
    if "PyYAML" not in skip:
        decide(ws, "PyYAML", packages=[{"name": "serde_yaml", "version": "0.9"}],
               gaps=["key order: dump sorts keys"])
        spike(ws, "PyYAML")
        probe(ws, "PyYAML", "dump.py", "import json\nprint(json.dumps({'b': 1, 'a': [1, 2]}, sort_keys=True))\n")
    if "click" not in skip:
        decide(ws, "click", category="framework", packages=[{"name": "clap", "version": "4", "features": ["derive"]}],
               facade=False, conventions="CLI: one clap derive struct per command; same flags and help text.")
        spike(ws, "click")
    combined(ws)


def consolidate(ws):
    (deps.deps_dir(ws) / "CONVENTIONS.md").write_text("# Conventions\n\n## click\nclap derive.\n\n## Errors\nthiserror.\n")


# ---------------------------------------------------------------- scan
def test_scan_inventory(pyws):
    assert tak("deps", "scan", "--ws", str(pyws.root)) == 0
    inv = deps.draft(pyws)
    pk = {p["name"]: p for p in inv["packages"]}
    assert set(pk) == {"PyYAML", "click", "pytest", "black"}
    assert "os" in inv["stdlib"] and "tinypy" in inv["local"]
    assert {s["symbol"] for s in pk["PyYAML"]["surface"]} == {"yaml.safe_load", "yaml.dump"}
    assert pk["PyYAML"]["imports"] == ["yaml"] and pk["PyYAML"]["files"] == ["tinypy/config.py"]
    assert {s["symbol"] for s in pk["click"]["surface"]} == {"click.command", "click.argument", "click.option", "click.echo"}
    assert pk["pytest"]["test_only"] and pk["pytest"]["dev"] and not pk["PyYAML"]["test_only"]
    assert not pk["black"]["imported"] and pk["black"]["n_sites"] == 0
    assert {n: p["draft_action"] for n, p in pk.items()} == {"PyYAML": "resolve", "click": "resolve",
                                                             "pytest": "drop", "black": "drop"}


# ---------------------------------------------------------------- full phase, review mode
def test_deps_flow_review(pyws):
    ws, root = pyws, str(pyws.root)
    a = to_resolvers(ws)
    assert a["action"] == "workflow"
    assert sorted(u["id"] for u in units_of(a)) == ["dep.PyYAML", "dep.click"]      # pytest, black: dropped at listing
    assert all(u["agent"] == "dep-resolver" for u in units_of(a))
    for n in ("pytest", "black"):
        d = deps.load_decision(ws, n)
        assert d["by"] == "dep-lister" and "auto" not in d and ws.is_done("deps", f"dep.{n}")
        assert d["rationale"] == "dep-lister: the fake lister answers as the draft does"
    brief = "\n".join(main_brief(ws, "dep.PyYAML"))
    assert "yaml.safe_load" in brief and "tak verify dep PyYAML" in brief

    resolve_all(ws)
    spike(ws, "PyYAML", "fn main() { COMPILE_ERROR }\n")           # first spike is broken
    probe(ws, "click", "flaky.py", "import random\nprint(random.random())\n")
    a = nxt(ws)                                                     # agents "forgot" to verify
    assert "settle deps dep." in a["cmd"] and run_job(a) == 0       # one job, each package's check in it
    r = ws.receipt("deps", "dep.PyYAML")
    assert not r["ok"] and any("spike does not compile" in e for e in r["errors"])
    r = ws.receipt("deps", "dep.click")
    assert not r["ok"] and any("not deterministic" in e for e in r["errors"])

    a = nxt(ws)                                                     # retry the two failures
    assert sorted(u["id"] for u in units_of(a)) == ["dep.PyYAML", "dep.click"]
    spike(ws, "PyYAML")
    (deps.probes_dir(ws, "click") / "flaky.py").unlink()
    assert tak("verify", "dep", "PyYAML", "--ws", root) == 0
    assert tak("verify", "dep", "click", "--ws", root) == 0
    rec = read_json(deps.recorded_path(ws, "PyYAML"))
    assert rec["probes"]["dump.py"]["stdout"].strip() == '{"a": [1, 2], "b": 1}'

    a = nxt(ws)
    assert [u["id"] for u in units_of(a)] == ["consolidate"] and units_of(a)[0]["agent"] == "dep-architect"
    assert tak("verify", "deps", "consolidate", "--ws", root) == 0   # no CONVENTIONS.md yet: advice
    assert [x["check"] for x in ws.receipt("deps", "consolidate")["lint"]] == ["deps.conventions"]
    consolidate(ws)
    assert tak("verify", "deps", "consolidate", "--ws", root) == 0
    assert not ws.receipt("deps", "consolidate").get("lint")

    a = nxt(ws)                                                     # review stop
    assert a["action"] == "review" and a["file"].endswith("DEPS.md") and "tak deps approve" in a["approve"]
    assert a["kind"] == "deps" and "third-party packages" in a["summary"] and "verify dep" in a["verify"]
    ws._state = None
    assert pending_review(ws) == "deps"
    assert "DRAFT" in Path(a["file"]).read_text()
    assert nxt(ws)["action"] == "review"                            # stays stopped until approved
    # the human changes a decision: approve re-verifies it and refuses a broken one
    # a surface that leaves out names of the scan's inventory: the resolver's call, no advice
    decide(ws, "PyYAML", packages=[{"name": "serde_yaml", "version": "0.9"}], surface=[],
           gaps=["key order: dump sorts keys"])
    assert tak("verify", "dep", "PyYAML", "--ws", root) == 0
    assert not ws.receipt("deps", deps.uid("PyYAML")).get("lint")
    decide(ws, "PyYAML", packages=[{"name": "serde_yaml"}])            # a package with no version: unreadable
    assert tak("deps", "approve", "--ws", root) == 1
    assert not deps.lock_path(ws).exists()
    decide(ws, "PyYAML", packages=[{"name": "serde_yaml", "version": "0.9"}], gaps=["key order: dump sorts keys"])
    assert tak("deps", "approve", "--ws", root) == 0

    lock = read_json(deps.lock_path(ws))
    assert lock["packages"]["PyYAML"]["facade_node"] == "deps.PyYAML"
    assert lock["packages"]["click"]["facade_node"] is None
    assert lock["facade_packages"] == {"serde_yaml": ["deps.PyYAML"]}
    assert set(lock["target_packages"]) == {"serde_yaml", "clap"}
    md = deps.deps_md(ws).read_text()
    assert "DRAFT" not in md and "clap derive" in md and "serde_yaml" in md
    assert "yaml.safe_load" in deps.spec_md(ws, "PyYAML").read_text()
    # What every unit reads holds what a unit acts on: a gap of a package behind a facade is in the facade's spec
    # (its writer handles it), not repeated in DEPS.md; one of a package the code calls freely stays there.
    assert "key order: dump sorts keys" in deps.spec_md(ws, "PyYAML").read_text()
    assert "key order" not in md and "(each lists the behaviour gaps its facade handles: 1 in all)" in md
    free = {**lock, "packages": {**lock["packages"], "click": {**lock["packages"]["click"], "gaps": ["exit code 2"]}}}
    assert "## Behaviour gaps to handle\n\n- **click**: exit code 2" in depsmd.render(ws, free, draft=False)

    # plan sees the facade subtree, with an edge from the module that imports yaml
    a = nxt(ws)
    assert ws.state["phase"] == "plan" and [u["id"] for u in units_of(a)] == ["ROOT"]
    tree = moduletree.tree(ws)
    assert "deps" in tree.nodes["ROOT"].children and tree.nodes["deps"].children == ["deps.PyYAML"]
    assert tree.nodes["deps.PyYAML"].level == 2 and tree.doc_path("deps.PyYAML") == deps.spec_md(ws, "PyYAML")
    assert "deps.PyYAML" in tree.module_edges()["Config"]
    assert "deps.PyYAML" not in tree.module_edges()["CLI"]
    assert "Dependency decisions of this run" in "\n".join(main_brief(ws, "ROOT", phase="plan"))


def main_brief(ws, uid, phase="deps"):
    from tak.phases.table import brief
    return [brief(ws, phase, uid)]


# ---------------------------------------------------------------- yolo + fallback
def test_deps_yolo_and_fallback(pyws):
    ws, root = pyws, str(pyws.root)
    st = read_json(ws.state_path)
    st["config"]["yolo"] = True
    write_json(ws.state_path, st)
    a = to_resolvers(ws)
    resolve_all(ws, skip=("click",))                                # click's resolver never delivers
    for attempt in range(2):                                        # max_attempts=2
        a = nxt(ws)
        assert "settle deps dep." in a["cmd"] and run_job(a) == 0
        assert not ws.receipt("deps", "dep.click")["ok"]
        a = nxt(ws)
        if attempt == 0:
            assert [u["id"] for u in units_of(a)] == ["dep.click"]
    assert [u["id"] for u in units_of(a)] == ["consolidate"]
    fb = deps.load_decision(ws, "click")
    assert fb["fallback"] and fb["strategy"] == "rewrite" and fb["facade"]
    consolidate(ws)
    assert tak("verify", "deps", "consolidate", "--ws", root) == 0
    a = nxt(ws)                                                     # yolo: no review stop
    assert ws.state["phase"] == "plan" and a["action"] == "workflow"
    lock = read_json(deps.lock_path(ws))
    assert lock["packages"]["click"]["fallback"] and lock["mode"] == "yolo"
    md = deps.deps_md(ws).read_text()
    # the dropped packages are a line in what every unit reads, and whole (each with its reason) in DROPPED.md
    assert "FALLBACK" in md and "Dropped at listing (2" in md and "- **black**" not in md
    assert str(deps.dropped_md(ws)) in md and "- **black**: the fake lister" in deps.dropped_md(ws).read_text()
    assert any("dep.click" in n["msg"] and "falls back to a hand rewrite" in n["msg"] for n in ws.state["notes"])


def test_fallback_decisions(pyws):
    listed(pyws)
    dec = deps.write_fallback(pyws, "PyYAML")
    assert dec["strategy"] == "rewrite" and dec["facade"] and len(dec["surface"]) == 2
    assert deps.validate_decision(dec, deps.packages(pyws)["PyYAML"]) == []
    dec = deps.write_fallback(pyws, "black")                        # not imported -> dropped, not rewritten
    assert dec["strategy"] == "drop" and not dec["facade"]


# ---------------------------------------------------------------- decision checks
def test_validate_decision_rules(pyws):
    listed(pyws)
    e = deps.packages(pyws)["PyYAML"]
    base = {"dep": "PyYAML", "category": "library", "strategy": "swap", "packages": [{"name": "serde_yaml", "version": "0.9"}],
            "facade": True, "surface": [{"symbol": "yaml.*", "target": "serde_yaml"}], "gaps": [], "io": "none",
            "rationale": "r"}
    assert deps.validate_decision(base, e) == []
    errs = lambda **kw: " ".join(deps.validate_decision({**base, **kw}, e, word="crate"))
    # the inventory's names are a draft: a name left out of the surface is no error of the decision
    assert errs(surface=[{"symbol": "yaml.dump", "target": "t"}]) == ""
    # what the steps after read (the lock, DEPS.md, the specs, the vendored slice): errors
    assert "version string" in errs(packages=[{"name": "serde_yaml"}])
    assert "true or false" in errs(facade="yes")
    assert "slice" in errs(strategy="translate")
    assert "std_only" in " ".join(deps.validate_decision(base, e, std_only=True))
    # how it is written is the brief's to ask, not an error
    for kw in [{"packages": []}, {"facade": False}, {"strategy": "drop"}, {"io": "llm"},
               {"category": "framework", "facade": False}, {"rationale": ""}]:
        assert errs(**kw) == "", kw


def _target(monkeypatch, ws, **kw):
    """The run's target profile with `kw` changed (a target with no spike_template, a recipe with no build)."""
    import dataclasses
    real = type(ws).profile

    def prof(self):
        p = real.fget(self)
        return dataclasses.replace(p, target=dataclasses.replace(p.target, **kw))
    monkeypatch.setattr(type(ws), "profile", property(prof))


def test_the_agent_writes_the_whole_spike_and_tak_builds_it_as_it_is(pyws, monkeypatch):
    """Build the dependency resolver's complete spike project with recipe commands; expose templates only as hints."""
    listed(pyws)
    root = str(pyws.root)
    decide(pyws, "click", category="framework", packages=[{"name": "clap", "version": "4"}], facade=False,
           conventions="one clap derive struct per command")
    brief = "\n".join(main_brief(pyws, "dep.click"))
    assert "Write the whole small project there" in brief and "deps.spike_template" in brief
    assert tak("verify", "dep", "click", "--ws", root) == 1         # nothing written: the agent is told to
    r = pyws.receipt("deps", "dep.click")
    assert any("write the spike project in" in e for e in r["errors"]), r
    d = deps.spike_dir(pyws, "click")
    _project(d, [{"name": "clap", "version": "4"}], "fn main() { COMPILE_ERROR }\n")
    assert tak("verify", "dep", "click", "--ws", root) == 1         # really built: the error is seen
    assert any("spike does not compile" in e for e in pyws.receipt("deps", "dep.click")["errors"])
    (d / "src" / "main.rs").write_text("fn main() {}\n")
    assert tak("verify", "dep", "click", "--ws", root) == 0
    sp = pyws.receipt("deps", "dep.click")["spike"]
    built = Path(sp["dir"])
    assert sp["ok"] and (built / "Cargo.toml").is_file() and (built / "src" / "main.rs").is_file()
    assert "COMPILE_ERROR" not in (built / "src" / "main.rs").read_text()        # copied again for each try


def test_a_build_file_of_another_name_is_built(pyws, monkeypatch):
    """The agent's build file need not have the name the profile gives (Kotlin with Maven, not Gradle): tak builds
    the folder with the recipe's command; the recipe's `packages` reads the files it names."""
    listed(pyws)
    _target(monkeypatch, pyws, manifest="Cargo.toml",
            packages={**pyws.profile.target.packages, "files": ["build.other", "Cargo.lock"],
                      "cmd": pyws.profile.target.packages["cmd"] + " --manifest build.other"})
    decide(pyws, "click", category="framework", packages=[{"name": "clap", "version": "4"}], facade=False,
           conventions="one clap derive struct per command")
    _project(deps.spike_dir(pyws, "click"), [{"name": "clap", "version": "4"}], manifest="build.other")
    r = deps.verify_dep(pyws, "click")
    assert r["ok"] and not (Path(r["spike"]["dir"]) / "Cargo.toml").exists(), r


def test_the_recipes_fetch_runs_before_the_build_and_no_other(pyws, monkeypatch, tmp_path):
    """tak runs only the recipe's commands on a spike: no `fetch`, no command to fetch packages runs (the profile's
    `npm install` once ran before every JS and TS spike, and a recipe with pnpm could not change it); with one, it
    runs in the spike's folder first, and when it fails the error says so apart from the build's."""
    listed(pyws)
    decide(pyws, "click", category="framework", packages=[{"name": "clap", "version": "4"}], facade=False,
           conventions="one clap derive struct per command")
    spike(pyws, "click")
    log = tmp_path / "fetched"
    _target(monkeypatch, pyws, spike_install="")
    r = deps.verify_dep(pyws, "click")
    assert r["ok"] and not log.exists()
    _target(monkeypatch, pyws, spike_install=f"pwd > {log}", spike_env={"WHERE": "{deps}/x"})
    r = deps.verify_dep(pyws, "click")
    assert r["ok"] and log.read_text().strip() == r["spike"]["dir"]
    _target(monkeypatch, pyws, spike_install="echo no network >&2; exit 3")
    r = deps.verify_dep(pyws, "click")
    assert not r["ok"] and r["errors"][0].startswith("fetch failed") and "no network" in r["errors"][0], r
    assert not any("does not compile" in e for e in r["errors"])
    from tak.core import logs
    assert logs.find(pyws, r["spike"]["log"])                        # a log a report can cite (`tak recipe wrong`)


def test_a_spike_that_names_another_package_or_version_goes_back(pyws, monkeypatch):
    """The template once made sure the spike named the chosen packages; now the recipe's `packages` on the spike
    does: a chosen package missing, or named at another version (where the reader gives one), goes back to the
    agent. With no `packages` command it is not measured, never passed."""
    from tak.run import trust
    listed(pyws)
    decide(pyws, "click", category="framework", packages=[{"name": "clap", "version": "4"}], facade=False,
           conventions="one clap derive struct per command")
    d = deps.spike_dir(pyws, "click")
    _project(d, [{"name": "structopt", "version": "0.3"}])
    r = deps.verify_dep(pyws, "click")
    assert not r["ok"] and any("does not name the chosen crate `clap`" in e for e in r["errors"]), r
    _project(d, [{"name": "clap", "version": "4"}])
    (d / "Cargo.lock").write_text('[[package]]\nname = "clap"\nversion = "3.2.25"\n'
                                  'source = "registry+https://github.com/rust-lang/crates.io-index"\n')
    r = deps.verify_dep(pyws, "click")
    assert not r["ok"] and any("at 3.2.25; the decision chose 4" in e for e in r["errors"]), r
    (d / "Cargo.lock").write_text('[[package]]\nname = "clap"\nversion = "4.5.1"\n'
                                  'source = "registry+https://github.com/rust-lang/crates.io-index"\n')
    assert deps.verify_dep(pyws, "click")["ok"]
    _target(monkeypatch, pyws, packages={})
    r = deps.verify_dep(pyws, "click")
    assert r["ok"] and any("not measured" in w for w in r["warnings"])
    assert any(x["kind"] == "deps.spike_packages_not_measured" for x in trust.lines(pyws))


def test_a_version_a_range_mark_allows_is_not_another_version():
    """A mark before a version says a range (`^1.2.0`, `~> 1.2`, `~=1.4`, `>=1.0`): what it allows differs by
    package system, so only what every system agrees on is compared. `^` and `~` keep the first part; `<`, `>`
    and `!` are not compared; a part `x` or `*` stands for any. Never a complaint about a version the mark allows."""
    from tak.source.depspike import _same_version as same
    for listed, chosen in (("1.3.0", "~> 1.2"), ("~> 1.2", "1.3.0"), ("1.9.0", "^1.2.0"), ("^1.2.0", "1.9.0"),
                           ("1.2.9", "~1.2.3"), ("1.5.0", "1.x"), ("1.5.0", "1.*"), ("1.4.2", "~=1.4"),
                           ("0.9.0", "^0.2.3")):
        assert same(listed, chosen) is True, (listed, chosen)
    for listed, chosen in (("2.5", ">=1.0"), ("1.5", "<2"), ("1.5", ">=1.0,<2"), ("2.0", "!=1.5"), ("1.0", "*"),
                           ("1.0", "main")):
        assert same(listed, chosen) is None, (listed, chosen)
    for listed, chosen in (("3.2.25", "^4"), ("4.0.1", "~> 3.2"), ("2.0.0", "~1.2"), ("2.1", "1.x"),
                           ("3.2.25", "4"), ("1.2.4", "=1.2.3")):
        assert same(listed, chosen) is False, (listed, chosen)
    assert same("1.0.217", "1") and same("v1.2.3", "1.2.3") and same("1.2.5", "1.2")       # plain ones, as before


def test_a_spike_at_a_version_the_decisions_mark_allows_passes(pyws):
    """The decision chose `^4.1.0`; the spike's lockfile holds 4.5.1, which the mark allows: no complaint (it went
    back to the agent as "another version"). 3.2.25 is still another."""
    listed(pyws)
    decide(pyws, "click", category="framework", packages=[{"name": "clap", "version": "^4.1.0"}], facade=False,
           conventions="one clap derive struct per command")
    d = deps.spike_dir(pyws, "click")
    _project(d, [{"name": "clap", "version": "4.1"}])
    lock = '[[package]]\nname = "clap"\nversion = "{v}"\nsource = "registry+https://github.com/rust-lang/crates.io-index"\n'
    (d / "Cargo.lock").write_text(lock.format(v="4.5.1"))
    r = deps.verify_dep(pyws, "click")
    assert r["ok"], r
    (d / "Cargo.lock").write_text(lock.format(v="3.2.25"))
    r = deps.verify_dep(pyws, "click")
    assert not r["ok"] and any("at 3.2.25; the decision chose ^4.1.0" in e for e in r["errors"]), r


def test_a_spike_with_no_build_command_is_not_run_never_passed(pyws, monkeypatch):
    from tak.run import trust
    listed(pyws)
    _target(monkeypatch, pyws, check="")
    decide(pyws, "click", category="framework", packages=[{"name": "clap", "version": "4"}], facade=False,
           conventions="one clap derive struct per command")
    spike(pyws, "click")
    r = deps.verify_dep(pyws, "click")
    assert r["ok"] and r["spike"].get("not_run") and not r["spike"].get("skipped"), r
    assert [x["unit"] for x in trust.lines(pyws) if x.get("not_run")] == ["dep.click"]


# ---------------------------------------------------------------- verify rules after freeze


def frozen(ws):
    root = str(ws.root)
    to_resolvers(ws)
    resolve_all(ws)
    for n in ("PyYAML", "click"):
        assert tak("verify", "dep", n, "--ws", root) == 0
    consolidate(ws)
    assert tak("verify", "deps", "consolidate", "--ws", root) == 0
    assert tak("deps", "approve", "--ws", root) == 0


def test_verify_dependency_rules(pyws):
    from helpers.flow import plan, write

    from tak.phases.build.verify import dep_problems
    from tak.units.plan import build_units
    ws = pyws
    frozen(ws)
    plan(ws, "ROOT", {"target_module": "", "integration_files": ["Cargo.toml"], "extra_packages": ["thiserror"]})
    plan(ws, "Config", {"target_module": "src/config.rs", "owned_files": ["src/config.rs"]})
    plan(ws, "deps", {"target_module": "src/compat", "integration_files": ["src/compat/mod.rs"]}, contract=False)
    plan(ws, "deps.PyYAML", {"target_module": "src/compat/yaml.rs", "owned_files": ["src/compat/yaml.rs"]})
    for n in ("ROOT", "Config", "deps", "deps.PyYAML"):
        assert tak("verify", "plan", n, "--ws", str(ws.root)) == 0, ws.receipt("plan", n)
    write(ws, "Cargo.toml", '[package]\nname = "t"\n[dependencies]\nserde_yaml = "0.9"\nclap = { version = "4" }\n'
                            'thiserror = "1"\nreqwest = "0.12"\nlocal = { path = "local" }\n')
    write(ws, "src/config.rs", "pub fn load() { let v: u8 = serde_yaml::from_str(\"1\").unwrap(); }\n")
    write(ws, "src/compat/yaml.rs", "pub fn parse(s: &str) { let _ = serde_yaml::from_str::<u8>(s); }\n")
    units = {u.id: u for u in build_units(ws, moduletree.tree(ws))}

    def problems(uid):
        return dep_problems(ws, units[uid])
    r = problems("int.ROOT")
    assert any("reqwest" in e for e in r) and not any("thiserror" in e or "local" in e for e in r)
    r = problems("Config")
    assert any("uses crate 'serde_yaml' directly" in e for e in r)
    r = problems("deps.PyYAML")
    assert not any("serde_yaml" in e for e in r)
    b = main_brief(ws, "deps.PyYAML", phase="plan")[0]
    assert "dependency FACADE" in b and "recorded.json" in b
    # probe tests: one unit per facade with recorded probes, failures routed back to the facade
    from tak.testing.translated import testunits
    from tak.units.route import Router
    inv = testunits.inventory(ws)
    t = next(u for u in inv["units"] if u["id"] == "t.deps.PyYAML")
    assert t["est_cases"] == 1 and t["candidates"][0]["unit"] == "deps.PyYAML" and t["test_name"] == "deps_pyyaml"
    assert Router(ws, moduletree.tree(ws)).rank("anything", key="test:calc/deps_pyyaml$dump_sorted")[0]["unit"] == "deps.PyYAML"
    b = main_brief(ws, "t.deps.PyYAML", phase="tests")[0]
    assert "dump.py" in b and "deps_pyyaml" in b


# ---------------------------------------------------------------- consolidate, slices, stubs
def test_consolidate_catches_version_clash(pyws):
    ws, root = pyws, str(pyws.root)
    to_resolvers(ws)
    resolve_all(ws)
    decide(ws, "pytest", strategy="drop", facade=False, packages=[{"name": "clap", "version": "3"}])
    spike(ws, "pytest")
    for n in ("PyYAML", "click"):
        assert tak("verify", "dep", n, "--ws", root) == 0
    consolidate(ws)
    r = deps.verify_consolidate(ws)
    assert not r["ok"] and any("clap" in e and "different version" in e for e in r["errors"])
    decide(ws, "pytest", strategy="drop", facade=False)
    assert not deps.verify_consolidate(ws)["ok"]                     # changed decision must be re-verified
    assert tak("verify", "dep", "pytest", "--ws", root) == 0
    r = deps.verify_consolidate(ws)
    assert r["ok"] and r["spike"]["ok"]
    assert (deps.deps_dir(ws) / "build" / "combined" / "Cargo.toml").read_text().count("clap") == 1


def test_translate_slice_is_vendored(pyws, tmp_path):
    ws, root = pyws, str(pyws.root)
    to_resolvers(ws)
    site = tmp_path / "site"
    (site / "yaml").mkdir(parents=True)
    (site / "yaml" / "dumper.py").write_text("x = 1\n" * 4000)
    env = deps.env_info(ws)
    write_json(deps.deps_dir(ws) / "env.json", {**env, "site_packages": str(site)})
    resolve_all(ws)
    decide(ws, "PyYAML", strategy="translate", slice={"files": ["yaml/missing.py"], "symbols": ["dump"]})
    probe(ws, "PyYAML", "dump.py", "print('ok')\n")
    r = deps.verify_dep(ws, "PyYAML")
    assert not r["ok"] and "slice files not found" in r["errors"][0]
    decide(ws, "PyYAML", strategy="translate", slice={"files": ["yaml/dumper.py"], "symbols": ["dump"]})
    for n in ("PyYAML", "click"):
        assert tak("verify", "dep", n, "--ws", root) == 0
    consolidate(ws)
    assert tak("deps", "approve", "--ws", root) == 0
    assert (deps.vendor_dir(ws, "PyYAML") / "yaml" / "dumper.py").exists()
    tree = moduletree.tree(ws)
    assert tree.token_estimate("deps.PyYAML") == 24000 // 4
    assert "dumper.py" in main_brief(ws, "deps.PyYAML", phase="plan")[0]


def test_stub_server_replays(tmp_path):
    import urllib.request

    from tak.testing.stub import StubServer
    d = tmp_path / "stubs"
    d.mkdir()
    write_json(d / "chat.json", [{"method": "POST", "path": "/v1/chat", "body": {"answer": 42}},
                                 {"method": "GET", "path": "/health", "body": "fine", "status": 201}])
    with StubServer(d) as s:
        base = f"http://127.0.0.1:{s.port}"
        r = urllib.request.urlopen(urllib.request.Request(base + "/v1/chat?x=1", data=b'{"q": 1}', method="POST"))
        assert json.loads(r.read()) == {"answer": 42}
        r = urllib.request.urlopen(base + "/health")
        assert r.status == 201 and r.read() == b"fine"
        try:
            urllib.request.urlopen(base + "/nope")
            raise AssertionError("expected 404")
        except urllib.error.HTTPError as e:
            assert e.code == 404 and "GET /health" in e.read().decode()


def test_difftest_uses_stub_server(ws, tmp_path):
    """Both sides get the stub's URL in their env and see the same canned answer."""
    import stat
    import sys

    from tak.testing.diff import difftest
    dt = difftest.dt_dir(ws)
    prog = ("#!" + sys.executable + "\nimport os, urllib.request\n"
            "print(urllib.request.urlopen(os.environ['API_URL'] + '/v').read().decode())\n")
    for p in (ws.source / "client.py", ws.target / "client.py"):
        p.write_text(prog)
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
    write_json(dt / "config.json", {"programs": {"c": {"source": "client.py", "target": "client.py"}},
                                    "stub_server": {"env": {"API_URL": "http://127.0.0.1:{port}"}}})
    write_json(dt / "stubs" / "v.json", {"method": "GET", "path": "/v", "body": "v1.2"})
    write_json(dt / "cases" / "one.json", {"id": "one", "args": []})
    r = difftest.run_cases(ws, 0)
    assert r["total"] == 1 and r["matched"] == 1, r


def test_guard_protects_deps(pyws, monkeypatch):
    import subprocess
    import sys

    from conftest import ROOT
    guard = ROOT / "hooks" / "guard.py"

    def denied(rel):
        data = json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(pyws.tak / rel)}})
        r = subprocess.run([sys.executable, str(guard)], input=data, capture_output=True, text=True, check=False)
        return "deny" in r.stdout
    assert not denied("deps/decisions/PyYAML.json") and not denied("deps/probes/PyYAML/a.py")
    assert denied("deps/probes/PyYAML/recorded.json") and denied("deps/inventory.json") and denied("deps/draft.json") and denied("deps/DEPS.md")
    pyws.set_phase("plan")
    assert denied("deps/decisions/PyYAML.json") and denied("deps/CONVENTIONS.md")


# ---------------------------------------------------------------- the scanners know no language: the profile says
def _syntax(lang: str) -> dict:
    """The kit's parser of a language (tak/core/syntax.py), as a profile side holds it."""
    from conftest import ROOT
    return {"grammar": {"js": "javascript"}.get(lang, lang), "dir": str(ROOT / "profiles" / "langs" / lang)}


def test_regex_scanner_reads_the_profile(tmp_path):
    """JS-like facts: local and standard-library imports, scoped package names, declared and dev packages."""
    from tak.profiles.pairs import Side
    from tak.source.depscan import build_inventory
    (tmp_path / "package.json").write_text(json.dumps({
        "name": "@me/app", "dependencies": {"@scope/lib": "1", "left-pad": "1"}, "devDependencies": {"tap": "1"}}))
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.js").write_text(
        "import x from '@scope/lib/sub';\nimport y from './b.js';\nconst fs = require('node:fs');\n"
        "const p = require('path');\nimport '@me/app/util';\nimport z from 'other/deep';\n")
    (tmp_path / "test").mkdir()
    (tmp_path / "test" / "a.test.js").write_text("const t = require('tap')\n")
    side = Side(lang="js", exts=[".js"], tests=["test/**"], import_scanner="syntax", syntax=_syntax("js"),
                import_local="^[./]",
                local_names_from=[{"file": "package.json", "regex": r'"name"\s*:\s*"([^"]+)"'}],
                stdlib=["path"], stdlib_regex="^node:", package_regex=r"^(@[^/]+/[^/]+|[^/]+)",
                manifest_deps=[{"glob": "package.json", "json_keys": {"dependencies": False, "devDependencies": True}}])
    inv = build_inventory(tmp_path, side, "now")
    pk = {p["name"]: p for p in inv["packages"]}
    assert set(pk) == {"@scope/lib", "other", "tap", "left-pad"}
    assert pk["@scope/lib"]["imports"] == ["@scope/lib/sub"] and pk["@scope/lib"]["declared_in"] == ["package.json"]
    assert pk["tap"]["dev"] and pk["tap"]["test_only"] and not pk["@scope/lib"]["dev"]
    assert not pk["left-pad"]["imported"] and pk["other"]["declared_in"] == []
    assert {"./b.js", "@me/app/util"} <= set(inv["local"]) and set(inv["stdlib"]) == {"node", "path"}


def test_regex_scanner_go_like_paths(tmp_path):
    """Go-like facts: the module's own path is local, no dot in the first part is the standard library,
    a package is the longest declared module the import starts with."""
    from tak.profiles.pairs import Side
    from tak.source.depscan import build_inventory
    (tmp_path / "go.mod").write_text("module github.com/me/proj\n\ngo 1.21\n\nrequire (\n"
                                     "\tgithub.com/tidwall/match v1.1.1\n\tgithub.com/tidwall/pretty v1.2.0 // indirect\n)\n")
    (tmp_path / "a.go").write_text('package a\n\nimport (\n\t"fmt"\n\t"net/http"\n\tm "github.com/tidwall/match/sub"\n'
                                   '\t"github.com/me/proj/internal/x"\n\t"golang.org/x/text/unicode"\n)\n')
    side = Side(lang="go", exts=[".go"], import_scanner="syntax", syntax=_syntax("go"),
                local_names_from=[{"file": "go.mod", "regex": r"(?m)^module\s+(\S+)"}],
                stdlib_regex=r"^[^./]+(/|$)", package_regex=r"^([^/]+/[^/]+/[^/]+|[^/]+)",
                manifest_deps=[{"glob": "go.mod", "regex": r"(?m)^\s*(?:require\s+)?([^\s/]+\.[^\s/]+/\S+)\s+v\S+\s*$"}])
    inv = build_inventory(tmp_path, side, "now")
    assert {p["name"] for p in inv["packages"]} == {"github.com/tidwall/match", "golang.org/x/text"}
    assert inv["local"] == ["github.com/me/proj/internal/x"] and inv["stdlib"] == ["fmt", "net"]


def test_c_include_with_profile_stdlib(tmp_path):
    """C++ standard headers come from the profile; a header any repo file provides is local."""
    from tak.profiles.pairs import Side
    from tak.source.depscan import build_inventory
    (tmp_path / "a.cpp").write_text("#include <vector>\n#include <cstdio>\n#include <boost/asio.hpp>\n"
                                    "#include <tables.inc>\n#include \"a.hpp\"\n")
    (tmp_path / "tables.inc").write_text("1, 2\n")
    side = Side(lang="cpp", exts=[".cpp", ".hpp"], import_scanner="c_include", stdlib=["vector", "cstdio"],
                syntax=_syntax("cpp"))
    inv = build_inventory(tmp_path, side, "now")
    assert [p["name"] for p in inv["packages"]] == ["boost"]
    assert inv["stdlib"] == ["cstdio", "vector"] and inv["local"] == ["a.hpp", "tables.inc"]
    # a library a build file links or finds is no package of the draft (0 real packages, 43
    # names the dep-lister turned down, over the past runs); the dep-lister reads the build files itself
    (tmp_path / "Makefile").write_text("LDLIBS = -lfoo -lz\n")
    (tmp_path / "CMakeLists.txt").write_text("find_package(Threads)\nfind_package(ZLIB)\n")
    inv = build_inventory(tmp_path, side, "now")
    assert [(p["name"], p["declared_in"]) for p in inv["packages"]] == [("boost", [])]


# ---------------------------------------------------------------- the list out of tries
def _list_out_of_tries(ws, write):
    root = str(ws.root)
    nxt(ws)
    assert tak("deps", "scan", "--ws", root) == 0
    a = nxt(ws)
    assert [u["id"] for u in units_of(a)] == ["list"]
    write(ws)
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt("deps", deps.LIST_UID)
    assert tak("verify", "deps", "list", "--ws", root) == 1
    return nxt(ws)


def test_a_list_out_of_tries_that_finalize_reads_is_taken(pyws):
    """Accept a readable dependency list after retries and retain validation findings as advice."""
    from tak.run import trust
    a = _list_out_of_tries(pyws, lambda ws: write_list(ws, {"PyYAML": {"action": "drop", "at": ["tinypy/config.py:99"],
                                                                       "why": "the target reads its settings another "
                                                                              "way"}}))
    assert a["action"] != "stop" and "deps env" in a.get("cmd", ""), a
    assert pyws.receipt_state("deps", deps.LIST_UID) == "warned"
    acts = {p["name"]: p["action"] for p in read_json(deps.inventory_path(pyws))["packages"]}
    assert acts["PyYAML"] == "drop"
    [line] = [x for x in trust.lines(pyws) if x["action"] == "accepted"]
    assert "deps.list" in line["checks"]


def test_a_list_finalize_cannot_read_is_replaced_by_the_draft(pyws):
    from tak.run import trust
    a = _list_out_of_tries(pyws, lambda ws: write_json(deps.list_path(ws), {"packages": ["PyYAML", "click"]}))
    assert a["action"] != "stop" and "deps env" in a.get("cmd", ""), a
    assert pyws.receipt("deps", deps.LIST_UID)["settled"]["how"] == "draft"
    acts = {p["name"]: p["action"] for p in read_json(deps.inventory_path(pyws))["packages"]}
    assert acts == {"PyYAML": "resolve", "click": "resolve", "pytest": "drop", "black": "drop"}
    assert [x["action"] for x in trust.lines(pyws)] == ["draft"]


# ---------------------------------------------------------------- which files the scan reads
def _git(root, *args):
    import subprocess
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def _py_side():
    from tak.profiles.pairs import Side
    return Side(lang="python", exts=[".py"], import_scanner="python_ast", skip_dirs=["venv", "build", "out"])


def test_the_scan_reads_the_files_git_tracks(tmp_path):
    """The analysis and the scan read one list (tak/source/repo.py): git's. An untracked virtualenv or build output
    is not read; with no analysis, tracked dependency and build folders are not either; with the analysis's word
    (`only`), a tracked `build/` of real code is."""
    from tak.source.depscan import build_inventory
    for f, text in {"src/a.py": "import requests\n", "build/gen.py": "import numpy\n",
                    "venv/lib/x.py": "import django\n", "out/y.py": "import flask\n"}.items():
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text(text)
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "src/a.py", "build/gen.py")
    names = lambda inv: {p["name"] for p in inv["packages"]}
    assert names(build_inventory(tmp_path, _py_side(), "now")) == {"requests"}
    inv = build_inventory(tmp_path, _py_side(), "now", only={"src/a.py", "build/gen.py", "venv/lib/x.py"})
    assert names(inv) == {"requests", "numpy"} and inv["files_scanned"] == 2     # venv/ is not git's


def test_a_folder_git_does_not_track_is_walked_without_dot_and_skip_folders(tmp_path):
    """No git (or a source untracked inside another repo's work tree): every file outside dot folders and the
    language's skip_dirs."""
    from tak.source.repo import listed
    outer = tmp_path / "outer"
    for f in ("inner/src/a.py", "inner/.cache/b.py", "inner/venv/c.py", "inner/src/venvs/d.py", "tracked.txt"):
        (outer / f).parent.mkdir(parents=True, exist_ok=True)
        (outer / f).write_text("x\n")
    assert listed(outer / "inner", ("venv",)) == ["src/a.py", "src/venvs/d.py"]
    _git(outer, "init", "-q")
    _git(outer, "add", "tracked.txt")
    assert listed(outer / "inner", ("venv",)) == ["src/a.py", "src/venvs/d.py"]     # git lists nothing of it
    assert listed(outer) == ["tracked.txt"]


def test_profile_globs_match_as_from_the_root():
    """A manifest or build-file glob of a profile reads as Path.glob would: `*` in one folder name, `**` any folders."""
    fs = ["Makefile", "a/b/Makefile", "requirements.txt", "a/requirements.txt", "x/y.mk", "y.gemspec", "p/y.gemspec"]
    assert rooted_glob(fs, "**/Makefile") == ["Makefile", "a/b/Makefile"]
    assert rooted_glob(fs, "requirements*.txt") == ["requirements.txt"]
    assert rooted_glob(fs, "*.gemspec") == ["y.gemspec"] and rooted_glob(fs, "**/*.mk") == ["x/y.mk"]


def test_the_dependency_scan_reads_the_code_the_run_builds(pyws):
    """With the analysis's roles, the scan reads the code to migrate and the tests translated or kept: a vendored
    copy's imports are no package of the repo, nor are a dropped suite's."""
    from tak.source import analyze
    src = pyws.source
    import subprocess
    subprocess.run(["chmod", "-R", "u+w", str(src)], check=True)
    for f, text in [("vendor/six.py", "import django\n"), ("bench/b.py", "import pyperf\n")]:
        (src / f).parent.mkdir(parents=True, exist_ok=True)
        (src / f).write_text(text)
    write_json(analyze.base.roles_path(pyws), {"found": [], "entries": [
        {"path": "tinypy/", "role": "migrate", "reason": "the code", "confidence": "high"},
        {"path": "tests/", "role": "test", "reason": "its tests", "confidence": "high"},
        {"path": "bench/", "role": "test", "reason": "benchmarks", "confidence": "high"},
        {"path": "vendor/", "role": "vendored", "reason": "a copy of six", "confidence": "high"},
        {"path": "pyproject.toml", "role": "build", "reason": "the manifest", "confidence": "high"}]})
    write_json(analyze.base.tests_path(pyws), {"suites": [
        {"path": "tests/", "lang": "python", "drives": "api", "strategy": "translate", "reason": "unit tests",
         "confidence": "high"},
        {"path": "bench/", "lang": "python", "drives": "api", "strategy": "drop", "reason": "timings only",
         "confidence": "high"}]})
    write_json(pyws.receipt_path("analyze", "analyze"), {"ok": True})
    inv = deps._inventory(pyws)
    names = {p["name"] for p in inv["packages"] if p["imported"]}
    assert {"click", "PyYAML", "pytest"} <= names and not names & {"django", "pyperf"}
    assert inv["files_scanned"] == 5          # tinypy/*.py (4) and tests/test_util.py


# ---------------------------------------------------------------- git submodules: dependencies checked out in the repo
def test_a_submodule_and_a_link_to_no_file_are_no_files_of_the_repo(tmp_path):
    """Git lists a submodule as one line for its whole folder, and a symbolic link as one line whatever it leads to.
    The list of the repo's files holds neither a submodule (checked out or not) nor a link to a folder or to
    nothing; a link to a file stays. Before, `tak docs source` died copying a submodule's folder as a file, and the
    analysis counted each submodule as a file with no code."""
    from helpers.submodules import with_submodules

    from tak.source.repo import listed, submodule_files, submodules
    repo = with_submodules(tmp_path / "r", {"src/a.c": "int a;\n", ".gitmodules": (
        '[submodule "libs/zz"]\n\tpath = libs/zz\n\turl = https://example.com/zz.git\n')},
        {"libs/zz": {"zz.h": "int zz();\n", "doc/README": "zz\n"}, "top": {"t.c": "int t;\n"}}, gone=["libs/gone"])
    (repo / "dirlink").symlink_to("src")
    (repo / "dangling").symlink_to("nowhere")
    (repo / "filelink").symlink_to("src/a.c")
    _git(repo, "add", "dirlink", "dangling", "filelink")
    assert listed(repo) == [".gitmodules", "filelink", "src/a.c"]
    assert submodules(repo) == [
        {"path": "libs/gone", "name": "gone", "url": "", "checked_out": False},
        {"path": "libs/zz", "name": "zz", "url": "https://example.com/zz.git", "checked_out": True},
        {"path": "top", "name": "top", "url": "", "checked_out": True}]
    assert submodule_files(repo) == {"libs/zz": ["libs/zz/doc/README", "libs/zz/zz.h"], "top": ["top/t.c"]}
    assert submodules(tmp_path) == [] and submodule_files(tmp_path) == {}       # no git here


def test_a_submodule_of_a_submodule_is_one_dependency_and_two_of_one_name_keep_their_paths(tmp_path):
    from helpers.submodules import commit, with_submodules

    from tak.source.repo import listed, submodule_files, submodules
    inner = with_submodules(tmp_path / "r" / "ext" / "zz", {"zz.h": "int zz();\n"}, {"deep": {"d.h": "int d;\n"}})
    commit(inner)
    repo = with_submodules(tmp_path / "r", {"a.c": "int a;\n"}, {"other/zz": {"o.h": "int o;\n"}})
    assert listed(repo) == ["a.c"]
    assert [s["name"] for s in submodules(repo)] == ["ext-zz", "other-zz"]
    assert submodule_files(repo) == {"ext/zz": ["ext/zz/deep/d.h", "ext/zz/zz.h"], "other/zz": ["other/zz/o.h"]}


def test_a_walked_folder_does_not_list_the_git_file_of_a_checkout_inside_it(tmp_path):
    """No git at the root (the walk): a checkout inside it (a worktree, a submodule copied with its folder) has a
    file named .git that is git's own, not a file of the source."""
    from tak.source.repo import listed
    for f in ("a.c", "sub/b.c"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("int x;\n")
    (tmp_path / "sub" / ".git").write_text("gitdir: ../.git/modules/sub\n")
    assert listed(tmp_path) == ["a.c", "sub/b.c"]


def test_what_the_code_names_inside_a_submodule_is_that_submodules_package(tmp_path):
    """A submodule is a dependency: an include no file of the repo answers that names a file inside one is its
    package, with the lines that use it (before, such a quoted include was `local`, and the library reached the
    deps step only by the analyst's word, with no use site). The repo's own file of the same
    name is still the repo's; a submodule the code never names is declared and not imported."""
    from helpers.submodules import with_submodules

    from tak.profiles.pairs import Side
    from tak.source.depscan import build_inventory
    repo = with_submodules(tmp_path / "r", {
        "src/a.c": ('#include "zz.h"\n#include "zz/api.h"\n#include <deep/far.h>\n#include "mine.h"\n'
                    '#include "made.h"\n#include <curl/curl.h>\n#include <stdio.h>\n'),
        "src/mine.h": "int mine();\n",
        ".gitmodules": '[submodule "zz"]\n\tpath = third/zz\n\turl = https://example.com/zz.git\n'},
        {"third/zz": {"zz.h": "int zz();\n", "include/zz/api.h": "int api();\n", "mine.h": "int theirs();\n"},
         "third/far": {"inc/deep/far.h": "int far();\n"}, "tools/gen": {"gen.py": "print(1)\n"}})
    side = Side(lang="c", exts=[".c", ".h"], import_scanner="c_include", stdlib=["stdio.h"], syntax=_syntax("c"))
    inv = build_inventory(repo, side, "now", include_dirs=("third/far/inc/",))
    by = {p["name"]: p for p in inv["packages"]}
    assert sorted(by) == ["curl", "far", "gen", "zz"]
    assert by["zz"]["imports"] == ["zz.h", "zz/api.h"] and by["zz"]["files"] == ["src/a.c"]
    assert by["zz"]["vendored"] == "third/zz" and by["zz"]["declared_in"] == [".gitmodules"] and by["zz"]["imported"]
    assert by["zz"]["n_sites"] == 2 and by["zz"]["surface"][0]["examples"]
    assert by["far"]["imports"] == ["deep/far.h"] and by["far"]["vendored"] == "third/far"      # by the -I folder
    assert not by["gen"]["imported"] and by["gen"]["vendored"] == "tools/gen" and by["gen"]["n_sites"] == 0
    assert "vendored" not in by["curl"] and by["curl"]["declared_in"] == []
    assert inv["local"] == ["made.h", "mine.h"] and inv["stdlib"] == ["stdio.h"]
    assert inv["files_scanned"] == 2                                 # src/a.c, src/mine.h: no file of a submodule


# ---------------------------------------------------------------- keep: the package stays in the old language
def _dep_brief(ws, monkeypatch, edges) -> str:
    from tak.phases.table import brief
    monkeypatch.setattr("tak.boundary.callers.callers", lambda w: list(edges))
    return brief(ws, "deps", "dep.PyYAML")


def test_keep_is_offered_only_when_old_language_code_still_calls_the_new_code(pyws, monkeypatch):
    """The resolver's table has a row for "the package stays a package of the old language" only in a run where code
    in that language still calls the new code; the other runs read the brief they read before, to the byte."""
    listed(pyws)
    none = _dep_brief(pyws, monkeypatch, [])
    one = _dep_brief(pyws, monkeypatch, [{"from": "the kept test suite tests/", "to": "root", "kind": "unknown",
                                          "surface": [], "kept_suite": "tests/"}])
    assert "`keep`" not in none and "|keep|" not in none and "binding|translate" in none
    row = next(ln for ln in one.splitlines() if ln.startswith("| `keep` |"))
    assert "binding|keep|translate" in one
    assert one.replace(row + "\n", "").replace("|keep|", "|") == none
    for word in ("python", "rust", "pyo3", "interpreter"):               # the row is any language's
        assert word not in row.lower()


def test_a_kept_package_is_a_facade_with_probes_and_needs_no_target_package(pyws):
    """`keep` is a strategy the check takes, with a facade and probes like every strategy that calls the library; it
    names no package of the target by itself, so a run that allows none may still choose it."""
    listed(pyws)
    e = deps.packages(pyws)["PyYAML"]
    dec = {"dep": "PyYAML", "category": "library", "strategy": "keep", "packages": [], "facade": True,
           "surface": [{"symbol": "yaml.*", "target": "the package itself"}], "gaps": [], "io": "none", "rationale": "r"}
    assert deps.validate_decision(dec, e) == [] and deps.validate_decision(dec, e, std_only=True) == []
    assert deps.needs_probes(dec)
    assert "std_only" in " ".join(deps.validate_decision({**dec, "packages": [{"name": "x", "version": "1"}]}, e,
                                                         std_only=True))

