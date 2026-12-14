"""bash with scripts/lib.sh loaded, as scripts/translate.sh loads it, and fake programs on its PATH:
how the tests run the runner's shell functions (run_driver, outside_wait, say_models...)."""

from __future__ import annotations

from pathlib import Path

from conftest import ROOT

from tak.core.util import PLUGIN_ROOT


def fake_bin(tmp_path: Path, programs: dict[str, str]) -> Path:
    """tmp_path/bin with each program ({name: text}) in it, runnable."""
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    for name, text in programs.items():
        (bin_ / name).write_text(text)
        (bin_ / name).chmod(0o755)
    return bin_


def lib_sh(script: str, *, strict: bool = True, log: str | None = "", die: bool = False) -> list[str]:
    """The command line of bash running `script` after scripts/lib.sh and its runner_init, as translate.sh starts.
    `log`: each line the shell functions log is the rest of the line after this prefix, with no time (None: lib.sh's
    own `log`, stamped); `die`: it says `DIE: <why>` instead of lib.sh's; `strict`: `set -euo pipefail` first, as
    translate.sh does."""
    return ["bash", "-c", ("set -euo pipefail; " if strict else "") + f"source {ROOT}/scripts/lib.sh; runner_init; "
            + (f'log() {{ echo "{log}$*"; }}; ' if log is not None else "")
            + ('die() { echo "DIE: $*"; exit 1; }; ' if die else "") + script]


def watch_tak(first: str = "") -> str:
    """The real tak, but a watchdog that only waits for the driver (its poll is a minute); `first`: a line it runs
    when it is asked to watch."""
    return f"""#!/usr/bin/env bash
if [[ $1 == watch ]]; then
{f"  {first}{chr(10)}" if first else ""}  while [[ $# -gt 0 && $1 != --pid ]]; do shift; done
  while kill -0 "$2" 2>/dev/null && [[ $(ps -o stat= -p "$2") != Z* ]]; do sleep 0.1; done
  echo '{{"why": "exited"}}'; exit 0
fi
exec {PLUGIN_ROOT}/bin/tak "$@"
"""
