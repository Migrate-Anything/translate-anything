"""The kit's hand-written knowledge is a hint, never a rule.

One channel for every hint of every phase. A brief's builder `offer`s a hint (a draft computed by code on this repo,
a rule file, a profile's prompt) with a fixed name and where it comes from, in place of writing it into the brief's
text; `brief` of tak/phases/table.py `start`s the brief and appends `brief_section`: one "## Hints" section at the end, with one word
for all of them (WORDING: notes that may be wrong; use one when it is right, set it aside when it is wrong and say so).
The hints of a brief are kept in `.tak/hints/<phase>/<unit>.json`, where the agent reads one in full.

An agent lists the hints it set aside in `hints_ignored` of the result it hands in (`tak say`, its last step:
tak/driver/task.py), the one place every agent of every phase has; when the dispatch is closed
(tak/driver/dispatch.py close) they are booked (`ignored`) in `.tak/hints/ignored.jsonl`. Between
rounds of runs a person reads the counts (`tak hints gather`, REPORT.md): a hint set aside in many repos is a hint
of the kit to fix. Nothing compares an answer with a hint.

The book counts by id: a hint's name (the heading of its note, set by the code that offers it) or a lint check's
(`[id]` in the advice the verify command prints). `resolve` takes what the agent wrote when it is an id, or a lint
advice quoted as the verify command prints it (the words stay, `said`); anything else is counted under `?` (never
refused: the book is read as it is; no id is guessed out of a sentence). Old books are read the same way.

`hints=off` (`tak init --set hints=off`) turns every hint off, to measure what the kit needs it for:
- the run's copy of the profiles keeps only each language's name and file endings, and no boundaries, bridges, builds,
  grammars or RULEBOOK (tak/run/runcopy.py `strip`): every loader reads that copy;
- every draft computed by code (dependency scan, test case lists, links, name rules, the kind of a cross-language
  edge, the names tests use, the route ranking, facts) is empty: each one asks `off(ws)` where it starts;
- `offer` keeps nothing, so no brief has a "## Hints" section.
A run with hints off must still go to the end; tests/driver/test_hints_off.py lists where it does not yet.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import Path

from tak.core.checks_table import CHECKS
from tak.core.util import (
    TakError,
    append_jsonl,
    now,
    one_line,
    read_json,
    read_jsonl,
    slug,
    write_json,
)
from tak.run.ws import Workspace

WORDING = ("These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. "
           "They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside "
           "goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied "
           "exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. "
           "List only a note that is wrong for your work; a note that is right but does not bear on your work (it is "
           "about files or a step that are not yours) is not listed. "
           "`tak verify` never compares your answer with these notes. No note changes what the run's spec asks for "
           "(a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins.")
UNKNOWN = "?"                # the id of words that name no hint
CUT = 20000                  # characters of one hint shown in the brief; the file has all of it
SAMPLES = 3

_open: list[dict] = []       # the briefs being built (one, unless a builder builds another brief)


def off(ws) -> bool:
    """The run reads no hint (config `hints=off`)."""
    return ws.top.config.get("hints") == "off"


def path(ws, phase: str, uid: str) -> Path:
    return ws.tak / "hints" / phase / f"{slug(uid)}.json"


def ignored_path(ws) -> Path:
    return ws.top.tak / "hints" / "ignored.jsonl"


def start(ws, phase: str, uid: str) -> None:
    """A brief is being built: its hints start empty (they are computed again each time)."""
    path(ws, phase, uid).unlink(missing_ok=True)
    _open.append({"phase": phase, "uid": uid, "hints": {}})


def offer(ws, name: str, data, source: str, note: str = "") -> None:
    """A hint for the brief being built: `name` is fixed (the book counts by it), `source` says where it comes from
    (a function, a profile file), `data` is what it says (text, or a list / dict), `note` how to read it. Nothing
    with hints off, or outside a brief."""
    if off(ws) or not _open or data in (None, "", [], {}):
        return
    _open[-1]["hints"][name] = {"source": source, "note": note, "data": data}


def _text(data) -> str:
    if isinstance(data, str):
        return data.strip()
    if isinstance(data, list) and all(isinstance(x, str) for x in data):
        return "\n".join(f"- {x}" for x in data)
    return "```json\n" + json.dumps(data, indent=1, ensure_ascii=False) + "\n```"


def brief_section(ws, phase: str, uid: str) -> str:
    """The brief's "## Hints" section, and its file; "" when it has none."""
    cur = _open.pop() if _open and _open[-1]["phase"] == phase and _open[-1]["uid"] == uid else None
    hs = (cur or {}).get("hints") or {}
    if not hs:
        return ""
    p = path(ws, phase, uid)
    write_json(p, hs)
    s = ["\n## Hints\n", WORDING + f" (all of them, in full: `{p}`)\n"]
    for name, h in hs.items():
        t = _text(h["data"])
        if len(t) > CUT:
            t = t[:CUT] + f"\n... (cut: the rest is in `{p}`, key `{name}`)"
        s.append(f"\n### `{name}` (from {h['source']})\n" + (f"{h['note']}\n" if h["note"] else "") + t + "\n")
    return "".join(s)


