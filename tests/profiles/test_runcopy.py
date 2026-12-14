"""The run reads its own copy of the kit's profiles (session 1; tak/run/runcopy.py)."""
import hashlib
import json
from pathlib import Path

from tak.cli import main
from tak.profiles import cards, folder, pairs
from tak.run import runcopy


def tree(root: Path) -> dict:
    return {f.relative_to(root).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(root.rglob("*")) if f.is_file() and "__pycache__" not in f.parts}


def test_init_copies_the_profiles_with_their_hashes(ws):
    assert runcopy.exists(ws)
    assert tree(runcopy.copy_dir(ws)) == tree(folder.profiles_dir())
    assert json.loads(runcopy.manifest_path(ws).read_text())["files"] == runcopy._hashes(runcopy.copy_dir(ws))
    assert runcopy.diff(ws) == {"changed": [], "added": [], "removed": []}
    assert runcopy.section(ws) == []


def test_a_command_reads_the_copy_not_the_kit(ws):
    kit = folder.profiles_dir()
    before = tree(kit)
    f = runcopy.copy_dir(ws) / "targets" / "rust" / "target.toml"
    f.write_text(f.read_text().replace('stub_markers = [', 'stub_markers = ["TAK_COPY_ONLY", ', 1))
    seen = {}

    def probe(a):
        seen["root"] = folder.profiles_dir()
        seen["markers"] = pairs.load_profile(*ws.langs).target.stub_markers
        return 0
    from types import SimpleNamespace

    import tak.cli
    ns = SimpleNamespace(ws=str(ws.root), fn="probe")
    orig = tak.cli.build_parser, tak.cli._load
    tak.cli.build_parser = lambda: SimpleNamespace(parse_args=lambda argv: ns)
    tak.cli._load = lambda spec: probe
    try:
        assert main([]) == 0
    finally:
        tak.cli.build_parser, tak.cli._load = orig
    assert seen["root"] == runcopy.copy_dir(ws)
    assert "TAK_COPY_ONLY" in seen["markers"]
    assert folder.profiles_dir() == kit                    # restored after the command
    assert tree(kit) == before                          # the kit's files did not change
    assert runcopy.diff(ws)["changed"] == ["targets/rust/target.toml"]
    assert "targets/rust/target.toml" in "\n".join(runcopy.section(ws))


def test_a_run_without_a_copy_reads_the_kit(ws):
    import shutil
    shutil.rmtree(runcopy.copy_dir(ws))
    runcopy.manifest_path(ws).unlink()
    assert not runcopy.exists(ws)
    with runcopy.active(str(ws.root)):
        assert folder.profiles_dir() != runcopy.copy_dir(ws)
    assert runcopy.diff(ws) == {"changed": [], "added": [], "removed": []}


def test_the_provider_cards_are_read_from_the_kit_not_the_runs_copy(ws):
    """Load provider error cards from the kit rather than a run's frozen profile copy."""
    from tak.driver.programs import ends
    card = runcopy.copy_dir(ws) / "providers" / "gateway" / "provider.toml"
    card.write_text(card.read_text().replace("down = [", 'down = ["tak_copy_only", ', 1))
    with runcopy.active(str(ws.root)):
        assert folder.profiles_dir() == runcopy.copy_dir(ws)
        assert cards.providers_dir() == folder.kit_profiles_dir() / "providers"
        assert "tak_copy_only" not in cards.provider_rules()["down"]
        assert ends.kind("API Error: 403 Attention Required! | Cloudflare", ws=ws) == "gateway_down"
    assert cards.providers_dir() == folder.profiles_dir() / "providers"


def test_the_cards_of_agent_programs_are_read_from_the_kit_not_the_runs_copy(ws):
    """How to call a program of this machine is not the run's to freeze: the program changes between a run's start
    and its resume, and a run made before the cards has none in its copy."""
    from tak.core.util import rmtree
    from tak.driver.programs import harness
    card = runcopy.copy_dir(ws) / "harnesses" / "claude-code" / "harness.toml"
    card.write_text(card.read_text().replace('program = "claude"', 'program = "tak_copy_only"', 1))
    with runcopy.active(str(ws.root)):
        assert folder.profiles_dir() == runcopy.copy_dir(ws)
        assert harness.cards_dir() == folder.kit_profiles_dir() / "harnesses"
        assert harness.of(ws).program == "claude"
    rmtree(runcopy.copy_dir(ws) / "harnesses")
    with runcopy.active(str(ws.root)):
        assert harness.of(ws).name == "claude-code"
    assert harness.cards_dir() == folder.profiles_dir() / "harnesses"


def test_make_keeps_an_existing_copy(ws):
    f = runcopy.copy_dir(ws) / "langs" / "fake" / "lang.toml"
    f.write_text(f.read_text() + "\n# edited\n")
    runcopy.make(ws)
    assert "# edited" in f.read_text()


def test_the_guard_keeps_agents_out_of_the_copy():
    from tak.core import owned
    for rel in ("rules/profiles/targets/rust/target.toml", "rules/profiles.json"):
        assert owned.protected(rel), rel
