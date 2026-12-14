"""How big the briefs of a run are: nothing else measures it.

`tak brief` books the bytes of each brief it prints (`.tak/runlog/briefs.jsonl`), the one place every brief leaves
the kit, for any driver. REPORT.md shows them by phase, with how many were over CUT: an outcome measure for a person
to read, never a gate. A person's own `tak brief` is counted too, and a clone's book starts with the original's lines.
"""
from __future__ import annotations

import statistics
from pathlib import Path

from tak.core.util import now, read_jsonl
from tak.driver.journal import append

CUT = 30_000         # bytes: past this the agent's shell tool cuts what a command prints, and the agent reads a saved
                     # file instead (seen on 10,081 briefs of 93 runs: the largest whole one 29,986, the smallest cut
                     # one 30,002). A fact of the tool, the same for every repo.


def path(ws) -> Path:
    return ws.top.tak / "runlog" / "briefs.jsonl"


def book(ws, phase: str, uid: str, text: str) -> None:
    with ws.top.lock("briefs"):
        append(path(ws), {"at": now(), "phase": phase, "unit": uid, "module": ws.module or "",
                           "bytes": len(text.encode())})


def rows(ws) -> list[dict]:
    return [r for r in read_jsonl(path(ws)) if isinstance(r.get("bytes"), int)]


def report_section(ws) -> list[str]:
    """REPORT.md: the briefs' sizes by phase (a round's number left out). Nothing when none was booked."""
    by: dict[str, list[int]] = {}
    for r in rows(ws):
        by.setdefault(str(r.get("phase", "")).rstrip("0123456789"), []).append(r["bytes"])
    if not by:
        return []
    over = sum(1 for v in by.values() for b in v if b > CUT)
    out = ["## Brief sizes", "",
           (f"What `tak brief` printed, in bytes (`.tak/runlog/briefs.jsonl`; every print is counted, a clone's book "
            f"starts with the original's). A brief over {CUT} bytes is cut by the agent's shell tool, and the agent "
            f"reads a saved file instead: {over} of {sum(map(len, by.values()))} here."), "",
           "| phase | briefs | median | largest | over the cut |", "|---|---|---|---|---|"]
    for ph, v in sorted(by.items(), key=lambda kv: (-statistics.median(kv[1]), kv[0])):
        out.append(f"| {ph} | {len(v)} | {int(statistics.median(v))} | {max(v)} | {sum(1 for b in v if b > CUT)} |")
    return out + [""]
