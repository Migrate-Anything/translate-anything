"""A kept suite's cases the runner may have skipped without saying so in the way the config knows.

A test runner often skips a test (a tool is missing, the build left a part out) and still exits as a pass: the case
then looks like an answer and measures nothing. How the suite's runner says it is the harness-builder's `"skipped"`
regex (tak/testing/kept.py). This file is the hint beside it: the baseline keeps, for each passing case, its lines
that hold a skip word of the source profile (`skip_lines`); when the same line, once its case's own name and its
numbers are taken out, shows in SKIP_CASES cases or more, the harness-builder is asked about it (the advice
kept.skip), and answers by `"skipped"` or by an entry of `"not_a_skip"` with evidence (`skip_answers`). With hints
off nothing is kept and nothing is asked.
"""

from __future__ import annotations

import re
from collections import defaultdict

from tak.core import checks, logs, octets
from tak.core import evidence as ev
from tak.core.util import slug
from tak.profiles.pairs import SKIP_WORDS
from tak.run import hints
from tak.run.ws import Workspace
from tak.testing import answers

SKIP_CASES = 5             # distinct cases that print the same skip-like line before tak asks about it (not calibrated)
SKIP_LINES = 3             # skip-like lines (distinct once normalized) a case keeps for that count
NOT_A_SKIP = "not_a_skip"


def skip_regex(ws: Workspace) -> re.Pattern | None:
    """The source profile's skip words (else the kit's SKIP_WORDS) as one regex (whole words, any case; not a part of
    a file name or path). A hint: it only makes the advice kept.skip; how the runner says a test
    was skipped is the harness-builder's `"skipped"` regex. None with hints off (tak/run/hints.py)."""
    if hints.off(ws):
        return None
    ws_words = getattr(getattr(getattr(ws, "profile", None), "source", None), "skip_words", None) or SKIP_WORDS
    return re.compile(r"\b(?:" + "|".join(re.escape(w) for w in ws_words) + r")\b", re.IGNORECASE) if ws_words else None


def skip_form(case: str, line: str) -> str:
    """A line as one form for every case that prints it: the case's own id, paths, file names and numbers
    left out (`SKIP Zend/tests/a.phpt reason: no mbstring` and the same for b.phpt are one line)."""
    line = line.strip().replace(case, "P")
    line = re.sub(r"\S*[/\\]\S*|\b[\w-]+\.\w{1,6}\b", "P", line)
    return re.sub(r"\s+", " ", re.sub(r"\d+", "N", line))[:160]


def skip_lines(rx: re.Pattern | None, case: str, o: dict) -> list[dict]:
    """The lines of a passing case's output that hold a skip word: [{form, line}], a few, distinct by form."""
    if rx is None:
        return []
    out: dict[str, str] = {}
    for ln in f"{octets.show(o.get('stdout') or '')}\n{octets.show(o.get('stderr') or '')}".splitlines():
        if rx.search(ln) and len(out) < SKIP_LINES:
            out.setdefault(skip_form(case, ln), ln.strip()[:300])
    return [{"form": f, "line": ln} for f, ln in out.items()]


def skip_groups(keep: dict) -> dict[str, list[str]]:
    """Skip-like line form -> the ids of the kept cases that print it, for the forms that many cases print."""
    by: dict[str, list[str]] = defaultdict(list)
    for i, r in keep.items():
        for x in r.get("skip_lines") or []:
            by[x["form"]].append(i)
    return {f: ids for f, ids in by.items() if len({keep[i]["case"] for i in ids}) >= SKIP_CASES}


def skip_answers(ws: Workspace, cfg: dict, groups: dict[str, list[str]]) -> tuple[set[str], list[str]]:
    """(the forms `not_a_skip` answers well, what is wrong with the entries that do not hold)."""
    done, bad = set(), []
    for k, e in enumerate(cfg.get(NOT_A_SKIP) or []):
        at = f"{NOT_A_SKIP}[{k}]"
        if not isinstance(e, dict) or not isinstance(e.get("line"), str) or not isinstance(e.get("evidence"), list) \
                or not e["evidence"] or len(str(e.get("why") or "")) < answers.WHY_MIN:
            bad.append(f'{at}: give {{"line": "<the line as tak shows it>", "evidence": ["<file:line of the source>"], '
                       f'"why": "<why it is not a skip, in a sentence>"}}')
        elif e["line"] not in groups:
            continue
        elif miss := [w for x in e["evidence"] if isinstance(x, str) and (w := ev.problem(ws, x, where=("source",)))]:
            bad.append(f"{at} `{e['line']}`: evidence {miss[0]}")
        else:
            done.add(e["line"])
    return done, bad


def skip_problems(ws: Workspace, cfg: dict, keep: dict, name: str, unit: str | None = None) -> list[str]:
    """Lines that look like a skipped test and that many passing cases print, when `skipped` does not match them
    and `not_a_skip` does not answer them: one problem for the suite, the lines in groups with the log of one case
    each. The agent adds a `skipped` regex (those cases are then not passes) or answers in `not_a_skip`."""
    groups = skip_groups(keep)
    if not groups:
        return []
    done, bad = skip_answers(ws, cfg, groups)
    open_ = {f: ids for f, ids in groups.items() if f not in done}
    probs = [checks.fail(ws, "kept.not_a_skip", name, b, unit=unit or "") for b in bad]
    if open_:
        parts = []
        for f, ids in sorted(open_.items(), key=lambda kv: -len(kv[1]))[:10]:
            r = keep[ids[0]]
            raw = next(x["line"] for x in r["skip_lines"] if x["form"] == f)
            rec = logs.save(ws, "baseline", f"skipq:{name}:{slug(f)[:60]}", cmd=r.get("cmd"), exit=0, text=raw + "\n",
                            unit=unit)
            parts.append(f"`{f}` ({len(ids)} cases, e.g. {', '.join(ids[:3])}; a real line: `{raw}`"
                         + (f"; {logs.ref(ws, rec['id'])}" if rec.get("id") else "") + ")")
        if p := checks.fail(
                ws, "kept.skip", name,
                f"{len(open_)} lines that look like a skipped test are printed by many cases that passed on the "
                "source, and no `skipped` regex matches them: " + "; ".join(parts) + ". If the line says the runner "
                'skipped the test, give "skipped" a regex that matches it (those cases are then left out, never counted '
                f'as passes); if it is not a skip, answer it in "{NOT_A_SKIP}": {{"line": <the form above>, "evidence": '
                '[<file:line of the source that shows it>], "why": <a sentence>}', unit=unit or ""):
            probs.append(p)
    return probs
