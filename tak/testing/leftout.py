"""Every case or test left out of a count, from every book, in one list.

Why a test or a compared case is not counted is written in a book of its own kind: a translated test the source
skips too (a test map's case with `skip`), one the test-judge agrees does not apply (tests/not_applicable.json,
from the test maps' `none`), a case of a kept suite, of difftest or of acceptance answered in `cannot_run` or left
unanswered after its writer's tries, a weak case (it passes with a program that does nothing), a case a fixer had its
writer take out (`dropped`, tests/wrong_tests.json), an acceptance case a human skipped. And tak itself leaves out
what gives no answer on the old code in a round (flaky, did not run) or that no judge ruled on. Each reader of those
books picked the ones it knew: the final check of a repo split in modules counted the top's skips only, REPORT.md
listed the top's books only, the run log's difftest row did not name the cases answered in `cannot_run`.

Now each book's owner reads its own book for one workspace (`exclusions(ws)`, a list of rows), and this module puts
them together for a workspace and, at the top of a split repo, every module's:
  {"key": <test name or case id>, "origin": tests|kept|integrate|difftest|corpus|acceptance, "kind": <why kind>,
   "why": <the reason as written>, "evidence": [...], "who": agent[:<unit>]|judge|plan|human|tak, "module": <id>|"",
   "label": <what REPORT.md groups it under>, "rule": True (left out by tak's own rule in a round, no one answered)}
Rows are facts read from the books; nothing here decides what is left out.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from tak.core import checks
from tak.core.util import round_numbers
from tak.run.ws import Workspace
from tak.testing import answers, kinds
from tak.testing.translated import junit

# A block of REPORT.md "Left out on purpose" per measure with a book (tak/testing/kinds.py), in this order; the books
# are read in it too.
HEADS = {
    "kept": ("Cases of the kept source test suites that cannot run on the source here (the harness-builder's "
             "`cannot_run`, checked against the old code's two runs; `unanswered`: no answer in its tries; `weak`: "
             "they pass on a program that does nothing):"),
    "integrate": "Cases of a module's mixed build left out (its hybrid-builder's answers, weak cases, `left_out`):",
    "difftest": ("Difftest cases that give no answer on the source here (flaky or not running in both runs; the "
                 "harness-builder's `cannot_run`, checked against those runs; `unanswered`: no answer in its tries; "
                 "`weak`: they pass on a program that does nothing):"),
    "corpus": "Corpus entries left out (weak: they pass on a program that does nothing):",
    "acceptance": ("Acceptance cases that give no answer on the source here (an error not declared with expect_error, "
                   "two different outputs, no run; answered by the unit that wrote them, checked against the two runs; "
                   "`unanswered`: no answer in its tries), weak ones, and the ones a human skipped:"),
    "tests": ("Translated tests left out: the source skips them too (a map's `skip`), the test-judge agreed they "
              "do not apply (a map's `none`), a fixer had them taken out (`dropped`), or no judge ruled yet "
              "(`[warn]`, `not_ruled_on`):"),
}
RULE_HEAD = ("Left out by tak's own rule in the delivered round (no agent was asked; the counts above do not include "
             "them): a case whose two runs on the old code differ or did not run, an acceptance case no judge "
             "scored, one recorded from a broken source env, one that changed the target:")


def row(key: str, origin: str, kind: str, why: str, who: str, label: str = "", evidence=None, rule: bool = False) -> dict:
    return {"key": key, "origin": origin, "kind": kind, "why": why, "evidence": list(evidence or []), "who": who,
            "label": label or origin, **({"rule": True} if rule else {})}


def answer_rows(records, origin: str, label: str, unit: str | None) -> list[dict]:
    """Rows of the records of a book of answers (tak/testing/answers.py settle): `left_out` by an answer or as
    unanswered, and weak records."""
    out = []
    for e in records or []:
        if lo := e.get("left_out"):
            who = "tak" if lo["kind"] == "unanswered" else f"agent:{unit}" if unit else "agent"
            out.append(row(e["id"], origin, answers.kind_of(lo), lo.get("why", ""), who, label))
        elif e.get("weak"):
            out.append(row(e["id"], origin, "weak", e.get("why") or f"weak: {e['weak']}", "tak", label))
    return out


def spaces(ws: Workspace) -> list[Workspace]:
    """The workspaces whose books count here: this one, and at the top of a repo split in modules every module's (a
    module has its own tests/, difftest/, acceptance/ folders). Every module, done or not: a book is read where
    it is."""
    return [ws] if ws.module else ws.whole_run()


def rows(ws: Workspace, modules: bool = True, owners=None) -> list[dict]:
    """Every row of every book of `ws` (and, with `modules`, of each module of a split repo); `owners`: only these
    books (the translated tests' count reads its own, each round)."""
    out: list[dict] = []
    owners = owners or [kinds.books()[o] for o in HEADS]
    with checks.capture():          # a book read here gives no advice to the receipt written next
        for sp in spaces(ws) if modules else [ws]:
            for owner in owners:
                out += [{**r, "module": sp.module or ""} for r in owner.exclusions(sp)]
    return out


def counts(rs: list[dict]) -> dict[str, dict[str, int]]:
    """{origin: {kind: n}} (a history row's `excluded`, the run log)."""
    out: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in rs:
        out[r["origin"]][r["kind"]] += 1
    return {o: dict(k) for o, k in out.items()}


def names(rs: list[dict], kinds: tuple[str, ...]) -> set[str]:
    return {r["key"] for r in rs if r["origin"] == "tests" and r["kind"] in kinds}


def match(names_: set[str] | dict, name: str) -> str | None:
    """The name of a book that a runner's test `name` is: whole, or its last part (`mod::x`, `describe > x`; the
    whole name is always tried, the marks only let a longer one fit: testmap.short_name)."""
    for n in (name, name.rsplit(junit.NEST, 1)[-1], name.rsplit("::", 1)[-1]):
        if n in names_:
            return n
    return None


def round_of(ws: Workspace, folder: Path) -> int | None:
    """The round whose results a book of tak's own rule is read from: the delivered one, else the last that ran."""
    # not at the top: tak.testing.rounds imports this file
    from tak.testing import rounds
    ns = round_numbers(folder, "results")
    if not ns:
        return None
    r = rounds.delivered(ws)
    return r if r in ns else max(ns)


def lines(rs: list[dict], ids: int = 3) -> list[str]:
    """REPORT.md "Left out on purpose": a block per origin, then tak's own rule. A translated test is one line each;
    cases are grouped by (label, kind, why) with their count and first ids."""
    out: list[str] = []
    mine = [r for r in rs if not r.get("rule")]
    for origin, head in HEADS.items():
        rows_ = [r for r in mine if r["origin"] == origin]
        if not rows_:
            continue
        out += [head, ""]
        if origin == "tests":
            out += [f"- {'[warn] ' if r['kind'] == 'not_ruled_on' else ''}`{r['key']}`"
                    + (f" (`{r['evidence'][0]}`)" if r["evidence"] else "")
                    + (f" [{r['module']}]" if r.get("module") else "") + f" {r['kind']}: {r['why']}"
                    for r in sorted(rows_, key=lambda r: (r["module"], r["kind"], r["key"]))]
        else:
            out += _grouped(rows_, ids)
        out.append("")
    if rule := [r for r in rs if r.get("rule")]:
        out += [RULE_HEAD, ""] + _grouped(rule, ids) + [""]
    return out


def _grouped(rs: list[dict], ids: int) -> list[str]:
    by: dict[tuple, list[str]] = defaultdict(list)
    for r in rs:
        label = r["label"] + (f" ({r['module']})" if r.get("module") and r["module"] not in r["label"] else "")
        by[(label, r["kind"], r["why"])].append(r["key"])
    return [f"- `{label}`: {len(xs)} {kind} (" + ", ".join(f"`{x}`" for x in xs[:ids])
            + (" ..." if len(xs) > ids else "") + f"): {why}"
            for (label, kind, why), xs in sorted(by.items(), key=lambda x: (-len(x[1]), x[0]))]
