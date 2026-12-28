"""The form a fix loop's master hands in for the cases it leaves failing (tak/phases/common/master.py): its
format text (`tak schema left`), how it is read, and which group a failing case belongs to. What the kinds do to the
loop is the master's check."""

from __future__ import annotations

import json
from fnmatch import fnmatchcase
from pathlib import Path

from tak.core.util import one_line

FORM = "left.json"
OWN = ("code", "measure")                       # kinds of cause that are the master's to fix: the loop goes on
STAY = ("outside", "platform", "old_code")      # kinds nothing the master may change makes pass: the case may stay
KINDS = (*OWN, *STAY)
NO_GROUP = "(no group)"

SCHEMA = """\
# left.json: the cases you leave failing, by cause

{"groups": [
  {"kind": "code", "why": "the reader of version 2 tables is not written yet",
   "keys": ["diff:dump-v2", "kept:root:Tests/tables_test.py::*v2*"]},
  {"kind": "outside", "why": "the rule deletes a folder the build needs", "file": "/abs/path/of/the/rule/file",
   "keys": ["contract:build"]}
]}

One group for each cause. Every case that fails in the last round you measured belongs to one group.

- `keys`: the keys of the cases, as `tak check failing <n>` prints them. A key may be a pattern (`*` stands for any
  text); a case named in full in one group is that group's, else it is the first group's whose pattern fits it.
- `why`: what keeps these cases from passing, in a sentence or two. It is printed in the report beside each case.
- `kind`: whose the cause is. One of:
  - `code`: the new code is wrong, or a part of the old program is not in it yet.
  - `measure`: the measure's own files are wrong or not finished: a case, a command, a test file, the layer that
    lets the old tests reach the new code.
  - `outside`: the cause is in a file you may not change. Name it in `file` (an absolute path); a file you may
    change is not one.
  - `platform`: the case needs something this machine does not have.
  - `old_code`: the old code does not give the recorded answer every time, or fails the case itself.
- A case under `code` or `measure`, or in no group, is yours to make pass: the check fails while one is left, and
  the loop goes on. A case may stay only under `outside`, `platform` or `old_code`.
"""


def read_form(p: Path) -> tuple[list[dict], list[str]]:
    """The form `p` (SCHEMA): (its groups, what is wrong with it, each in a sentence). A group that cannot be read is
    left out of the groups and named in the problems."""
    try:
        raw = json.loads(p.read_text(errors="replace"))
    except (OSError, ValueError) as e:
        return [], [f"it is not JSON ({e})"]
    gs = raw.get("groups") if isinstance(raw, dict) else None
    if not isinstance(gs, list):
        return [], ['it has no `groups` (a list of {"kind", "why", "keys"})']
    out, bad = [], []
    for i, g in enumerate(gs):
        if not isinstance(g, dict):
            bad.append(f"groups[{i}] is not an object")
            continue
        keys = g.get("keys")
        if g.get("kind") not in KINDS:
            bad.append(f"groups[{i}]: `kind` is one of {', '.join(KINDS)}, not {g.get('kind')!r}")
        elif not (isinstance(keys, list) and keys and all(isinstance(k, str) and k for k in keys)):
            bad.append(f"groups[{i}]: `keys` is a list of case keys (or patterns), not empty")
        elif not (isinstance(g.get("why"), str) and g["why"].strip()):
            bad.append(f"groups[{i}]: `why` says what keeps its cases from passing")
        elif g["kind"] == "outside" and not (isinstance(g.get("file"), str) and g["file"].strip()):
            bad.append(f"groups[{i}]: a group of kind `outside` names the file the cause is in (`file`)")
        else:
            out.append({"kind": g["kind"], "why": one_line(g["why"]), "keys": list(keys),
                        **({"file": g["file"].strip()} if g.get("file") else {})})
    return out, bad


def group_of(groups: list[dict], keys: list[str]) -> dict[str, dict]:
    """Each failing case's group: the one that names its key in full, else the first whose pattern fits it. A case
    of no group is not in the answer."""
    full = {k: g for g in reversed(groups) for k in g["keys"]}
    out = {}
    for k in keys:
        if g := full.get(k) or next((g for g in groups if any(fnmatchcase(k, p) for p in g["keys"])), None):
            out[k] = g
    return out
