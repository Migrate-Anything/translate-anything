"""The kit is a plugin of two agent programs from one repo: Claude Code reads `.claude-plugin/`, Codex reads
`.codex-plugin/` first (Codex 0.170.0 also reads a `.claude-plugin/plugin.json` when it finds no manifest of its own).
Codex must not see the Claude Code skills (`skills/`): they tell the session to call the Workflow tool, which only
Claude Code has. Its skills live beside its card (profiles/harnesses/codex/skills/), and find the kit from where they
are, as Codex puts no plugin's bin/ on the session's PATH."""
import json
import os
import re
import subprocess

from conftest import ROOT

CLAUDE = ROOT / ".claude-plugin"
CODEX = ROOT / ".codex-plugin" / "plugin.json"
MARKET = ROOT / ".agents" / "plugins" / "marketplace.json"


def front(skill) -> dict:
    m = re.match(r"---\n(.*?)\n---\n", skill.read_text(), re.DOTALL)
    assert m, skill
    return dict(line.split(": ", 1) for line in m.group(1).splitlines() if ": " in line)


def test_the_two_manifests_name_the_same_plugin_and_codex_has_skills_of_its_own():
    claude, codex = json.loads((CLAUDE / "plugin.json").read_text()), json.loads(CODEX.read_text())
    assert (codex["name"], codex["version"]) == (claude["name"], claude["version"])
    skills = (ROOT / codex["skills"]).resolve()
    assert codex["skills"].startswith("./") and skills.is_dir() and skills != (ROOT / "skills").resolve()
    market = json.loads(MARKET.read_text())
    assert market["name"] == json.loads((CLAUDE / "marketplace.json").read_text())["name"]
    [p] = market["plugins"]
    assert p["name"] == codex["name"] and p["source"] == {"source": "local", "path": "./"}


def test_codex_skills_are_for_codex():
    skills = sorted((ROOT / json.loads(CODEX.read_text())["skills"]).glob("*/SKILL.md"))
    assert skills
    for s in skills:
        f = front(s)
        assert f.get("name") == s.parent.name and f.get("description"), s
        text = s.read_text()
        assert "Workflow tool" not in text and "CLAUDE_PLUGIN_ROOT" not in text, s
        policy = (s.parent / "agents" / "openai.yaml").read_text()
        assert "allow_implicit_invocation: false" in policy           # called by the user only, as on Claude Code


def test_the_skill_finds_the_kit_from_where_it_is(tmp_path):
    kit = ROOT / "profiles" / "harnesses" / "codex" / "skills" / "translate" / "kit"
    run = subprocess.run(["sh", str(kit)], capture_output=True, text=True, check=True)
    assert run.stdout.strip() == str(ROOT)
    link = tmp_path / "skills" / "translate"                           # a skills folder that links to the kit's
    link.parent.mkdir()
    os.symlink(kit.parent, link)
    run = subprocess.run(["sh", str(link / "kit")], capture_output=True, text=True, check=True)
    assert run.stdout.strip() == str(ROOT)
    lone = tmp_path / "lone"
    lone.mkdir()
    (lone / "kit").write_bytes(kit.read_bytes())
    run = subprocess.run(["sh", str(lone / "kit")], capture_output=True, text=True, check=False)
    assert run.returncode == 1 and "install the kit as a Codex plugin" in run.stderr


def test_codex_finds_no_claude_code_hook_in_the_plugin():
    """Codex loads a plugin's hooks/hooks.json whatever its manifest says (Codex 0.170.0: a `hooks` of its own does not
    replace it), and asks the user to trust it at every start. That file was Claude Code's: its command is given as
    `args`, which Codex does not read, so trusted it would run `python3` with no script before every tool call. The
    session of the Codex skill needs no guard (it edits only a review's decision files; the run's agents get it from
    the card), so Claude Code's hooks live in a file Codex does not look for, named by Claude Code's manifest."""
    assert not (ROOT / "hooks" / "hooks.json").exists()
    claude = json.loads((CLAUDE / "plugin.json").read_text())
    hooks = json.loads((ROOT / claude["hooks"]).read_text())
    assert "${CLAUDE_PLUGIN_ROOT}/hooks/guard.py" in json.dumps(hooks["hooks"]["PreToolUse"])
    assert "hooks" not in json.loads(CODEX.read_text())
