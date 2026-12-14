"""A draft of where a failure's cause may be: the units whose words are nearest the failure's.

Deterministic TF-IDF over each unit's "profile text" (source module docs, plan, contract, file paths): `Router.rank`.
A build error is first read for the files its errors name (`by_files`): when they are one unit's, that unit is the
candidate. A fact of the run can name the unit of a key or of a pattern of keys (`add_hint`: the tests of a
dependency's facade are its unit's); it goes before the draft. Each candidate says where it comes from (`by`:
"tfidf", "files", "hint"; the places that pick a unit from another fact of the run set their own: the export layer,
a case's `covers`, the mixed build's unit).

It is a hint and nothing more. The failing cases of a round carry their candidates (tak/testing/rounds.py items), and
the brief of the agent that owns the fix loop shows them as "a place to start reading" (tak/phases/common/brief_master.py, the hint
`fix.owners`). No rule sends a failure to a unit by it. Before, the first candidate was the unit whose fixer got the
failure, and a failure-router agent answered the ones the draft was unsure of.
"""

from __future__ import annotations

import fnmatch
import math
import re
from collections import Counter
from functools import cached_property

from tak.core.util import keywords, read_json, write_json
from tak.run import build, hints
from tak.run.ws import Workspace
from tak.source.tree import ModuleTree, component_file
from tak.units.plan import (
    _plan_sig,
    build_units,
    load_sidecar,
    unit_files,
)

_INDEX: dict = {}


def _stats(paths) -> tuple:
    """(path, its time) of each file: what the index read, so a change makes a new one."""
    out = []
    for p in paths:
        try:
            out.append((str(p), p.stat().st_mtime_ns))
        except OSError:
            out.append((str(p), None))
    return tuple(out)


def _dir_stats(d) -> tuple:
    try:
        return _stats(sorted(e for e in d.iterdir() if e.is_file()))
    except OSError:
        return ()


def _vec(idf: dict, counts: Counter) -> dict[str, float]:
    v = {w: (1 + math.log(c)) * idf.get(w, 1.0) for w, c in counts.items()}
    norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
    return {w: x / norm for w, x in v.items()}


def _make_index(ws: Workspace, tree: ModuleTree, units) -> tuple[dict, dict]:
    """(idf, a vector per unit) over each unit's text: its id, node, summary and files, its node's page, plan and
    contract, its target_module, and the names of the code it translates."""
    docs: dict[str, Counter] = {}
    by_file: dict[str, list[str]] = {}
    for c in tree.graph if units else ():
        by_file.setdefault(component_file(c), []).append(c)
    for u in units:
        parts = [u.id, u.node, u.summary, " ".join(u.owned_files)]
        for p in (tree.doc_path(u.node), ws.plan_md(u.node), ws.contract_md(u.node)):
            if p.exists():
                parts.append(p.read_text(errors="replace")[:60000])
        sc = load_sidecar(ws, u.node) or {}
        parts.append(sc.get("target_module", ""))
        # component symbol names are strong signals
        mine = unit_files(ws, tree, u)       # the code the unit translates; else its node's
        parts.extend(c.split("::")[-1] for c in ([c for f in mine for c in by_file.get(f, ())] if mine
                                                 else tree.subtree_components(u.node)))
        docs[u.id] = Counter(keywords(" ".join(parts)))
    n = max(1, len(docs))
    df: Counter = Counter()
    for c in docs.values():
        df.update(set(c))
    idf = {w: math.log((1 + n) / (1 + d)) + 1 for w, d in df.items()}
    return idf, {uid: _vec(idf, c) for uid, c in docs.items()}


