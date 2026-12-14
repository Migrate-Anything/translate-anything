"""Each unit's scratch folder and the files agents leave outside it (tak/run/scratch.py; no LLM)."""

import os
import re
import time
from pathlib import Path

from conftest import ROOT, hand_in

from tak.run import scratch


def test_tak_names_cover_what_the_code_writes():
    """Every name the kit writes (or documents) right under a workspace's .tak/ is known, so a stray check never
    calls tak's own record a stray. A new record under .tak/ must be added to scratch.TAK_NAMES."""
    found = set()
    for p in [*(ROOT / "tak").rglob("*.py"), ROOT / "hooks" / "guard.py", *(ROOT / "scripts").glob("*.sh")]:
        t = p.read_text()
        found |= set(re.findall(r"(?<!~/)\.tak/([A-Za-z0-9_.-]+)", t))
        found |= set(re.findall(r"\btak ?/ ?[\"']([A-Za-z0-9_.-]+)[\"']", t))
    found = {n.rstrip(".") for n in found if not n.startswith("<")} - {"", "workspaces.json"}   # ~/.tak: the registry
    assert found - scratch.TAK_NAMES == set()


def test_what_only_tak_writes_is_a_name_tak_knows():
    """hooks/guard.py and the stray check read one list (tak/core/owned.py): each path only tak writes sits under a
    name that may be under .tak/ (or under a module's folder)."""
    from tak.core import owned
    tops = {p.split("/", 1)[0] for p in owned.PROTECTED}
    assert tops - owned.NAMES - owned.MODULE_NAMES == set()
    assert owned.protected("source_lock.json") and owned.protected("kept/s/baseline.json")
    assert not owned.protected("recipes/draft/target.json") and not owned.protected("review/draft/x.json")
    # the delivery's records are tak's, but for the files the deliverer wrote, kept for a fix loop that runs again
    assert all(owned.protected(f"deliver/{x}") for x in ("placed.json", "code_bugs.json", "build.json", "baseline/m.json",
                                                         "overlay/overlay.json", "overlay/x", "round/tree/a"))
    assert not owned.protected("deliver/overlay/files/CMakeLists.txt") and not owned.protected("deliver/overlay/files/a/b")


def test_the_guard_denies_the_source_lock_and_fails_closed(ws, tmp_path):
    """The guard trusts .tak/source_lock.json to know whether the source is locked, so an agent may not write it.
    And when the guard cannot load the list of tak's own files, it denies every write under .tak/: a hook that
    fails lets the tool call through."""
    import json
    import subprocess
    import sys

    from helpers.acceptance import guard_says
    assert guard_says(ws, ws.tak / "source_lock.json") == "deny"
    assert guard_says(ws, ws.tak / "plan" / "ROOT.json") == "allow"
    r = subprocess.run([sys.executable, str(ROOT / "hooks" / "guard.py")],
                       input=json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(ws.tak / "plan" / "x")},
                                         "cwd": str(ws.root)}),
                       capture_output=True, text=True, check=False,
                       env={"TAK_REGISTRY": os.environ["TAK_REGISTRY"], "CLAUDE_PLUGIN_ROOT": str(tmp_path),
                            "PATH": "/usr/bin:/bin"})
    assert "did not load" in r.stdout and r.returncode == 0


def _old(p: Path, secs=3600):
    t = time.time() - secs
    os.utime(p, (t, t))


def test_a_unit_fails_on_files_it_left_and_its_folder_goes_when_it_passes(ws):
    (ws.root / "notes.txt").write_text("the user's, from before the run")
    _old(ws.root / "notes.txt")
    d = scratch.start(ws, "implement", "parser/impl")
    assert d == ws.root / ".scratch" / "implement.parser_impl" and d.is_dir()
    assert str(d) in scratch.brief_section(ws, "implement", "parser/impl")
    (d / "try.c").write_text("int main(){}")                 # in its own folder: fine
    (ws.tak / "tests").mkdir(exist_ok=True)                  # tak's own record: fine
    (ws.tak / "c_out1.txt").write_text("1")                  # Stray files outside the unit's scratch folder.
    (ws.root / "verify_x").mkdir()
    (ws.root / "verify_x" / ";").write_text("")
    ws.write_receipt("implement", "parser/impl", True, {"errors": []})
    r = scratch.after_verify(ws, "parser/impl", {"ok": True, "errors": []})
    assert not r["ok"] and ".tak/c_out1.txt" in r["errors"][0] and "verify_x" in r["errors"][0]
    assert "notes.txt" not in r["errors"][0] and str(d) in r["errors"][0]
    rc = ws.receipt("implement", "parser/impl")
    assert rc["ok"] is False and "verify_x" in rc["errors"][-1]
    # the agent moves them into its folder: it passes, the folder goes, the try is over
    (ws.tak / "c_out1.txt").rename(d / "c_out1.txt")
    (ws.root / "verify_x").rename(d / "verify_x")
    r = scratch.after_verify(ws, "parser/impl", {"ok": True})
    assert r == {"ok": True} and not d.exists()
    assert scratch._units(ws)["implement.parser_impl"]["ended"]
    # verified again by hand after that, or a unit that never read its brief through tak: not judged
    (ws.root / "late.txt").write_text("x")
    assert scratch.after_verify(ws, "parser/impl", {"ok": True}) == {"ok": True}
    assert scratch.after_verify(ws, "nobody", {"ok": False}) == {"ok": False}
    # a new try of the unit begins anew (late.txt is older than it)
    _old(ws.root / "late.txt", 10)
    scratch.start(ws, "review", "parser/impl")
    assert scratch.after_verify(ws, "parser/impl", {"ok": True})["ok"]


