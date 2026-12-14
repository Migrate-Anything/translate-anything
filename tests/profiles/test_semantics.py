"""A pair with no hand-written bridge: the run composes one from the language's card and the target's card."""

import subprocess
from pathlib import Path

import pytest
from conftest import profiles_at
from helpers.analyze import nxt, units_of

from tak.cli import main
from tak.core.util import write_json
from tak.phases.analyze import drafts
from tak.phases.analyze import gaps as agaps
from tak.phases.table import brief
from tak.profiles import folder, pairs
from tak.run.ws import Workspace
from tak.source import analyze

KIT = Path(__file__).resolve().parents[2] / "profiles"


@pytest.fixture(autouse=True)
def _kit_profiles():
    """The kit's own profiles and cards, not the fake ones the other tests load (tests/conftest.py)."""
    profiles_at(KIT, kit=KIT)


PAIR = ("python", "java")        # both have a profile and a card; the kit has no bridge python-java
ROLES = [{"path": "lib/", "role": "migrate"}, {"path": "tests/", "role": "test"}]
SUITES = [{"path": "tests/", "lang": "python", "drives": "api", "strategy": "translate", "reason": "t",
           "confidence": "high"}]
REPO = {"lib/calc.py": "def add(a, b):\n    return a + b\n",
        "tests/test_calc.py": "from lib.calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n"}


@pytest.fixture
def pws(tmp_path):
    src = tmp_path / "py"
    for rel, text in REPO.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(text)
    subprocess.run(["git", "init", "-q"], cwd=src, check=True)
    subprocess.run(["git", "add", "-A"], cwd=src, check=True)
    assert main(["init", str(src), "--pair", "python-java", "--out", str(tmp_path / "out")]) == 0
    return Workspace(tmp_path / "out")


def bridge_text(body="- a rule"):
    return "# python -> java\n\n" + "".join(f"## {h}\n{body}\n\n" for h in drafts.template_headings())


def test_the_card_keys_are_the_template_headings():
    assert pairs.semantic_keys() == ["memory", "errors", "numbers", "strings", "collections", "generics",
                                     "concurrency", "io", "globals", "structure", "tests"]
    assert len(set(pairs.semantic_keys())) == len(pairs.bridge_headings())


def test_every_card_there_is_whole():
    """A card that exists must be whole; a language that translates has one (asm is read, never translated)."""
    for kind, name in (("langs", "lang"), ("targets", "target")):
        for d in sorted((folder.profiles_dir() / kind).iterdir()):
            f = d / f"{name}.toml"
            if f.exists() and not d.name.startswith("_") and (card := pairs._card(f)):
                assert pairs.semantics_problems(card) == [], f


def test_card_problems_name_the_key():
    full = dict.fromkeys(pairs.semantic_keys(), "text")
    assert pairs.semantics_problems(full) == []
    assert pairs.semantics_problems({k: v for k, v in full.items() if k != "io"}) == ["[semantics].io is missing"]
    assert pairs.semantics_problems({**full, "extra": "x"}) == [
        f"[semantics].extra is not a key (one of {', '.join(full)})"]
    assert pairs.semantics_problems({**full, "errors": " "}) == ["[semantics].errors must be a text"]
    assert pairs.semantics_problems({}) == ["has no [semantics] card"]


def test_composable_needs_two_whole_cards():
    assert pairs.composable(*PAIR) and not pairs.has_bridge(*PAIR)
    assert pairs.has_bridge("c", "rust") and not pairs.composable("asm", "rust")


def test_no_card_and_no_bridge_loads_with_no_bridge_rules(tmp_path):
    """a pair the kit can neither find nor compose a bridge for runs with no bridge rules (never a stop)."""
    p = pairs.load_profile("asm", "rust", drafts=tmp_path)
    assert p.bridge_dir == tmp_path / "bridges" / "asm-rust" and not p.bridge_pending and not p.drafted
    assert all("asm-rust" not in str(f) for f in p.rule_notes)


