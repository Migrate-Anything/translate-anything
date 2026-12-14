"""The small shared helpers of tak/core/util.py that read and write files: each writes the bytes the hand-written
copies they took the place of wrote, so a run's books keep their shape."""

import hashlib
from pathlib import Path

import pytest

from tak.core import checks, octets
from tak.core.util import (
    NotJson,
    TakError,
    answer_list,
    append_jsonl,
    file_sha,
    json_sha,
    jsonl_objects,
    mtime,
    one_line,
    read_json,
    read_object,
    round_numbers,
    write_atomic,
)


def test_the_objects_of_a_program_output_skip_what_is_no_object():
    out = 'starting\n{"file": "a.js", "exit": 0}\n[1]\n{"cut": \n  {"b": 2}\n'
    assert jsonl_objects(out) == [{"file": "a.js", "exit": 0}, {"b": 2}]
    assert jsonl_objects("") == []


def test_a_line_is_added_to_a_book_as_it_was_written_by_hand(tmp_path):
    p = tmp_path / "a" / "b" / "book.jsonl"
    append_jsonl(p, {"w": "café"})
    append_jsonl(p, {"w": "café"}, {"n": 1}, ensure_ascii=False)
    assert p.read_bytes() == b'{"w": "caf\\u00e9"}\n{"w": "caf\xc3\xa9"}\n{"n": 1}\n'


def test_a_book_is_made_with_no_line_too(tmp_path):
    p = tmp_path / "found.jsonl"
    append_jsonl(p)
    assert p.is_file() and p.read_bytes() == b""


def test_a_file_is_put_in_place_whole_as_text_or_bytes(tmp_path):
    p = tmp_path / "new" / "f.json"
    write_atomic(p, "é\n")
    assert p.read_bytes() == b"\xc3\xa9\n"
    write_atomic(p, b"\x00\xff")
    assert p.read_bytes() == b"\x00\xff"
    assert [x.name for x in p.parent.iterdir()] == ["f.json"]


def test_a_write_that_fails_leaves_no_temp_file(tmp_path):
    p = tmp_path / "f.txt"
    with pytest.raises(TypeError):
        write_atomic(p, 5)
    assert list(tmp_path.iterdir()) == []


def test_the_list_of_an_answer_keeps_its_objects_and_is_none_when_the_file_has_no_such_list(tmp_path):
    p = tmp_path / "roles.json"
    assert answer_list(p, "entries") is None
    for text in ("[1]", '{"entries": {"a": 1}}', '{"other": []}'):
        p.write_text(text)
        assert answer_list(p, "entries") is None
    p.write_text('{"entries": [{"path": "a"}, "b", 3, {"path": "c"}]}')
    assert answer_list(p, "entries") == [{"path": "a"}, {"path": "c"}]
    p.write_text("{cut")
    with pytest.raises(ValueError):
        answer_list(p, "entries")


BROKEN = {"cut short": lambda p: p.write_text("{cut"), "empty": lambda p: p.write_text(""),
          "not UTF-8": lambda p: p.write_bytes(b"\xff\xfe{}"), "a folder": lambda p: p.mkdir()}


@pytest.mark.parametrize("how", sorted(BROKEN))
def test_a_file_that_is_there_and_does_not_read_as_json_is_one_error_that_names_the_file(tmp_path, how):
    """Each of these was another error of Python's (JSONDecodeError, UnicodeDecodeError, IsADirectoryError, the last
    even with a `default`), none of which named the file. Now one, NotJson: a ValueError, so every reader that
    already caught a broken file still does; not a TakError, so a reader that takes "TakError" as "the file is not
    there yet" does not take a broken file for a missing one."""
    p = tmp_path / "answer.json"
    BROKEN[how](p)
    for read in (lambda: read_json(p), lambda: read_json(p, default={}), lambda: read_json(p, default=None),
                 lambda: read_object(p), lambda: read_object(p, default={}), lambda: answer_list(p, "entries")):
        with pytest.raises(NotJson) as e:
            read()
        assert e.value.path == p and e.value.why and str(e.value) == f"{p} is not JSON: {e.value.why}"
        assert isinstance(e.value, ValueError) and not isinstance(e.value, TakError)


def test_a_file_read_as_an_object_that_holds_another_value_is_the_same_error(tmp_path):
    p = tmp_path / "config.json"
    with pytest.raises(TakError, match="missing file"):
        read_object(p)
    assert read_object(p, default={}) == {} and read_object(p, default=None) is None
    for text in ("[1]", '"a"', "3", "null"):
        p.write_text(text)
        with pytest.raises(NotJson) as e:
            read_object(p, default={})
        assert str(e.value) == f"{p} must hold one JSON object" and e.value.path == p
    p.write_text('{"a": 1}')
    assert read_object(p) == read_object(p, default={}) == {"a": 1}


