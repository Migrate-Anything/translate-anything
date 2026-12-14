"""What the two sides share when they ask a runner to list its tests without running them: the source's
(tak/testing/translated/sourcelist.py, the draft of a source test file's cases) and the target's (tak/testing/translated/testmap.py, a
test unit's map checked by its runner). Each side keeps its own command, its own folders and how it reads a file
that loaded; the words of a file that did not load are the same on both, and only how much of them is kept differs.
"""

from __future__ import annotations

from tak.core.util import jsonl_objects
from tak.testing.translated import junit

LIST_TIMEOUT = 1800


def lists(tl: dict | None, parsers: dict) -> bool:
    """A side's `test_list` (of its profile) names a command and a reader of its output: the kit's (`parsers`) or a
    `cmd:` one."""
    tl = tl or {}
    return bool(tl.get("cmd")) and (tl.get("parser") in parsers or str(tl.get("parser")).startswith("cmd:"))


def node_files(out: str, file_of, tail) -> tuple[list[tuple[str, dict]], dict[str, str], bool]:
    """The output of the kit's node:test lister (profiles/targets/ts/runner/list.mjs: one JSON line per file with
    its JUnit) read by file: ([(file, its JUnit read) of each file that loaded, in the output's order], {file: why it
    did not load, cut by `tail`}, whether any file's line was there). `file_of`: a line's file as the side names it."""
    loaded, failed, seen = [], {}, False
    for o in jsonl_objects(out):
        if "file" not in o:
            continue
        seen = True
        f = file_of(o["file"])
        data = junit.parse_junit(o.get("junit") or "")
        if o.get("exit") != 0 or data.get("load_errors"):
            failed[f] = tail(f"{f} did not load when its tests were listed (exit {o.get('exit')}):\n"
                             + (data.get("build_error") or "") + (o.get("stderr") or ""))
            continue
        loaded.append((f, data))
    return loaded, failed, seen
