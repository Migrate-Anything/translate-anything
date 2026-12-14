"""A measure of the delivered code that cannot run on this target says so: one `not_measured`
line of the ledger per measure, listed in REPORT.md's "How far to trust", and never one for a measure that runs."""
import dataclasses

from tak.cli.report import reportmd
from tak.core.util import read_json, write_json
from tak.profiles.pairs import Target
from tak.run import recipe, trust
from tak.testing import unmeasured


def _bare_target(monkeypatch):
    """The run's target with no profile at all (a language the kit does not know, or hints=off)."""
    real = recipe.overlay

    def overlay(ws, prof):
        prof = real(ws, prof)
        prof.target = Target(lang="zz", exts=[".zz"])
        return prof
    monkeypatch.setattr(recipe, "overlay", overlay)


def test_a_full_profile_leaves_nothing_unmeasured(ws):
    assert unmeasured.note(ws) == []
    assert not [x for x in trust.lines(ws) if x["action"] == "not_measured"]


def test_a_target_with_no_profile_names_each_measure_it_cannot_run(ws, monkeypatch):
    _bare_target(monkeypatch)
    got = unmeasured.note(ws)
    assert {"stub", "forbidden", "definitions", "tests.map_extra", "scaffold.package_name"} <= set(got)
    assert "deps.lock" not in got                 # no lock and not std_only: the package checks would not run anyway
    st = read_json(ws.state_path)
    st["config"]["std_only"] = True
    write_json(ws.state_path, st)
    ws._state = None
    assert "deps.lock" in unmeasured.note(ws)     # std_only: they would, and there is no `packages` command
    n = len(trust.path(ws).read_text().splitlines())
    unmeasured.note(ws)
    assert len(trust.path(ws).read_text().splitlines()) == n            # one line per measure, however often asked
    lines = [x for x in trust.lines(ws) if x["action"] == "not_measured"]
    assert all(x["not_run"] and x["kind"].startswith("measures.") for x in lines)
    assert not any(x["msg"].startswith("measures ") for x in ws.top.state.get("notes", []))   # no [warn] notes
    text = "\n".join(reportmd.trust_section(ws))
    assert "Measures that cannot run on this target" in text
    assert "`stub`" in text and "no `stub_markers`" in text and "measures that cannot run on this target" in text


def test_every_measure_names_a_kind_of_the_same_form():
    import re
    assert all(re.fullmatch(r"measures\.[a-z_]+", m.kind) for m in unmeasured.MEASURES)
    assert len({m.kind for m in unmeasured.MEASURES}) == len(unmeasured.MEASURES)
    assert all(dataclasses.is_dataclass(m) for m in unmeasured.MEASURES)
