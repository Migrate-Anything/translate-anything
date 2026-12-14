"""The `normalize` rules of a case: what differs between two runs of the same program (a time, an address, a temp path)
is replaced before two outputs are compared. Difftest cases, corpus entries, kept-suite cases and acceptance cases
(`judge.normalize`) all use them.

A rule is `[regex, replacement, why]`: `why` says what changes at each run and why it is not behaviour (a rule of an
older run, `[regex, replacement]`, still applies; a rule written now needs its `why` at verify). The rules are the
agent's; nothing else is done to an output. A line ending is behaviour; a
program whose line ending changes with the machine gets a rule that says so.

A rule set can also make a check blind: `[".*", ""]` turns every output into the same text, and any program passes.
The stand-ins (tak/testing/standin.py) see that only for a program they can replace; a snippet or an llm-judged case
has none. `erased` asks the rules themselves, on the source's real output: the output is erased when it was not empty
and becomes what the empty output becomes, or what the same output with every letter and digit changed becomes (`\\d+`
-> `N` on an output that is only `42`: a program that prints `53` passes too). Such a case is weak, like one a stand-in
passes (`standin.WHAT["erased"]`)."""

from __future__ import annotations

import re

VERSION = 2       # how answers stored already normalized were made (1: with \r\n -> \n after the rules)
ERASED = "erased"


def apply(v, rules):
    """`v` with each rule applied in order (a value that is not text is returned as it is)."""
    if not isinstance(v, str):
        return v
    for r in rules or []:
        v = re.sub(r[0], r[1], v)
    return v


def rule_problems(rules, where: str, need_why: bool = True) -> list[str]:
    """What is wrong with a list of rules: its shape, a regex that does not compile, a rule with no `why` (only when
    `need_why`: a rule an older run wrote still applies where nothing is verified)."""
    return [t for k, t in _problems(rules, where) if need_why or k != "why"]


def why_problems(rules, where: str) -> list[str]:
    """Only the rules with no `why` (for a list whose shape is checked elsewhere)."""
    return [t for k, t in _problems(rules, where) if k == "why"]


def _problems(rules, where: str) -> list[tuple[str, str]]:
    if rules is None:
        return []
    if not isinstance(rules, list):
        return [("shape", f"{where}: normalize must be a list of [regex, replacement, why]")]
    out = []
    for r in rules:
        if not (isinstance(r, list) and len(r) in (2, 3) and all(isinstance(x, str) for x in r)):
            out.append(("shape", f"{where}: bad normalize rule {r!r}: it is [regex, replacement, why]"))
            continue
        try:
            re.compile(r[0])
        except re.error as e:
            out.append(("shape", f"{where}: normalize rule {r[0]!r} is not a regex: {e}"))
            continue
        if len(r) < 3 or len(r[2].strip()) < 10:
            out.append(("why", (f"{where}: normalize rule {r[0]!r} has no `why` (its third item: what changes at "
                                "each run and why it is not behaviour; a line ending, a number or a name the program "
                                "prints is behaviour)")))
    return out


_TURN = str.maketrans("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
                      "bcdefghijklmnopqrstuvwxyzaBCDEFGHIJKLMNOPQRSTUVWXYZA1234567890")


def _erased_text(v: str, rules) -> bool:
    if not v.strip():
        return False
    n = apply(v, rules)
    if n == apply("", rules):
        return True
    t = v.translate(_TURN)
    return t != v and n == apply(t, rules)


def erased(out: dict, rules, fields) -> list[str]:
    """The compared fields of a source run (`out`) whose output the rules erase (see the module's doc). A field that
    holds files ({name: text}) is erased when every file with text in it is."""
    if not rules:
        return []
    bad = []
    for f in fields:
        v = out.get(f)
        if isinstance(v, str):
            if _erased_text(v, rules):
                bad.append(f)
        elif isinstance(v, dict):
            texts = [x for x in v.values() if isinstance(x, str) and x.strip()]
            if texts and all(_erased_text(x, rules) for x in texts):
                bad.append(f)
    return bad


def erased_why(fields: list[str]) -> str:
    return (f"its `normalize` rules erase the source's {', '.join(fields)}: after them, the output is the same as an "
            "empty one, or as the same output with every letter and digit changed, so any program passes it. "
            "Make each rule replace only what changes at each run (a time, an address, a temp path)")
