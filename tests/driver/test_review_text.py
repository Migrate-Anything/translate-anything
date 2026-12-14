"""How a review is talked over lives in one place: `tak review --text` prints it after the review's summary
(tak/phases/common/reviews.py `HOW`), and the skill of every agent program (skills/translate/SKILL.md for Claude Code,
profiles/harnesses/codex/skills/translate/SKILL.md for Codex) tells its session to follow it. Two copies of the rules
would drift apart, and a session of one program would approve on words the other no longer has.

The words are kept as a file (tests/golden/review_how.txt), byte for byte: a session reads them as its instructions,
so a change is deliberate and measured first. Regenerate with TAK_GOLDEN=1."""
import json
import os
import subprocess

import pytest
from conftest import ROOT
from helpers.analyze import answer, fresh, nxt

from tak.cli import main
from tak.phases import machine
from tak.phases.common import reviews
from tak.source import analyze

GOLDEN = ROOT / "tests" / "golden" / "review_how.txt"
SKILLS = [ROOT / "skills" / "translate" / "SKILL.md",
          *sorted((ROOT / "profiles" / "harnesses").glob("*/skills/translate/SKILL.md"))]


def test_the_review_rules_are_the_golden_words():
    if os.environ.get("TAK_GOLDEN"):
        GOLDEN.write_text(reviews.HOW + "\n")
    assert reviews.HOW + "\n" == GOLDEN.read_text()


@pytest.fixture
def at_review(ws):
    """A run waiting for the review of its source analysis."""
    aws = fresh(ws)
    main(["analyze", "facts", "--ws", str(aws.root)])
    nxt(aws)
    assert answer(aws) == 0
    assert nxt(aws)["kind"] == "analyze"
    aws._state = None
    return aws


def test_tak_review_text_holds_the_review_and_how_to_talk_it_over(at_review, capsys):
    root = str(at_review.root)
    capsys.readouterr()
    main(["review", "--text", "--ws", root])
    out = capsys.readouterr().out
    r = machine.review(at_review, "analyze")
    assert out.startswith(f"{r['why']} ({r['file']})\n") and r["summary"] in out
    for p in (analyze.base.roles_path(at_review), analyze.base.tests_path(at_review)):
        assert str(p) in out.split("decisions: ")[1].splitlines()[0]
    assert f"verify: {r['verify']}\n" in out and f"approve: {r['approve']}\n" in out
    assert out.rstrip("\n").endswith(reviews.HOW.replace("{ws}", root).split("\n")[-1])
    assert f"tak review --text --ws {root}" in out and "{ws}" not in out
    # the labels the rules name are the lines above them
    for label in ("decisions", "verify", "approve"):
        assert f"`{label}`" in reviews.HOW and f"\n{label}: " in out
    capsys.readouterr()
    main(["review", "--ws", root])                           # JSON as before, for scripts
    assert json.loads(capsys.readouterr().out)["kind"] == "analyze"


def test_a_review_with_nothing_to_edit_says_so():
    r = {"why": "w", "file": "/f", "summary": "s", "decisions": [], "verify": "v", "approve": "a"}
    assert "\ndecisions: none: nothing to edit\n" in reviews.text(r, "/run")


def test_every_skill_sends_its_session_to_the_printed_rules():
    for skill in SKILLS:
        t = skill.read_text()
        assert "tak review --text" in t and "How to review" in t, skill
    assert len(SKILLS) >= 2                                  # Claude Code's, and Codex's


def test_the_rules_have_one_copy_in_the_kit():
    p = subprocess.run(["git", "grep", "-l", "Say yes to approve", "--", ".", ":!tests"], cwd=ROOT,
                       capture_output=True, text=True, check=False)
    if p.returncode not in (0, 1):
        pytest.skip("not a git checkout")
    assert p.stdout.split() == ["tak/phases/common/reviews.py"]
