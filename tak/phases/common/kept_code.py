"""The target code a run was started with (config keep_target_code), kept as the units' first state."""

from __future__ import annotations

import shutil

from tak.source import analyze
from tak.testing.target import tfiles


def _keep_target_code(ws) -> None:
    """Code already in the target language that the analysis keeps: into the target repo once, as it is."""
    top = ws.top
    fs = analyze.base.kept_target_code(top)
    if not fs or top.state.get("target_code_kept"):
        return

    for f in fs:
        (top.target / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(top.source / f, top.target / f)
    tfiles.snapshot(top, f"tak: keep {len(fs)} files already in the target language as they are")
    top.state["target_code_kept"] = fs
    top.save()
