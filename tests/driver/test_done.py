"""What tak's rules see in the code (a stub marker, an empty body, a name the profile does not see defined) is advice:
REPORT.md counts it; what the profile gives no way to look for is said, not passed over."""

import dataclasses

from helpers.acceptance import plan_calc
from helpers.flow import FILES, tak, write

from tak.cli.report.status import status
from tak.phases.build import verify
from tak.phases.build.verify import code_advice


def implemented(ws):
    plan_calc(ws)
    for n, fs in FILES.items():
        for f in fs:
            write(ws, f, f"// {n}\npub fn run() {{}}\n")
    return str(ws.root)


def test_a_stub_in_a_helper_is_advice(ws):
    implemented(ws)
    write(ws, FILES["Lexer"][0], "pub fn lex() -> u32 { helper() }\nfn helper() -> u32 { todo!() }\n")
    assert "stub marker 'todo!('" in code_advice(ws)["Lexer"][0]


def test_status_scans_the_advice_only_when_asked(ws, monkeypatch, capsys):
    """Read expensive code advice only for tak status --advice and REPORT.md."""
    from tak.cli.report import reportmd
    root = implemented(ws)
    write(ws, FILES["Lexer"][0], "pub fn lex() { todo!() }\n")
    s = status(ws)
    assert "advice" not in s and "units_error" not in s and s["units"]
    assert "Lexer" in status(ws, advice=True)["advice"]
    assert tak("status", "--text", "--advice", "--ws", root) == 0 and "have advice" in capsys.readouterr().out
    assert "todo!(" in reportmd.write_report(ws)                     # REPORT.md scans it itself
    monkeypatch.setattr(verify, "code_advice", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("never")))
    assert "advice" not in status(ws)                      # not called at all
    reportmd.write_report(ws)                                       # a scan that fails leaves the section empty


def test_report_says_what_the_profile_cannot_look_for(ws, monkeypatch):
    from tak.cli.report.reportmd import advice_section
    implemented(ws)
    sec = "\n".join(advice_section(ws, code_advice(ws)))
    assert "No stub marker to look for" not in sec and "Definitions not read" not in sec
    prof = ws.profile
    bare = dataclasses.replace(prof, target=dataclasses.replace(prof.target, stub_markers=[], symbols={},
                                                                 syntax={}))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: bare))
    write(ws, FILES["Lexer"][0], "pub fn lex() { todo!() }\n")
    adv = code_advice(ws)
    assert adv == {}                                    # nothing to look with: no advice, and REPORT.md says why
    sec = "\n".join(advice_section(ws, adv))
    assert "No stub marker to look for: the rust profile has no `stub_markers`." in sec
    assert "Definitions not read: the rust profile has no way to read where a name is defined" in sec
