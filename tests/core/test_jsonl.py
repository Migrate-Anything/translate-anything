"""A book written a line at a time (`.jsonl`) can end in a line cut short: a writer killed, or a full disk, stops it
mid-line, and may cut a character in two. Every reader of such a book must stand that line (tak/core/util.py
`read_jsonl`): before, `tak report` stopped with a traceback on `.tak/symbols/runs.jsonl` and on the run log's books,
and wrote no REPORT.md, at every try."""

import ast
import json

from conftest import ROOT

from tak.cli import main
from tak.cli.report import runlog
from tak.core.util import append_jsonl, json_lines, read_jsonl
from tak.driver.programs import claude_code
from tak.testing.target import symbols

CUT = b'{"key": "ab'                    # the last line, cut short
CUT_UTF8 = b'{"what": "caf\xc3'          # cut inside a two-byte character: no UTF-8


def test_a_book_keeps_the_lines_it_can_read(tmp_path):
    p = tmp_path / "book.jsonl"
    assert read_jsonl(p) == []
    p.write_bytes(b'{"a": 1}\n\n5\n["x"]\n{"b": "\xc3\xa9"}\n' + CUT_UTF8 + b"\n" + CUT)
    assert read_jsonl(p) == [{"a": 1}, {"b": "é"}]


# what Python's str.splitlines() breaks a line on besides "\n" and that JSON lets stand unescaped in a string
SEPARATORS = ("\u2028", "\u2029", "\x85")


def test_a_line_with_a_line_separator_in_its_text_is_read(tmp_path):
    """A line of a book ends at "\n" and nowhere else. A JSON writer that does not escape non-ASCII (the run log's
    books, Claude Code's and Codex's logs) leaves U+2028, U+2029 and U+0085 as they are inside a string; a reader
    that cut there read two halves that are no JSON, and the whole line was left out."""
    p = tmp_path / "book.jsonl"
    rows = [{"why": f"a{c}b", "n": i} for i, c in enumerate(SEPARATORS)]
    append_jsonl(p, *rows, ensure_ascii=False)
    assert read_jsonl(p) == rows
    assert json_lines("a\u2028b\nc\r\n\nd") == ["a\u2028b", "c\r", "", "d"]     # json.loads takes the "\r" as white space
    p.write_bytes(b'{"a": 1}\r\n{"b": 2}\r\n')                                # a book with DOS line ends
    assert read_jsonl(p) == [{"a": 1}, {"b": 2}]


def test_the_readers_of_an_agent_programs_log_read_such_a_line(tmp_path):
    """Claude Code writes its log and transcripts with such characters as they are (seen in 347 of 16,744 transcripts
    of one machine): the message that holds one must count, and the watchdog must read the newest progress line, not
    the one before it."""
    log = tmp_path / "agent.log"
    lines = [{"type": "system", "subtype": "init", "session_id": "s", "model": "m"},
             {"type": "assistant", "message": {"id": "m1", "model": "m", "usage": {"input_tokens": 3, "output_tokens": 5},
                                               "content": [{"type": "text", "text": "one\u2028two"},
                                                           {"type": "tool_use", "id": "t1", "name": "Bash",
                                                            "input": {"command": "echo \x85"}}]}}]
    log.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines))
    assert claude_code.calls(log)["tools"] == {"Bash": 1}
    progress = [{"type": "system", "subtype": "task_progress", "workflow_progress": [
        {"type": "workflow_agent", "label": "plan:A", "state": state, "error": error}]}
        for state, error in (("running", None), ("failed", "the API said\u2029no"))]
    log.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in progress))
    assert claude_code.live_agents(log)["plan:A"]["state"] == "failed"
    assert claude_code.agents(log)["plan:A"]["error"] == "the API said\u2029no"


