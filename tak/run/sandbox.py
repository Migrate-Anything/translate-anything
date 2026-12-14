"""Copy the code to a place tak may write in, and run a command of the repo there.

The tools every measure that builds or runs the old or the new code shares: a kept suite's baseline and rounds
(tak/testing/kept.py, kepttarget.py), the mixed build (tak/phases/modules/hybrid.py), the delivery (tak/testing/deliver/install.py), the
difftest harness, the acceptance cases, the generated code and the final check. `copy` makes a writable copy (the
source's files are read-only while it is locked), `env` is what a command of the repo is given, `sh` runs one in a
process group of its own, `drop` removes a copy again, `jobs` says how many cases run at once. Nothing here knows what a
case is: that is each measure's.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

from tak.core.util import case_memory_auto, rmtree, run_case, run_proc, size_bytes
from tak.run.ws import Workspace


def copy(ws: Workspace, dest: Path, src: Path | None = None, ignore=None) -> Path:
    """A fresh, writable copy of the source, or of `src` (the source's files are read-only while it is locked);
    `ignore` as shutil.copytree's (default: .git). Each file is made writable as it is copied (its time stays: a
    build's writes show by it, analyze old_build_writes); the folders after, as copytree gives each its source's
    mode once its files are in. Links stay as they are."""
    def put(s, d):
        shutil.copy2(s, d)
        os.chmod(d, os.stat(d).st_mode | stat.S_IWUSR)
    drop(dest)
    shutil.copytree(src or ws.source, dest, ignore=ignore or shutil.ignore_patterns(".git"), symlinks=True,
                    copy_function=put)
    for dp, _dns, _fns in os.walk(dest):
        os.chmod(dp, os.stat(dp).st_mode | stat.S_IWUSR)
    return dest


def target_dir(ws: Workspace) -> Path:
    """The target's build folder (target.toml out_dir, or where its out_dir_env variable points)."""
    t = ws.profile.target
    return Path((os.environ.get(t.out_dir_env) if t.out_dir_env else "") or ws.target / t.out_dir)


SUITE_DIR_ENV = "TAK_SUITE_DIR"
# Describe the folders available to kept-suite and mixed-build commands, including distinct build and repo paths.
ENV_WORDS = ("`$TAK_TARGET`: the target repo (the new code and the layer's own files, as written there); "
             "`$TAK_TARGET_DIR`: the folder the target's build writes into (a built library or program, never a "
             "file someone wrote); a kept suite's command also gets `$TAK_SUITE_DIR`, the suite's own folder")


def env(ws: Workspace, side: str, sdir: Path | None = None) -> dict:
    """The env of a suite's command; `sdir`: the suite's folder (suite_dir), given to every kept suite's command
    wherever tak builds its copy."""
    return {**os.environ, "TAK_SIDE": side, "TAK_TARGET": str(ws.target), "TAK_TARGET_DIR": str(target_dir(ws)),
            **({SUITE_DIR_ENV: str(sdir)} if sdir is not None else {})}


def sh(cmd: str, cwd: Path, env: dict, timeout: float = 3600, stdin: str | None = None, reap: bool = False) -> dict:
    """A command of the repo, in a process group of its own (util.run_proc); `reap` for a test case (util.run_case),
    whose bytes are kept exactly (raw: tak/core/octets.py; with errors="replace" an old `\x80` and a new U+FFFD were
    equal)."""
    if reap:
        return run_case(["sh", "-c", cmd], cwd=cwd, env=env, timeout=timeout, input=stdin)
    try:
        r = run_proc(["sh", "-c", cmd], cwd=cwd, env=env, input=stdin, timeout=timeout, errors="replace")
        return {"stdout": r.stdout, "stderr": r.stderr, "exit_code": r.returncode}
    except subprocess.TimeoutExpired:
        return {"stdout": "", "stderr": f"timeout after {timeout}s", "exit_code": "timeout"}


def jobs(ws: Workspace) -> int:
    """Cases run at the same time (config tests.jobs; 0: one per CPU)."""
    n = int(ws.config.get("tests", {}).get("jobs", 0) or 0)
    return n if n > 0 else (os.cpu_count() or 4)


def case_memory(ws: Workspace) -> int:
    """Bytes of memory one test case may hold (config tests.case_memory; auto: util.case_memory_auto by `jobs`; 0:
    no cap). A value that does not read as a size is auto (tak init refuses one: config.value_error)."""
    v = ws.config.get("tests", {}).get("case_memory", "auto")
    n = None if v == "auto" else size_bytes(v)
    return case_memory_auto(jobs(ws)) if n is None else n


def drop(d: Path) -> None:
    """Remove a copy tak built (its files may be read-only: a locked source's copy)."""
    if d.exists():
        for p in [d, *d.rglob("*")]:
            if not p.is_symlink():
                p.chmod(p.stat().st_mode | stat.S_IWUSR)
        rmtree(d)
