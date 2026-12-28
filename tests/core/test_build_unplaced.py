"""A build failure that names no file of a unit is said apart; diagnostics are told from warnings and summary lines."""

import re

from helpers.flow import FILES, write

from tak.source import moduletree
from tak.testing.target.targetbuild import build
from tak.units.plan import build_units

EVAL = FILES["Evaluator"][0]


def test_a_failure_only_the_text_reader_sees_is_unplaced(ws):
    from helpers.briefs import skeleton
    skeleton(ws)
    write(ws, EVAL, "pub fn x() {} // TEXT_ERROR\n")
    u = next(u for u in build_units(ws, moduletree.tree(ws)) if u.id == "Evaluator")
    res = build(ws, u.owned_files)
    assert res["scope_ok"] and not res["ok"] and res["unplaced"]["why"] == "text_reader"


def test_levels_are_the_profiles_and_the_text_reader_reads_nothing_in_a_passing_build(ws):
    from tak.run.build import level_of, parse_diagnostics, parse_regex
    ts = r'^(?P<file>[^\s(][^(\n]*\.[cm]?tsx?)\((?P<line>\d+),\d+\): (?P<level>error|warning|message) (?P<text>.*)$'
    out = ("src/a.ts(4,41): error TS2304: Cannot find name 'foo'.\n"
           "src/b.ts(1,1): message TS6194: Found 1 error.\n"
           "src/c.ts(2,2): warning TS1: careful\n")
    got = [(d["file"], d["level"]) for d in parse_regex(ws, ts, out)]
    assert got == [("src/a.ts", "error"), ("src/b.ts", "note"), ("src/c.ts", "warning")]   # Informational diagnostic.
    assert level_of(None) == "error" and level_of("Warn", {"warning": ["warn"]}) == "warning"
    assert level_of("hint") == "note"                                   # Diagnostic severity overrides message wording.

    class Text:
        diagnostics = "text"
    passing = "warning: unused Result that must be used: this `Result` may be an error\n --> src/x.rs:3:5\n"
    assert parse_diagnostics(ws, Text, passing, "", 0) == []            # A warning mentioning an error is still a warning.
    failed = parse_diagnostics(ws, Text, "error: boom\n --> src/x.rs:1:1\n", "", 1)
    assert failed[0]["by"] == "text" and failed[0]["file"] == "src/x.rs"


def test_a_profile_with_bad_diag_levels_is_refused(tmp_path):
    import pytest

    from tak.core.util import TakError
    from tak.profiles.pairs import target_of
    raw = {"target": {"lang": "x", "exts": [".x"], "diagnostics": "regex",
                      "diag_regex": r"^(?P<file>\S+):(?P<line>\d+): (?P<text>.*)$", "diag_levels": {"fatal": ["f"]}}}
    with pytest.raises(TakError, match="diag_levels"):
        target_of(raw, tmp_path / "target.toml")
    raw["target"]["diag_levels"] = {"error": ["error", "fatal"]}
    assert target_of(raw, tmp_path / "target.toml").diag_levels == {"error": ["error", "fatal"]}


def test_the_key_is_the_same_for_the_same_failure(ws):
    from tak.run.build import _key
    root = str(ws.target.resolve())
    assert _key(ws, [f"error at {root}/x 12 ms"]) == _key(ws, [f"error at {root}/x 15 ms"])
    assert _key(ws, ["undefined reference to `a'"]) != _key(ws, ["undefined reference to `b'"])
    assert re.match(r"^build:[0-9a-f]{12}$", _key(ws, ["x"]))
