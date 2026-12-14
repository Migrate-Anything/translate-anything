"""Runnable examples in a bridge: tak runs a program of the source and one of the target and compares
their output. The C -> Rust pair is real here (cc and cargo, no packages to fetch); a side that cannot run is skipped."""
import subprocess

import pytest
import tomllib
from test_semantics import KIT, bridge_text

from tak.cli import main
from tak.phases.analyze import drafts, examples
from tak.profiles import folder, pairs
from tak.run import env
from tak.run.ws import Workspace

C_OK = '#include <stdio.h>\nint main(void) { unsigned char b = 200; printf("%d\\n", b); return 0; }\n'
RUST_OK = 'fn main() { let b: u8 = 200; println!("{}", b); }\n'
RUST_SIGNED = 'fn main() { let b: u8 = 200; println!("{}", b as i8); }\n'     # the trap: a signed byte prints -56

# what the two profiles say their commands run (the Rust side also needs cargo-nextest): a machine without one of
# them has the example skipped, which is what tak does there, not what these tests look at
NEEDS = [t for f in ("langs/c/lang.toml", "targets/rust/target.toml")
         for part in tomllib.loads((KIT / f).read_text()).values() if isinstance(part, dict)
         for t in part.get("tools", [])]
needs_tools = pytest.mark.skipif(bool(env.absent(None, NEEDS)), reason=f"needs {', '.join(NEEDS)}")


def toml_of(**ex):
    body = "".join(f"[ex.{i}]\nsection = \"{e.get('section', 'numbers')}\"\nclaim = \"c\"\n"
                   f"source = '''{e['source']}'''\ntarget = '''{e['target']}'''\n" for i, e in ex.items())
    return body


# the kit's own profiles (the C and Rust ones), not the fake ones the other tests load (tests/conftest.py)
pytestmark = pytest.mark.usefixtures("kit_profiles")


@pytest.fixture
def cws(tmp_path, monkeypatch):
    monkeypatch.setenv("TAK_SCRATCH", str(tmp_path / "scratch"))
    src = tmp_path / "c"
    src.mkdir()
    (src / "a.c").write_text("int main(void) { return 0; }\n")
    subprocess.run(["git", "init", "-q"], cwd=src, check=True)
    subprocess.run(["git", "add", "-A"], cwd=src, check=True)
    assert main(["init", str(src), "--pair", "c-rust", "--out", str(tmp_path / "out")]) == 0
    return Workspace(tmp_path / "out")


def fixed_profile(monkeypatch, ws, **changes):
    """The run's profile is read from the files each time it is asked for: pin one with `changes` made to it."""
    import dataclasses
    prof = dataclasses.replace(ws.profile, **{k: v for k, v in changes.items() if k in ("bridge_dir",)})
    for side in ("source", "target"):
        if side in changes:
            setattr(prof, side, dataclasses.replace(getattr(prof, side), **changes[side]))
    monkeypatch.setattr(Workspace, "profile", property(lambda self: prof))
    return prof


def bridge(ws, rules: str, exs: str = "") -> object:
    d = drafts.bridge_dir(ws)
    d.mkdir(parents=True, exist_ok=True)
    (d / "RULES.md").write_text(rules)
    if exs:
        (d / examples.FILE).write_text(exs)
    return d


def rules_with(line: str) -> str:
    body = bridge_text("- a rule").replace("## Numbers & overflow\n- a rule", f"## Numbers & overflow\n{line}")
    return body


def test_rules_are_counted_by_the_example_they_point_at(cws):
    d = bridge(cws, rules_with("- a byte is unsigned {ex: byte}\n- another rule"), toml_of(byte={"source": C_OK, "target": RUST_OK}))
    c = examples.coverage(d)
    assert c["problems"] == [] and c["examples"] == 1 and c["with_example"] == 1
    assert c["rules"] == c["with_example"] + c["without_example"] and c["without_example"] == c["rules"] - 1


def test_a_pointer_to_nothing_a_wrong_section_and_an_unused_example_are_named(cws):
    d = bridge(cws, rules_with("- x {ex: nope}"), toml_of(a={"source": "s", "target": "t", "section": "strings"}))
    probs = examples.coverage(d)["problems"]
    assert any("`{ex: nope}` points at an example" in p for p in probs)
    assert any("ex.a is not used" in p for p in probs)
    d = bridge(cws, rules_with("- x {ex: a}"), toml_of(a={"source": "s", "target": "t", "section": "strings"}))
    assert any("section is `strings`" in p for p in examples.coverage(d)["problems"])