def test_an_answer_that_is_not_there_or_no_json_fails_the_unit_with_the_words_it_had(ws):
    p = ws.tak / "review" / "b1.json"
    ans, rec = ws.read_answer("review", "b1", p)
    assert ans is None and not rec["ok"] and rec["errors"] == [f"write your answer to {p}"]
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{cut")
    ans, rec = ws.read_answer("review", "b1", p)
    assert ans is None and not rec["ok"] and rec["errors"][0].startswith(f"{p} is not JSON: ")
    p.write_text('{"a": 1}')
    assert ws.read_answer("review", "b1", p) == ({"a": 1}, None)


def test_a_json_digest_is_the_one_the_hand_written_copies_gave():
    """The digests are kept in a run's books (corpus keys, case and answer hashes, receipts): pinned from the
    hand-written expressions of each kind of caller before they were moved here."""
    obj = {"b": [1, "café", None], "a": {"z": 1.5, "y": True}}
    assert json_sha(obj) == "aa23aec943e404fbabfe4a5516992205d8d991a6f6cf24f5497c3e21e345c308"
    assert json_sha({**obj, "p": Path("/x")}, 16, default=str) == "bededcf6a9e33cca"
    assert json_sha({"o": octets.decode(b"caf\xc3\xa9 \xff")}, 24, ensure_ascii=False) == "07cfef435d61dc7db9a58d38"
    assert json_sha({"b": 1, "a": 2}, 16, alg="sha1", sort_keys=False) == "b6ebf63d155d4925"
    assert json_sha({"b": 1, "a": 2}, 16, alg="sha1") == "bfb36f31854e70b4"


def test_a_file_digest_reads_a_big_file_whole(tmp_path):
    p = tmp_path / "big"
    data = bytes(range(256)) * ((3 << 20) // 256 + 7)
    p.write_bytes(data)
    assert file_sha(p) == hashlib.sha256(data).hexdigest()
    assert file_sha(p, 16) == hashlib.sha256(data).hexdigest()[:16]


def test_the_mtime_of_a_file_that_is_not_there_is_zero(tmp_path):
    p = tmp_path / "x"
    assert mtime(p) == 0
    p.write_text("a")
    assert mtime(p) == p.stat().st_mtime_ns > 0


def test_a_check_adds_its_error_and_a_lint_check_only_its_advice():
    probs: list = []
    with checks.capture() as advice:
        checks.add(probs, None, "decisions.shape", "n1", "must be a list")
        checks.add(probs, None, "decisions.used", "n1", "list the ids")
    assert probs == ["[decisions.shape] must be a list"] and probs[0].check == "decisions.shape"
    assert [a["text"] for a in advice] == ["[decisions.used] list the ids"]


def test_a_text_is_put_on_one_line_and_cut():
    assert one_line("  a\n\tb  c ") == "a b c"
    assert one_line("a  b c", 3) == "a b"
    with pytest.raises(AttributeError):
        one_line(None)


def test_the_rounds_of_a_folder_are_its_numbered_files_in_order(tmp_path):
    assert round_numbers(tmp_path / "none", "results") == []
    for name in ("results_10.json", "results_2.json", "results_0.json", "final_1.json", "results_x.json",
                 "results_.json", "results_1_0.json", "results_-1.json", "results_\u00b2.json", "results_3.txt"):
        (tmp_path / name).write_text("{}")
    assert round_numbers(tmp_path, "results") == [0, 2, 10]
    assert round_numbers(tmp_path, "final") == [1]


def test_a_file_tak_puts_in_place_whole_is_written_under_a_name_the_frozen_scan_knows(ws, monkeypatch):
    """env.sh and the kept rows of the source check are put in place whole (a temp file renamed over the real one),
    as every JSON file of tak's is. One name for all such temp files: the one the scan of the frozen files reads
    as "a file being written" (frozen._busy), and none is left behind by a write that fails."""
    import os

    from tak.driver import frozen
    from tak.run import env
    from tak.testing.diff import difftest
    seen, real = [], os.replace

    def replace(src, dst):
        seen.append((Path(src).name, Path(dst).name))
        return real(src, dst)
    monkeypatch.setattr(os, "replace", replace)
    difftest.rows_path(ws).parent.mkdir(parents=True, exist_ok=True)
    env.write_sh(ws)
    difftest._rows_keep(ws, "k", {"a": '{"id": "a"}'})
    seen = [(s, d) for s, d in seen if d in ("env.sh", "source_check.json.rows")]
    assert [d for _, d in seen] == ["env.sh", "source_check.json.rows"]
    assert all(frozen._busy(s) for s, _ in seen), seen
    assert env.sh_path(ws).read_text().startswith("# written by tak")
    assert difftest.rows_path(ws).read_text() == '{"key": "k"}\n{"id": "a"}\n'

    def fails(src, dst):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", fails)
    for write in (lambda: env.write_sh(ws), lambda: difftest._rows_keep(ws, "k", {})):
        with pytest.raises(OSError):
            write()
    left = sorted(f.name for d in (env.sh_path(ws).parent, difftest.rows_path(ws).parent) for f in d.iterdir())
    assert not [n for n in left if n.endswith(".tmp") or n.startswith(".env.sh")], left
