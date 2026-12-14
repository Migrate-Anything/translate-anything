"""CodeWiki module tree: loading, flattening, skimming, dependency graph.

module_tree.json: {name: {path?, components: [relpath::Symbol], children: {...}}}
Every node (leaf or parent) has a page <name>.md; the root page is overview.md.
temp/dependency_graphs/*.json: {component_id: {relative_path, source_code, depends_on, ...}}
`extra` adds synthetic nodes that have no CodeWiki page (dependency facades, see tak/source/deps.py tree_extra):
  {"nodes": [{name, parent, children, doc, tokens}], "uses": {node: [source files that use it]}}
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from tak.core.util import TakError, estimate_tokens, parse_listish, read_json

ROOT = "ROOT"


def component_file(c: str) -> str:
    """The file of a component (`relpath::Symbol`)."""
    return c.split("::", 1)[0]


@dataclass
class Node:
    name: str
    parent: str
    level: int                    # top-level modules are level 1; ROOT is level 0
    path: str = ""
    components: list[str] = field(default_factory=list)
    children: list[str] = field(default_factory=list)
    doc: str = ""                 # synthetic nodes: their spec page (instead of <name>.md)
    tokens: int = 0               # synthetic nodes: size estimate (they have no source components)

    @property
    def is_leaf(self) -> bool:
        return not self.children


class ModuleTree:
    def __init__(self, docs_dir: Path, extra: dict | None = None, migrate: set[str] | None = None):
        self.docs_dir = docs_dir
        self.migrate = migrate or set()      # files the analysis migrates (to find code no module covers)
        f = docs_dir / "module_tree.json"
        if not f.exists():
            raise TakError(f"no module_tree.json in {docs_dir} (run `tak docs source` first)")
        raw = read_json(f)
        self.nodes: dict[str, Node] = {ROOT: Node(ROOT, "", 0, children=list(raw))}
        self._walk(raw, ROOT, 1)
        self.extra_uses: dict[str, list[str]] = {}
        if extra:
            for e in extra.get("nodes", []):
                if e["name"] in self.nodes:
                    raise TakError(f"synthetic node '{e['name']}' clashes with a source module of the same name")
                parent = self.nodes[e["parent"]]
                self.nodes[e["name"]] = Node(e["name"], e["parent"], parent.level + 1,
                                             children=list(e.get("children", [])),
                                             doc=e.get("doc", ""), tokens=e.get("tokens", 0))
                if e["name"] not in parent.children:
                    parent.children.append(e["name"])
            self.extra_uses = {n: list(fs) for n, fs in extra.get("uses", {}).items()}

    def _walk(self, sub: dict, parent: str, level: int) -> None:
        for name, body in sub.items():
            children = body.get("children") or {}
            self.nodes[name] = Node(name, parent, level, body.get("path", "") or "",
                                    list(body.get("components") or []), list(children))
            self._walk(children, name, level + 1)

    # ---------- structure ----------
    def get(self, name: str) -> Node:
        if name not in self.nodes:
            raise TakError(f"unknown module '{name}'")
        return self.nodes[name]

    def leaves(self) -> list[Node]:
        return [n for n in self.nodes.values() if n.is_leaf and n.name != ROOT]

    def ancestors(self, name: str) -> list[str]:
        out, cur = [], self.nodes[name].parent
        while cur:
            out.append(cur)
            cur = self.nodes[cur].parent
        return out

    def subtree(self, name: str) -> list[str]:
        out, stack = [], [name]
        while stack:
            n = stack.pop()
            out.append(n)
            stack.extend(self.nodes[n].children)
        return out

    # ---------- component ownership ----------
    @cached_property
    def owner(self) -> dict[str, str]:
        """component id -> deepest node listing it."""
        own: dict[str, str] = {}
        for name in sorted(self.nodes, key=lambda n: self.nodes[n].level):
            for c in self.nodes[name].components:
                own[c] = name   # deeper levels overwrite
        return own

    @cached_property
    def full_owner(self) -> dict[str, str]:
        """component id -> the node whose code holds it, for every component of the graph. The module tree lists only
        some of a file's components (lua: 339 of 1,251; lvm.c's node, 87 tokens of 11,753), so one it does not list
        goes to: the node of a listed component of its file that holds it (a method of a listed class), else the
        node of the listed component of its file nearest to it (a file of one node is all that node's; a file
        CodeWiki shared among nodes is cut where their components are), else ROOT (a file no module covers: ROOT's
        own code when migrated)."""
        own = dict(self.owner)
        listed: dict[str, list[tuple[int, int, str]]] = {}
        count: dict[str, dict[str, int]] = {}
        for c, n in self.owner.items():
            f = component_file(c)
            count.setdefault(f, {})
            count[f][n] = count[f].get(n, 0) + 1
            if lines := _lines(self.graph.get(c)):
                listed.setdefault(f, []).append((*lines, n))
        for c, info in self.graph.items():
            if c in own:
                continue
            f = component_file(c)
            if f not in count:
                own[c] = ROOT
                continue
            lines, cands = _lines(info), listed.get(f)
            if not lines or not cands:
                own[c] = max(count[f], key=count[f].get)     # most listed components of the file (first on a tie)
                continue
            a, b = lines
            holders = [(e - s, n) for s, e, n in cands if s <= a and b <= e]
            if holders:
                own[c] = min(holders, key=lambda h: h[0])[1]
            else:                                            # nearest; on a tie the one before it
                own[c] = min(cands, key=lambda x: (max(x[0] - b, a - x[1], 0), x[0] > a))[2]
        return own

    @cached_property
    def node_code(self) -> dict[str, list[str]]:
        """node -> the components of its own code (full_owner); ROOT's are in root_own."""
        out: dict[str, list[str]] = {}
        for c, n in sorted(self.full_owner.items()):
            if n != ROOT:
                out.setdefault(n, []).append(c)
        return out

    def tokens_by_file(self, comps) -> dict[str, int]:
        """source file -> tokens of these components' code, each line once: a component inside another one of
        them (a method in its class's code) is not counted again."""
        by_file: dict[str, list[str]] = {}
        for c in dict.fromkeys(comps):
            by_file.setdefault(component_file(c), []).append(c)
        out: dict[str, int] = {}
        for f, cs in sorted(by_file.items()):
            spans = [(lines, c) for c in cs if (lines := _lines(self.graph.get(c)))]
            inner, reach = set(), 0
            for (_a, b), c in sorted(spans, key=lambda x: (x[0][0], -x[0][1])):
                if b <= reach:
                    inner.add(c)
                reach = max(reach, b)
            out[f] = sum(self.component_tokens(c) for c in cs if c not in inner)
        return out

    def subtree_components(self, name: str) -> list[str]:
        seen: dict[str, None] = {}
        for n in self.subtree(name):
            for c in self.nodes[n].components:
                seen[c] = None
        return list(seen)

    def files(self, name: str) -> list[str]:
        return sorted({component_file(c) for c in self.subtree_components(name)})

    @cached_property
    def root_own(self) -> list[str]:
        """Components of migrated files that no module covers at all: ROOT's own code to translate (a small
        repo CodeWiki did not split into modules has all its code here)."""
        if not self.migrate:
            return []
        covered = {component_file(c) for n in self.nodes.values() if n.name != ROOT for c in n.components}
        return sorted(c for c in self.graph if (f := component_file(c)) in self.migrate and f not in covered)

    @cached_property
    def root_users(self) -> dict[str, list[str]]:
        """module -> the components of ROOT's own code it uses (the top folder's shared types: Java's base package)."""
        ro = set(self.root_own)
        out: dict[str, set[str]] = {}
        for cid, info in self.graph.items():
            a = self.full_owner.get(cid)
            if a and a != ROOT and (used := ro.intersection(parse_listish(info.get("depends_on")))):
                out.setdefault(a, set()).update(used)
        return {a: sorted(s) for a, s in sorted(out.items())}

    def own_files(self, name: str) -> list[str]:
        """The source files a node's own implementation translates: ROOT's own code, or the node's subtree."""
        return sorted({component_file(c) for c in self.root_own}) if name == ROOT else self.files(name)

    def own_tokens(self, name: str) -> int:
        if name != ROOT:
            return self.token_estimate(name)
        return sum(self.tokens_by_file(self.root_own).values())

    def component_tokens(self, c: str) -> int:
        """One component's size: its code, or a medium function when the graph has none."""
        info = self.graph.get(c)
        return estimate_tokens(info["source_code"]) if info and info.get("source_code") else 400

    def own_components(self, name: str) -> list[str]:
        """The components a node's own implementation translates: ROOT's own code, or the code of the node's subtree
        (full_owner) minus the files the analysis does not migrate (the same code token_estimate counts)."""
        if name == ROOT:
            return list(self.root_own)
        return self._subtree_code(name)

    def has_code(self, name: str) -> bool:
        """The node's subtree holds code to translate (a migrated file's code, or a synthetic node's estimate). A module
        of only tests, docs, copied or kept code has none: its page is read, it gets no plan (tak/units/plan.py
        context_nodes). Every node has code when no analysis says which files migrate."""
        return (not self.migrate or name == ROOT or any(self.nodes[n].tokens or self.nodes[n].doc
                                                        for n in self.subtree(name))
                or bool(self._subtree_code(name)))

    def _subtree_code(self, name: str) -> list[str]:
        """The code of a node's subtree (full_owner; ROOT's own code left out) in migrated files."""
        return [c for n in self.subtree(name) for c in self.node_code.get(n, ())
                if not self.migrate or component_file(c) in self.migrate]

    # ---------- dependency graph ----------
    @cached_property
    def graph(self) -> dict:
        d = self.docs_dir / "temp" / "dependency_graphs"
        g: dict = {}
        if d.exists():
            for f in sorted(d.glob("*.json")):
                data = read_json(f)
                if isinstance(data, dict):
                    g.update(data)
        return g

    def token_estimate(self, name: str) -> int:
        """Size of the code a node's plan translates: every component of its subtree's code (full_owner, not only
        the ones the module tree lists), each line once; tests and other files the analysis does not migrate are
        not counted (CodeWiki may put a class and its test files in one node). ROOT: the code of all modules."""
        return sum(self.nodes[n].tokens for n in self.subtree(name)) + \
            sum(self.tokens_by_file(self._subtree_code(name)).values())

    def module_edges(self) -> dict[str, set[str]]:
        """leaf-level module dependency edges: a -> {b}: a uses b."""
        own = self.owner
        edges: dict[str, set[str]] = {n: set() for n in self.nodes if n != ROOT}
        for cid, info in self.graph.items():
            a = own.get(cid)
            if not a:
                continue
            for dep in parse_listish(info.get("depends_on")):
                b = own.get(dep)
                if b and b != a:
                    edges[a].add(b)
        if self.extra_uses:
            by_file: dict[str, set[str]] = {}
            for cid, n in own.items():
                by_file.setdefault(component_file(cid), set()).add(n)
            for target, files in self.extra_uses.items():
                for f in files:
                    for a in by_file.get(f, ()):
                        if a != target:
                            edges[a].add(target)
        return edges

    def code_edges(self) -> dict[tuple[str, str], int]:
        """(a, b) -> how many times code of node a uses code of node b, over every component of the graph
        (full_owner; ROOT's own code left out: root_users). It holds module_edges' code edges and the ones from
        components the module tree does not list (lua: 32 edges listed, 116 in all)."""
        own = self.full_owner
        out: dict[tuple[str, str], int] = {}
        for cid, info in self.graph.items():
            a = own.get(cid)
            if not a or a == ROOT:
                continue
            for dep in parse_listish(info.get("depends_on")):
                b = own.get(dep)
                if b and b != a and b != ROOT:
                    out[(a, b)] = out.get((a, b), 0) + 1
        return out

    # ---------- docs ----------
    def doc_path(self, name: str) -> Path:
        if name in self.nodes and self.nodes[name].doc:
            return Path(self.nodes[name].doc)
        return self.docs_dir / ("overview.md" if name == ROOT else f"{name}.md")

    def summary(self, name: str, limit: int = 240) -> str:
        p = self.doc_path(name)
        if not p.exists():
            return ""
        in_code = False
        for para in re.split(r"\n\s*\n", p.read_text()):
            s = para.strip()
            if s.startswith("```"):
                in_code = not in_code if s.count("```") % 2 else in_code
                continue
            if in_code or not s or s.startswith(("#", "|", "---", "!", "<", "- [")):
                continue
            s = re.sub(r"\s+", " ", re.sub(r"[*_`]", "", s))
            return s[:limit] + ("…" if len(s) > limit else "")
        return ""

    def skim(self, root: str = ROOT, depth: int = 99) -> list[dict]:
        base = self.nodes[root].level
        out = []
        for n in self.subtree(root):
            node = self.nodes[n]
            if node.level - base > depth:
                continue
            out.append({
                "name": n,
                "level": node.level,
                "parent": node.parent,
                "path": node.path,
                "children": node.children,
                "n_components": len(self.subtree_components(n)),
                "n_files": len(self.files(n)),
                "token_est": self.token_estimate(n),
                "doc": str(self.doc_path(n)),
                "summary": self.summary(n),
            })
        out.sort(key=lambda e: (e["level"], e["name"]))
        return out