def test_a_bad_examples_file_says_what_is_wrong(cws):
    d = bridge(cws, bridge_text(), "[ex.a]\nsection = \"nope\"\nclaim = \"\"\nbogus = 1\nsource = 'x'\ntarget = 'y'\n")
    p = " | ".join(examples.coverage(d)["problems"])
    assert "unknown key `bogus`" in p and "section must be one of" in p and "claim is empty" in p


@needs_tools
def test_two_programs_that_print_the_same_pass(cws):
    d = bridge(cws, rules_with("- a byte is unsigned {ex: byte}"), toml_of(byte={"source": C_OK, "target": RUST_OK}))
    r = examples.run_bridge(cws, d, env={})
    assert r["ok"] and [e["status"] for e in r["examples"]] == ["pass"], r


@needs_tools
def test_a_target_that_forgot_the_trap_is_caught_with_both_outputs(cws):
    d = bridge(cws, rules_with("- a byte is unsigned {ex: byte}"), toml_of(byte={"source": C_OK, "target": RUST_SIGNED}))
    r = examples.run_bridge(cws, d, env={})
    assert not r["ok"] and r["examples"][0]["status"] == "fail"
    msg = r["errors"][0]
    assert "do not print the same" in msg and "'200\\n'" in msg and "'-56\\n'" in msg


@needs_tools
def test_a_target_that_does_not_build_fails_the_example(cws):
    d = bridge(cws, rules_with("- r {ex: b}"), toml_of(b={"source": C_OK, "target": "fn main() { oops }\n"}))
    r = examples.run_bridge(cws, d, env={})
    assert not r["ok"] and "exit 101" in r["errors"][0] or "exit 1" in r["errors"][0]


def test_a_side_that_cannot_run_is_skipped_not_failed(cws, monkeypatch):
    d = bridge(cws, rules_with("- a byte {ex: byte}"), toml_of(byte={"source": C_OK, "target": RUST_OK}))
    fixed_profile(monkeypatch, cws, source={"probe_run": ""})
    r = examples.run_bridge(cws, d, env={})
    assert r["ok"] and r["examples"][0]["status"] == "skipped" and "no probe_run" in r["examples"][0]["why"]


def test_a_target_with_no_example_run_is_skipped_too(cws, monkeypatch):
    d = bridge(cws, rules_with("- a byte {ex: byte}"), toml_of(byte={"source": C_OK, "target": RUST_OK}))
    fixed_profile(monkeypatch, cws, target={"example_run": ""})
    r = examples.run_bridge(cws, d, env={})
    assert r["ok"] and "no example_run" in r["examples"][0]["why"]


@needs_tools
def test_the_bridge_check_hands_a_wrong_example_back_to_the_writer(cws):
    bridge(cws, rules_with("- a byte is unsigned {ex: byte}"), toml_of(byte={"source": C_OK, "target": RUST_SIGNED}))
    r = drafts.verify_bridge(cws)
    assert not r["ok"] and any("[bridge.example]" in e and "-56" in e for e in r["errors"])
    (drafts.bridge_dir(cws) / examples.FILE).write_text(toml_of(byte={"source": C_OK, "target": RUST_OK}))
    assert drafts.verify_bridge(cws)["ok"]


def test_a_bridge_with_no_examples_is_checked_as_before(cws):
    bridge(cws, bridge_text())
    assert drafts.verify_bridge(cws)["ok"]


def test_the_report_counts_rules_with_and_without_an_example(cws, monkeypatch):
    d = bridge(cws, rules_with("- a {ex: byte}\n- b"), toml_of(byte={"source": C_OK, "target": RUST_OK}))
    fixed_profile(monkeypatch, cws, bridge_dir=d)
    text = "\n".join(examples.section(cws))
    assert "1 of " in text and "are not checked" in text


def test_every_target_that_runs_examples_declares_all_three_fields():
    for d in sorted((KIT / "targets").iterdir()):
        t = pairs.target_of(folder.read_toml(d / "target.toml"), d / "target.toml")
        assert bool(t.example_run) == bool(t.example_file), d.name
        assert ("{dir}" in t.example_run) or not t.example_run, d.name
