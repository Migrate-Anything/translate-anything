"""The `hints` switch (tak/run/hints.py): with hints off a run reads none of the kit's hand-written knowledge. The run
that goes to the end with it is tests/driver/test_hints_off.py."""

import shutil

import tomllib
from conftest import FIX, ROOT, profiles_at

from tak.cli import main
from tak.run import runcopy


def _init(tmp_path, *sets, repo="tiny-py", pair="fake-py-rust", out="out"):
    import tak.run.ws as mws
    src = tmp_path / repo
    if not src.exists():
        shutil.copytree(FIX / repo, src, ignore=shutil.ignore_patterns("__pycache__"))
    args = ["init", str(src), "--pair", pair, "--out", str(tmp_path / out)]
    for s in sets:
        args += ["--set", s]
    return main(args), mws.Workspace(tmp_path / out)


def test_the_run_copy_keeps_only_names_endings_and_the_parser(tmp_path):
    """Hints off: a language keeps its name, its endings and its parser (tak/core/syntax.py: what the code says,
    read by a real parser, no hint); nothing else."""
    rc, ws = _init(tmp_path, "hints=off")
    assert rc == 0
    copy = runcopy.copy_dir(ws)
    assert sorted(p.name for p in copy.iterdir()) == ["harnesses", "langs", "providers", "targets"]
    for f in copy.glob("langs/*/lang.toml"):
        raw = tomllib.loads(f.read_text())
        assert set(raw) <= {"source", "syntax"}
        assert set(raw.get("source", {})) <= {"lang", "exts"}
        assert sorted(p.name for p in f.parent.iterdir()) <= ["lang.toml", "syntax.scm"]
    rust = copy / "langs" / "rust"
    assert tomllib.loads((rust / "lang.toml").read_text()) == {"syntax": {"grammar": "rust"}}
    assert (rust / "syntax.scm").read_text() == (ROOT / "profiles/langs/rust/syntax.scm").read_text()
    assert sorted(p.name for p in (copy / "targets" / "rust").iterdir()) == ["target.toml"]
    assert tomllib.loads((copy / "targets/rust/target.toml").read_text()) == {"target": {"lang": "rust",
                                                                                        "exts": [".rs"]}}
    assert not any(runcopy.diff(ws).values())          # hashed after the strip: nothing differs from what it got


def test_hints_on_copies_everything(tmp_path):
    rc, ws = _init(tmp_path)
    assert rc == 0
    assert (runcopy.copy_dir(ws) / "bridges").is_dir() and (runcopy.copy_dir(ws) / "targets/rust/RULEBOOK.md").is_file()


def test_the_recipe_draft_carries_the_sample_only_with_hints_on(tmp_path):
    """The target's [sample] is a hint like its commands: the drafted recipe has it with hints on, not with them off."""
    from tak.run import recipe
    profiles_at(ROOT / "profiles")
    for sets, has in (((), True), (("hints=off",), False)):
        rc, ws = _init(tmp_path, *sets, pair="python-rust", out=f"o{has}")
        assert rc == 0
        with runcopy.active(str(ws.root)):
            assert ("sample" in recipe.draft(ws, "target")) is has, sets


def test_a_bad_value_is_refused_and_a_run_keeps_its_hints(tmp_path):
    assert _init(tmp_path, "hints=maybe")[0] == 2
    assert _init(tmp_path, "hints=off", out="o2")[0] == 0
    assert _init(tmp_path, "hints=on", out="o2")[0] == 2          # resumed: fixed when it started


def test_the_dependency_scan_has_no_draft(tmp_path):
    """tiny-py's scan finds PyYAML, click, pytest and black with hints on (tests/source/test_deps.py); with hints off
    the draft is empty and the dep-lister names them."""
    from tak.source import deps
    rc, ws = _init(tmp_path, "hints=off")
    assert rc == 0
    ws.state["phase"] = "deps"
    ws.save()
    bridge = runcopy.copy_dir(ws) / "bridges/fake-py-rust/RULES.md"   # tests/driver/test_hints_off.py: bridge-required
    bridge.parent.mkdir(parents=True, exist_ok=True)
    bridge.write_text("")
    with runcopy.active(str(ws.root)):
        assert deps._inventory(ws)["packages"] == []

