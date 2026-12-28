"""The mixed build's book: where a module's mixed build (integrate) and the final wire keep their files, the tree
of the old build with the done modules' new code patched in, and the cases a module's mixed build leaves out.

The mixed build itself is run by tak/phases/modules/hybrid.py and the final check by tak/phases/modules/wire.py. What is here
is read by the measures and the delivery, which sit under them: paths, the patches applied to a fresh copy of the
source, and the rows of tak/testing/leftout.py.
"""

from __future__ import annotations

from pathlib import Path

from tak.core import git
from tak.core.util import TakError, read_json, run
from tak.run import sandbox
from tak.run.ws import Workspace
from tak.testing import leftout


def uid(ws: Workspace) -> str:
    return f"hyb.{ws.module}"


def tree(ws: Workspace) -> Path:
    return ws.top.tak / "hybrid" / "tree"


def patch_path(ws: Workspace, module: str) -> Path:
    return ws.top.tak / "modules" / module / "hybrid.patch"


def config_path(ws: Workspace) -> Path:
    return ws.tak / "integrate.json"


def idir(ws: Workspace) -> Path:
    return ws.tak / "integrate"


def git_in(repo: Path, *args: str) -> str:
    """git in a tree of tak's own (the mixed tree, the delivered repo), as tak commits everywhere (git.IDENT). Not
    git.git: what git prints comes back as printed (a patch needs its last empty line), and the failure names the
    tree."""
    r = run(["git", *git.IDENT, *args], cwd=repo)
    if r.returncode != 0:
        raise TakError(f"git {' '.join(args)} failed in {repo}: {r.stderr[-1500:]}")
    return r.stdout


def patches(ws: Workspace):
    """(module, its patch) of each done module, in order, whose patch changes something (read as it is reached)."""
    for m in ws.modules_done:
        p = patch_path(ws, m)
        if p.exists() and p.read_bytes().strip():
            yield m, p


def final_tree(top: Workspace) -> Path:
    """Every done module's patch applied to a fresh source copy: the old build with all the new code in it."""
    t = sandbox.copy(top, top.tak / "hybrid" / "final")
    for m, p in patches(top):
        r = run(["git", "apply", "--binary", str(p)], cwd=t)
        if r.returncode != 0:
            raise TakError(f"module {m}'s patch does not apply on the final tree: {r.stderr[-1500:]}")
    return t


def exclusions(ws: Workspace) -> list[dict]:
    """A module's mixed-build cases left out (answered, unanswered, weak: its baseline) and the kept suites or test
    files its config leaves out of the mixed build ("left_out"), as rows of tak/testing/leftout.py."""
    if not ws.module:
        return []
    label = f"integrate ({ws.module})"
    out = leftout.answer_rows((read_json(idir(ws) / "baseline.json", default={}) or {}).get("excluded"), "integrate",
                              label, uid(ws))
    lo = (read_json(config_path(ws), default={}) or {}).get("left_out")
    return out + [leftout.row(k, "integrate", "not_in_mixed_build", str(why), f"agent:{uid(ws)}", label)
                  for k, why in (lo.items() if isinstance(lo, dict) else [])]


def wdir(ws: Workspace) -> Path:
    return ws.top.tak / "wire"