def test_the_folder_stays_while_the_agent_works_and_goes_when_it_is_back(ws):
    """Keep scratch folders while agents are still running; remove them only after a passing unit returns."""
    from tak.driver import dispatch
    dispatch.start(ws, "tests", "L9", ["difftest.source", "kept.tests"], Path("swarm.js"))
    d = scratch.start(ws, "tests", "difftest.source")
    k = scratch.start(ws, "tests", "kept.tests")
    (d / "verify6.out").write_text("ok\n")
    ws.write_receipt("tests", "difftest.source", True, {"errors": []})
    assert scratch.after_verify(ws, "difftest.source", {"ok": True})["ok"]
    assert (d / "verify6.out").exists()                       # still at work: still its folder
    (d / "verify6.out").write_text("ok\nDONE rc=0\n")          # the line it waits for lands
    hand_in(ws, "L9")
    assert not d.exists() and scratch._units(ws)["tests.difftest.source"]["ended"]
    assert k.is_dir() and not scratch._units(ws)["tests.kept.tests"].get("ended")   # back, not passed: kept
    # a settle after that (no agent at work) passes it: its folder goes then
    ws.write_receipt("tests", "kept.tests", True, {"errors": []})
    assert scratch.after_verify(ws, "kept.tests", {"ok": True})["ok"] and not k.exists()


def test_two_units_at_work_pin_nothing_and_the_dispatch_moves_it(ws):
    from tak.driver import dispatch
    rec = dispatch.start(ws, "implement", "L7", ["a", "b"], Path("swarm.js"))
    scratch.start(ws, "implement", "a")
    scratch.start(ws, "implement", "b")
    (ws.root / ".scratch" / "chunk.h").write_text("")       # the driver's folder: a relative path after a failed cd
    (ws.root / "probe.c").write_text("")
    r = scratch.after_verify(ws, "a", {"ok": True})
    assert r["ok"]                                         # b was at work too: not pinned on a
    assert [str(p.relative_to(ws.root)) for p, _ in scratch.strays(ws)] == [".scratch/chunk.h", "probe.c"]
    out = hand_in(ws, "L7")
    assert sorted(out["strays"]) == [".scratch/chunk.h", "probe.c"] and not (ws.root / "probe.c").exists()
    assert (ws.root / ".scratch" / "strays" / "L7" / "probe.c").exists()
    assert (ws.root / ".scratch" / "strays" / "L7" / ".scratch__chunk.h").exists()
    assert any("2 files agents left outside their scratch folders" in n["msg"] for n in ws.state["notes"])
    assert scratch.strays(ws) == [] and rec["label"] == "L7"


def test_brief_and_verify_on_the_command_line(ws, capsys):
    from tak.cli import main
    main(["brief", "analyze", "analyze", "--ws", str(ws.root)])
    text = capsys.readouterr().out
    d = ws.root / ".scratch" / "analyze.analyze"
    assert "## Scratch folder" in text and str(d) in text and d.is_dir()
    (ws.root / "scan.txt").write_text("")
    main(["verify", "analyze", "analyze", "--ws", str(ws.root)])
    out = capsys.readouterr().out
    assert '"ok": false' in out and "scan.txt" in out
    # Resolve a unit from its receipt even when the command arguments omit its ID, then check and close scratch files.
    main(["verify", "analyze", "--ws", str(ws.root)])
    assert "scan.txt" in capsys.readouterr().out
    assert ".scratch/" in (ws.root / ".gitignore").read_text()