def drop(phase: str, uid: str) -> None:
    """A brief that failed to build: forget its open hints."""
    if _open and _open[-1]["phase"] == phase and _open[-1]["uid"] == uid:
        _open.pop()


# ---------------------------------------------------------------- the book of hints set aside
def lint_ids() -> set[str]:
    """The ids of the lint checks: their advice reaches an agent as `[id] text`."""
    return {k for k, c in CHECKS.items() if c.layer == "lint"}


def run_ids(ws) -> dict[str, str]:
    """id -> source of every hint any brief of the run offered (the top's and every module's)."""
    top = ws.top.tak
    out: dict[str, str] = {}
    for p in [*top.glob("hints/*/*.json"), *top.glob("modules/*/hints/*/*.json")]:
        for k, h in (read_json(p, default={}) or {}).items():
            out.setdefault(k, (h or {}).get("source", "") if isinstance(h, dict) else "")
    return out


def resolve(text: str, known: Iterable[str]) -> str | None:
    """The id an agent's words name: the words themselves, or a lint advice's `[id]` tag, or the word after a leading
    "lint" (`lint forbidden: ...`), the forms the verify command prints an advice in. None for anything else: an id
    is never guessed out of a sentence. (Guessing was measured on 1,747 lines of 79 books: outside the lint forms
    it placed one line, on the wrong hint.)"""
    t = one_line(str(text)).strip("`'\" ").strip()
    known = set(known)
    if t in known:
        return t
    for rx in (r"`?\[([\w.-]+)\]", r"lint(?: advice| check)?\W+`?([\w.-]+?)`?(?:[\s:,(]|$)"):
        if (m := re.match(rx, t, re.IGNORECASE)) and m[1] in known:
            return m[1]
    return None


ID = re.compile(r"[\w-]+(\.[\w-]+)+")       # what an id looks like: words joined by dots


def _brief_file(ws, phase: str, uid: str, module: str = "") -> Path:
    return (ws.top.tak / "modules" / module if module else ws.top.tak) / "hints" / phase / f"{slug(uid)}.json"


def _place(ws, brief: Path, said: str, part: str = "", cache: dict | None = None) -> dict:
    """The id, source and part of what an agent wrote: the brief's own hints first, then lint ids, then the hints of
    the run's other briefs (a brief is built again for each try: an id of an earlier try may be gone from its file);
    words that are one clean id are kept as they are; `?` when none."""
    have = read_json(brief, default={}) or {}
    cache = {} if cache is None else cache
    name, src = resolve(said, have), ""
    if name:
        src = (have[name] or {}).get("source", "")
    elif name := resolve(said, cache.setdefault("lint", lint_ids())):
        src = "lint"
    elif name := resolve(said, (others := cache.setdefault("run", run_ids(ws)))):
        src = others.get(name, "")
    elif ID.fullmatch(t := one_line(said).strip("`")):
        name = t
    out = {"hint": name or UNKNOWN, "source": src}
    if one_line(said).strip("`") != out["hint"]:
        out["said"] = one_line(said, 300)
    if part:
        out["part"] = one_line(str(part), 200)
    return out


def ignored(ws, phase: str, uid: str, items) -> list[dict]:
    """Book the hints an agent says it set aside (`hints_ignored` of what it handed in), by id (`_place`). An item not of the
    form {"hint", "why"} is left out."""
    if not isinstance(items, list):
        return []
    rows, cache = [], {}
    for x in items:
        if not (isinstance(x, dict) and isinstance(x.get("hint"), str) and x["hint"].strip()):
            continue
        part = x.get("part") if isinstance(x.get("part"), str) else ""
        rows.append({"at": now(), "phase": phase, "unit": uid, "module": ws.module or "",
                     **_place(ws, path(ws, phase, uid), x["hint"], part, cache),
                     "why": one_line(str(x.get("why", "")), 1000)})
    if rows:
        with ws.top.lock("hints"):
            append_jsonl(ignored_path(ws), *rows, ensure_ascii=False)
    return rows


def rows(ws) -> list[dict]:
    """The book's lines. A line booked before ids (no `said`, a name that is no id) is placed again
    as `ignored` places a new one, so old books count by id too; the file is not changed."""
    out, cache = [], {}
    for r in read_jsonl(ignored_path(ws)):
        if not r.get("hint"):
            continue
        if "said" not in r and r["hint"] != UNKNOWN and not ID.fullmatch(r["hint"]):
            r = {**r, **_place(ws, _brief_file(ws, r.get("phase", ""), r.get("unit", ""), r.get("module") or ""),
                               r["hint"], r.get("part", ""), cache)}
        out.append(r)
    return out


