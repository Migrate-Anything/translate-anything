"""A snapshot of a fake run's briefs, REPORT.md, ANALYSIS.md and DEPS.md (tak/cli/report/snapshot.py) held as golden files,
byte for byte: tests/golden/snapshot/<name>/. TAK_GOLDEN set (any value) writes them again; a person then reads the
diff in git."""
from __future__ import annotations

import difflib
import os
import re
import shutil
from pathlib import Path

from tak.cli.report import snapshot

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "snapshot"
SHOW = 80           # lines of diff shown when a file differs


def files(d: Path) -> dict[str, str]:
    return {str(p.relative_to(d)): p.read_text() for p in sorted(d.rglob("*")) if p.is_file()}


# a fake run's phases follow each other within a second or not, as the machine goes: the report lists the cost of
# each phase in the order the phases were sent (tak/cli/report/runlog.py `_dispatches`), so its items are sorted here
COST_PER_PHASE = re.compile(r"^(\| Cost per phase \| )(.*)( \|)$", re.MULTILINE)


def clock_free(text: str) -> str:
    return COST_PER_PHASE.sub(lambda m: m[1] + ", ".join(sorted(m[2].split(", "))) + m[3], text)


def same_as_golden(name: str, ws, tmp: Path, units=None, report: bool = True) -> None:
    """The snapshot of `ws` (taken into `tmp`) is the golden one of `name`. The test's own folder is a fixed word."""
    out = tmp / f"snapshot-{name}"
    snapshot.take(ws.top.root, out, extra={str(tmp): "<tmp>"}, report=report, units=units)
    got = {k: clock_free(t) if k == "REPORT.md" else t for k, t in files(out).items()}
    want_dir = GOLDEN / name
    if os.environ.get("TAK_GOLDEN"):
        shutil.rmtree(want_dir, ignore_errors=True)
        for rel, text in got.items():
            (want_dir / rel).parent.mkdir(parents=True, exist_ok=True)
            (want_dir / rel).write_text(text)
    want = files(want_dir) if want_dir.is_dir() else {}
    more, less = sorted(set(got) - set(want)), sorted(set(want) - set(got))
    changed = [k for k in sorted(set(got) & set(want)) if got[k] != want[k]]
    if more or less or changed:
        diff = []
        for k in changed:
            diff += difflib.unified_diff(want[k].splitlines(), got[k].splitlines(), f"golden/{k}", f"now/{k}",
                                         lineterm="", n=1)
        raise AssertionError(f"the words of {name} changed (TAK_GOLDEN=1 writes them again, for a change meant): "
                             f"new files {more}, gone {less}, changed {changed}\n" + "\n".join(diff[:SHOW]))