def test_no_reader_of_json_lines_cuts_them_with_splitlines():
    """A function of tak/ that parses JSON takes its lines from tak.core.util.json_lines (or read_jsonl,
    jsonl_objects), never from str.splitlines(). ALLOWED: the functions that call both for two different texts."""
    allowed = {("tak/driver/docs.py", "codewiki_exts")}        # the first line of a script; the JSON is a whole output
    found = set()
    for f in sorted((ROOT / "tak").rglob("*.py")):
        for fn in ast.walk(ast.parse(f.read_text())):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                calls = {n.func.attr for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
                if {"splitlines", "loads"} <= calls:
                    found.add((str(f.relative_to(ROOT)), fn.name))
    assert found == allowed, sorted(found ^ allowed)


def test_report_is_written_with_a_cut_line_in_every_book(ws):
    sym = symbols.sdir(ws)
    sym.mkdir(parents=True, exist_ok=True)
    good = [{"key": k, "ok": True, "why": "", "log": None, "seconds": s, "items": 3, "at": "2026-11-26T10:00:00"}
            for k, s in (("a", 1.5), ("b", 2.0))]
    (sym / "runs.jsonl").write_bytes(b"".join(json.dumps(r).encode() + b"\n" for r in good) + CUT)
    logd = ws.tak / "runlog"
    assert (logd / "kit.jsonl").is_file()                       # `tak init` wrote it
    with open(logd / "kit.jsonl", "ab") as fh:
        fh.write(CUT)
    (logd / "waits.jsonl").write_bytes(b'{"at": "2026-11-26T10:00:00", "seconds": 5, "reason": "r", "phase": "x"}\n'
                                       + CUT_UTF8)
    assert len(symbols.runs(ws)) == 2
    assert [k["kind"] for k in read_jsonl(logd / "kit.jsonl")] == ["start"]
    ws.set_phase("done")
    assert main(["report", "--ws", str(ws.root)]) == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "## Items the target defines" in rep and "read 2 states of the code" in rep
    assert runlog.build(ws)


def test_no_reader_of_a_json_file_catches_the_decoders_own_error():
    """tak.core.util.read_json (and answer_list, read_object over it) says a broken file with NotJson: not JSON, not
    UTF-8, a folder. A `try` around one of them that catches `json.JSONDecodeError` catches none of the three: it
    names `NotJson` (or ValueError, which NotJson is)."""
    readers = {"read_json", "read_object", "answer_list"}

    def name(n) -> str:
        return n.attr if isinstance(n, ast.Attribute) else getattr(n, "id", "")
    bad = []
    for f in sorted((ROOT / "tak").rglob("*.py")):
        for node in ast.walk(ast.parse(f.read_text())):
            if not isinstance(node, ast.Try):
                continue
            reads = any(isinstance(n, ast.Call) and name(n.func) in readers for b in node.body for n in ast.walk(b))
            caught = {name(t) for h in node.handlers if h.type is not None
                      for t in (h.type.elts if isinstance(h.type, ast.Tuple) else [h.type])}
            if reads and "JSONDecodeError" in caught:
                bad.append(f"{f.relative_to(ROOT)}:{node.lineno}")
    assert not bad, f"`except json.JSONDecodeError` around the kit's JSON reader (catch NotJson): {bad}"


def test_a_command_that_meets_a_broken_file_of_the_run_says_which_and_shows_no_traceback(ws, capsys):
    """Outside a check there is no receipt to fail: the command ends as for any error the user can act on (exit 2,
    one JSON line that names the file), where it used to end in a Python traceback."""
    ws.state_path.write_text("{cut")
    assert main(["status", "--ws", str(ws.root)]) == 2
    out = json.loads(capsys.readouterr().out)
    assert not out["ok"] and out["error"].startswith(f"{ws.state_path} is not JSON: ")


def test_no_book_is_read_by_a_comprehension_of_json_loads():
    """A comprehension cannot hold a `try`: `[json.loads(x) for x in text.splitlines()]` stops at the first cut line.
    Both readers that stopped `tak report` had that shape. A book goes through tak.core.util.read_jsonl. Not covered:
    a `for` loop that calls json.loads with no `try` (the tree does not tell a reader from other code)."""
    def loads(n) -> bool:
        return isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "loads" \
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "json"
    bad = []
    for f in sorted((ROOT / "tak").rglob("*.py")):
        for node in ast.walk(ast.parse(f.read_text())):
            if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                parts = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
                if any(loads(n) for p in parts for n in ast.walk(p)):
                    bad.append(f"{f.relative_to(ROOT)}:{node.lineno}")
    assert not bad, f"json.loads in a comprehension (read a book with tak.core.util.read_jsonl): {bad}"