class Router:
    """Ranks the units of the plan for a failure's text."""

    def __init__(self, ws: Workspace, tree: ModuleTree):
        self.ws = ws
        self.tree = tree
        units = build_units(ws, tree)
        self.all_units = units
        # a plan whose code all sits in integration files (e.g. a one-module repo) has no impl units
        self.units = [u for u in units if u.kind == "impl"] or units
        self.hints = self._load_hints()

    @cached_property
    def _index(self) -> tuple[dict, dict]:
        ws, tree = self.ws, self.tree
        docs = ws.source_docs
        key = (str(ws.tak), tuple(u.id for u in self.units), _plan_sig(ws), _dir_stats(ws.tak / "plan" / "contracts"),
               _dir_stats(ws.tak / "owners"), _dir_stats(docs / "temp" / "dependency_graphs"),
               _stats([docs / "module_tree.json", *(tree.doc_path(u.node) for u in self.units),
                       *(ws.plan_md(u.node) for u in self.units)]))
        if key not in _INDEX:
            if len(_INDEX) >= 8:
                _INDEX.clear()
            _INDEX[key] = _make_index(ws, tree, self.units)
        return _INDEX[key]

    def _load_hints(self) -> dict:
        """A file that cannot be read is set aside (`.bad`), never a dead end."""
        try:
            return read_json(self.hints_path, default={})
        except ValueError:
            self.hints_path.replace(self.hints_path.with_suffix(".json.bad"))
            return {}

    @property
    def hints_path(self):
        return self.ws.tak / "routing_hints.json"

    def _hint_entry(self, key: str):
        """The hint for this failure key (exact key first, then `*` patterns): (unit, the hint as stored), or None."""
        ids = {u.id for u in self.units} | {u.id for u in self.all_units if u.kind == "int"}
        if key in self.hints and hint_unit(self.hints[key]) in ids:
            return hint_unit(self.hints[key]), self.hints[key]
        for pat, h in self.hints.items():        # pattern hints (e.g. every test of one dependency facade)
            if "*" in pat and hint_unit(h) in ids and fnmatch.fnmatchcase(key, pat):
                return hint_unit(h), h
        return None

    def hinted(self, key: str | None) -> list[dict]:
        """[the hint's candidate], or []."""
        e = self._hint_entry(key) if key else None
        return [{"unit": e[0], "score": 1.0, "hint": True, "by": "hint"}] if e else []

    def add_hint(self, key: str, unit: str) -> None:
        """A fact of the run names the unit of a failure key (`*`: a pattern over keys): the tests of a dependency
        facade are its unit's (tak/testing/translated/testunits.py)."""
        with self.ws.lock("routing_hints"):
            self.hints = self._load_hints()
            self.hints[key] = unit
            write_json(self.hints_path, self.hints)

    def rank(self, text: str, key: str | None = None, k: int = 3) -> list[dict]:
        """The hint for the key when there is one, else the TF-IDF draft: the `k` units whose words are nearest the
        text's. With hints off, only the key's own hint (tak/run/hints.py)."""
        if h := self.hinted(key):
            return h
        if hints.off(self.ws):
            return []
        idf, vecs = self._index
        q = _vec(idf, Counter(keywords(text)))
        scores = []
        for uid, v in vecs.items():
            s = sum(q[w] * v.get(w, 0.0) for w in q)
            scores.append((s, uid))
        scores.sort(reverse=True)
        return [{"unit": uid, "score": round(s, 4), "by": "tfidf"} for s, uid in scores[:k] if s > 0] or \
               ([{"unit": self.units[0].id, "score": 0.0, "by": "tfidf"}] if self.units else [])

    def build(self, text: str, key: str, rank_text: str | None = None) -> list[dict]:
        """A build error's candidates: a hint, else the one unit whose files the error names (by_files), else the
        TF-IDF draft (of `rank_text` when given: the names the error quotes)."""
        return self.hinted(key) or by_files(self.ws, self.all_units, text) or \
            self.rank(text if rank_text is None else rank_text, key=key)


def by_files(ws: Workspace, units, text: str) -> list[dict]:
    """[the unit] when every error of a build's output that names a file is in a file of one unit; [] otherwise (no
    error names a file, as a linker's; one is in a file no unit owns, such as a test; or in files of several units:
    then the draft decides and the failure is unsure). An error with no file (`could not compile ...`) is a summary
    and names no place. The output is read by the target profile's own reader of build diagnostics (tak/run/build.py, the one
    `tak build` uses), and only its errors count: a warning names files of units that did nothing wrong. A fact of tak's own record of who owns
    which file: the error's file is the unit's file, or its tail (`frontend/lexer.rs`), or the file under the target
    folder; a file outside the target (a toolchain's, a package's) is no unit's. A test round's output is the tool's
    human text, so with cargo the text reader reads it (blocks with the word "error"): a block that names another
    unit's file (a warning that says "error") makes the failure unsure, never another unit's."""
    owner: dict[str, str] = {}
    for u in units:
        for f in u.owned_files:
            owner.setdefault(build.canon(f), u.id)
    try:
        errs = [d for d in build.parse_diagnostics(ws, ws.profile.target, text or "", "", 1) if d["level"] == "error"]
    except Exception:                                     # no profile here, or a reader that cannot read it  # noqa: BLE001
        return []
    hit = set()
    for d in errs:
        f = d.get("file") or ""
        if not f:                                         # a summary (`could not compile ...`): it names no place
            continue
        us = build.owner_of(owner, build.canon(f))
        if len(us) != 1:
            return []
        hit |= us
    return [{"unit": hit.pop(), "score": 1.0, "by": "files"}] if len(hit) == 1 else []


def hint_unit(h) -> str | None:
    """The unit of a hint: a plain id, or {unit, ...} (a record of an older run)."""
    return h.get("unit") if isinstance(h, dict) else h


QUOTED = re.compile(r"[`'\u2018\"]([A-Za-z_][\w:.$]*)[`'\u2019\"]")


def quoted_names(text: str) -> list[str]:
    """The names a build error quotes (`yaml_get_version', 'Foo::bar'): what to route a build error by, rather than
    the toolchain's own words around them."""
    return list(dict.fromkeys(QUOTED.findall(text)))