def test_a_pair_with_no_bridge_is_composed_in_the_run(pws):
    root = str(pws.root)
    prof = pws.profile
    assert prof.bridge_pending and not prof.pending and prof.bridge_dir == pws.drafts / "bridges" / "python-java"
    main(["analyze", "facts", "--ws", root])
    nxt(pws)
    write_json(analyze.base.roles_path(pws), {"found": [], "entries": [{"reason": "t", "confidence": "high", **e}
                                                                         for e in ROLES]})
    write_json(analyze.base.tests_path(pws), {"suites": SUITES})
    write_json(analyze.base.libraries_path(pws), {"libraries": []})
    assert main(["verify", "analyze", "--ws", root]) == 0
    a = nxt(pws)
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [("bridge.python", "bridge-writer")]
    b = brief(pws, "analyze", "bridge.python")
    assert "no hand-written bridge" in b and "Card of python" in b and "Card of java" in b
    assert "**strings**" in b and all(f"bridges/python-{t}/RULES.md" in b.split("the nearest first:")[1].split(",")[i]
                                         for i, t in enumerate(("go", "rust")))
    # a card's text copied as the bridge is no bridge
    drafts.bridge_dir(pws).mkdir(parents=True)
    card = pws.profile.source.semantics
    text = "# x\n\n" + "".join(f"## {h}\n{card[k]}\n\n" for h, k in zip(drafts.template_headings(),
                                                                       pairs.semantic_keys()))
    (drafts.bridge_dir(pws) / "RULES.md").write_text(text)

    def lint():
        return [x["text"] for x in pws.receipt("analyze", "bridge.python").get("lint") or []]
    assert main(["verify", "bridge", "--ws", root]) == 0                 # advice (bridge.form), never an error
    assert any("card's text copied" in e for e in lint())
    # prompts are notes of a phase
    (drafts.bridge_dir(pws) / "RULES.md").write_text(bridge_text())
    (drafts.bridge_dir(pws) / "prompts").mkdir()
    (drafts.bridge_dir(pws) / "prompts" / "other.md").write_text("x")
    assert main(["verify", "bridge", "--ws", root]) == 0
    assert any("prompts/other.md is not a phase note" in e for e in lint())
    (drafts.bridge_dir(pws) / "prompts" / "other.md").rename(drafts.bridge_dir(pws) / "prompts" / "fix.md")
    assert main(["verify", "bridge", "--ws", root]) == 0 and lint() == []
    pws._state = None
    prof = pws.profile
    assert prof.drafted == ["python"] and any("bridges/python-java" in str(f) for f in prof.rule_files)
    assert "### bridge (python-java)" in prof.prompt("fix")
    assert nxt(pws)["action"] != "stop"
    assert any("composed in this run" in n["msg"] for n in pws.state["notes"])
    assert agaps.gaps(pws) == []


def test_a_hand_written_bridge_is_not_composed(tmp_path):
    assert drafts.bridge_needed.__doc__ and not pairs.load_profile("c", "rust", drafts=tmp_path).bridge_pending


def test_every_translating_pair_is_composable():
    """A language that translates has a card, and so does every target: any pair has a bridge or can get one."""
    langs = [d.name for d in (KIT / "langs").iterdir() if d.is_dir() and not d.name.startswith("_") and d.name != "asm"]
    targets = [d.name for d in (KIT / "targets").iterdir() if d.is_dir() and not d.name.startswith("_")]
    gaps = [(la, ta) for la in langs for ta in targets if la != ta
            and not (pairs.has_bridge(la, ta) or pairs.composable(la, ta))]
    assert gaps == []


def test_a_language_that_is_also_a_target_has_one_card():
    """A language that is both a source and a target (go, java, rust, ts, ...): one card, in its lang.toml (two
    copies had drifted); the target reads it from there."""
    both = sorted({d.name for d in (KIT / "langs").iterdir()} & {d.name for d in (KIT / "targets").iterdir()})
    assert {"go", "java", "rust", "ts"} <= set(both)
    profiles_at(KIT)
    for name in both:
        assert not pairs._card(KIT / "targets" / name / "target.toml"), name
        a = pairs._card(KIT / "langs" / name / "lang.toml")
        assert a and pairs.load_profile("c", name).target.semantics == a, name


def test_every_pair_loads_and_its_bridge_writer_sees_both_cards():
    """L1: every source language (asm is read, never translated) to every other target loads with no note,
    and a pair with no hand-written bridge is composed in the run from both cards (the bridge-writer's brief has
    them). No model runs."""
    from types import SimpleNamespace

    from tak.phases.analyze.brief_analysis import _cards
    langs = sorted(d.name for d in (KIT / "langs").iterdir() if d.is_dir() and not d.name.startswith("_")
                   and d.name != "asm")
    targets = sorted(d.name for d in (KIT / "targets").iterdir() if d.is_dir() and not d.name.startswith("_"))
    assert len(langs) >= 15 and len(targets) >= 15
    seen = 0
    for la in langs:
        for ta in targets:
            if la == ta:
                continue
            p = pairs.load_profile(la, ta)
            assert not p.notes, (la, ta, p.notes)
            if pairs.has_bridge(la, ta):
                continue
            assert p.bridge_pending, (la, ta)
            cards = _cards(SimpleNamespace(profile=p))
            assert f"Card of {la}" in cards and f"Card of {ta}" in cards, (la, ta)
            seen += 1
    assert seen >= 200