def scc_condense(nodes: list[str], edges: dict[str, set[str]]) -> tuple[dict[str, int], list[list[str]]]:
    """Tarjan SCC (iterative). Returns node->component index and components in
    dependency order (a component appears after everything it depends on)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on: set[str] = set()
    stack: list[str] = []
    comps: list[list[str]] = []
    counter = 0
    node_set = set(nodes)
    for start in nodes:
        if start in index:
            continue
        work = [(start, iter(sorted(set(edges.get(start, ())) & node_set)))]
        index[start] = low[start] = counter
        counter += 1
        stack.append(start)
        on.add(start)
        while work:
            v, it = work[-1]
            advanced = False
            for w in it:
                if w not in index:
                    index[w] = low[w] = counter
                    counter += 1
                    stack.append(w)
                    on.add(w)
                    work.append((w, iter(sorted(set(edges.get(w, ())) & node_set))))
                    advanced = True
                    break
                if w in on:
                    low[v] = min(low[v], index[w])
            if advanced:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[v])
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                comps.append(sorted(comp))
    # Tarjan emits SCCs in reverse topological order of the "uses" relation,
    # i.e. dependencies first — exactly the order we want.
    cid = {n: i for i, comp in enumerate(comps) for n in comp}
    return cid, comps


def _lines(info: dict | None) -> tuple[int, int] | None:
    """A graph component's (first, last) line, None when the graph does not say."""
    a, b = (info or {}).get("start_line"), (info or {}).get("end_line")
    return (a, b) if isinstance(a, int) and isinstance(b, int) and 0 < a <= b else None