def _cell(s, n: int = 160) -> str:
    s = one_line(str(s or "")).replace("|", "\\|")
    return s if len(s) <= n else s[:n - 3] + "..."


def _why(r: dict, n: int) -> str:
    """What one line of the book says: the part set aside, the agent's words when they named no hint, and why."""
    head = (f"[{_cell(r['part'], 40)}] " if r.get("part") else "") + \
        (f"\u201c{_cell(r['said'], 60)}\u201d " if r.get("hint") == UNKNOWN and r.get("said") else "")
    return head + _cell(r.get("why", ""), n)


def _label(name: str) -> str:
    return "`?` (named no hint)" if name == UNKNOWN else f"`{name}`"


def report_section(ws) -> list[str]:
    """REPORT.md: the hints agents set aside, by id. Nothing when there is none."""
    by: dict[str, dict] = {}
    for r in rows(ws):
        g = by.setdefault(r["hint"], {"n": 0, "units": set(), "samples": []})
        g["n"] += 1
        g["units"].add((r.get("module") or "") + ":" + r.get("unit", ""))
        if (r.get("why") or r.get("said")) and len(g["samples"]) < SAMPLES:
            g["samples"].append(r)
    if not by:
        return []
    out = ["## Hints agents set aside", "",
           ("Each line: a note of the kit (a hand-written rule, or a draft its code computed) that an agent said was "
            "wrong for its work (`.tak/hints/ignored.jsonl`), by its id. A hint set aside often, in many repos, is a "
            "hint of the kit to fix (`tak hints gather`). `?`: the agent's words named no hint of its brief (often a "
            "fact about the code, not a note of the kit)."), "",
           "| hint | times | units | for example |", "|---|---|---|---|"]
    for name, g in sorted(by.items(), key=lambda kv: (-kv[1]["n"], kv[0])):
        ex = "; ".join(f"`{_cell(r.get('unit'), 50)}`: {_why(r, 140)}" for r in g["samples"])
        out.append(f"| {_label(name)} | {g['n']} | {len(g['units'])} | {ex} |")
    return out + [""]


def gather(roots: list[str]) -> dict:
    """Read only: the books of many runs, by hint, for a person to read between rounds of runs. Writes nothing."""
    runs, hints, seen = [], {}, set()
    for root in roots:
        p = Path(root)
        p = p.parent if p.name == ".tak" else p
        if not (p / ".tak" / "state.json").is_file():
            raise TakError(f"{root}: not a run's folder (no .tak/state.json)")
        ws = Workspace(p)
        st = read_json(p / ".tak" / "state.json")
        repo = Path(st.get("source", "")).name
        # a clone's book starts with a copy of the original's lines: a line read in an earlier run is not counted again
        rs = [r for r in rows(ws) if (k := json.dumps(r, sort_keys=True)) not in seen and not seen.add(k)]
        runs.append({"run": str(ws.root), "repo": repo, "pair": st.get("pair", ""), "rows": len(rs)})
        for r in rs:
            g = hints.setdefault(r["hint"], {"hint": r["hint"], "sources": set(), "runs": set(), "repos": set(),
                                             "times": 0, "samples": []})
            g["runs"].add(str(ws.root))
            g["repos"].add(repo)
            g["times"] += 1
            if r.get("source"):
                g["sources"].add(r["source"])
            if len(g["samples"]) < SAMPLES:
                g["samples"].append({"repo": repo, "unit": r.get("unit", ""), "why": r.get("why", ""), "hint": r["hint"],
                                     **{k: r[k] for k in ("part", "said") if r.get(k)}})
    out = [{**g, "sources": sorted(g["sources"]), "runs": len(g["runs"]), "repos": sorted(g["repos"])}
           for g in sorted(hints.values(), key=lambda g: (-len(g["repos"]), -g["times"], g["hint"]))]
    return {"runs": runs, "hints": out}


def gather_markdown(d: dict) -> str:
    lines = ["# Hints set aside across runs", "", "| run | repo | pair | lines |", "|---|---|---|---|"]
    lines += [f"| {r['run']} | {r['repo']} | {r['pair']} | {r['rows']} |" for r in d["runs"]]
    lines += ["", "| hint | from | runs | repos | times | for example |", "|---|---|---|---|---|---|"]
    for g in d["hints"]:
        ex = "; ".join(f"{s['repo']} `{_cell(s['unit'], 40)}`: {_why(s, 120)}" for s in g["samples"])
        lines.append(f"| {_label(g['hint'])} | {_cell(', '.join(g['sources']), 80)} | {g['runs']} | {', '.join(g['repos'])} | "
                     f"{g['times']} | {ex} |")
    return "\n".join(lines) + "\n"
