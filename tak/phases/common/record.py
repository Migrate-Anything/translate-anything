"""One kind of unit, in one record: the phase its units are sent in and which unit ids are its own, the function
that writes its brief, the check of its answer, and who does it.

A unit is one piece of work for one agent. Each folder of tak/phases/ lists its kinds (`kinds.py`), and
tak/phases/table.py puts them together and looks a unit up: the first record of its phase that fits its id.

- `Kind.phase`: the dispatch phase, a round's number left off (`testfix3` is `testfix`); None: a check that only
  `tak verify <word>` reaches (never found by phase and unit).
- `Kind.match`: the unit ids of the phase that are this kind's; None: every other id of the phase (its last record).
- `Kind.brief(ws, tree, uid, rnd)`: the text of the brief; None: tak runs the check itself, no agent reads a brief.
- `Kind.check`: the check; None: a brief no check answers (kept as it is: see the record's comment).
- `Kind.sent`: who does it, as (the unit's `kind` word in the task every agent gets, the agent's role); the first
  pair unless the step names another by its word (a unit of the plan is `impl` or `int`); (): no step sends it (a
  part of the measure, built by the measure's master).
- `Kind.docs`: what the brief is given as the docs' tree: the tree, none (before the docs, or no docs here), or the
  tree unless the workspace is the top of a repo split into modules.

`Check`: the word of `tak verify <verb>`; `run(ws, phase, uid)` writes the receipt; `slow`: it builds, runs tests or
runs a tool, so `tak next` (the driver's foreground call, which has a time limit) settles it in a job, declared by
hand with the reason; `batch(ws, phase, uids)`: settle only, when one run checks many units; `own`: the check as
the agent's own `tak verify` runs it, where that does more; `args(ws, id, extra)`: (phase, unit id) of
`tak verify <verb> [id] [extra]`, None when they are (verb, id). Two kinds that share a check share the object:
the settle step checks the units of one check together.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

DOCS, NO_DOCS, DOCS_UNLESS_SPLIT = "tree", "none", "unsplit"


@dataclass(frozen=True, eq=False)
class Check:
    verb: str
    run: Callable[..., dict]
    slow: bool = False
    batch: Callable[..., dict] | None = None
    own: Callable[..., dict] | None = None
    args: Callable[..., tuple[str, str]] | None = None


@dataclass(frozen=True, eq=False)
class Kind:
    name: str
    phase: str | None
    match: Callable[[str], bool] | None = None
    brief: Callable[..., str] | None = None
    check: Check | None = None
    sent: tuple[tuple[str, str], ...] = ()
    docs: str = DOCS

    def fits(self, uid: str) -> bool:
        return self.match is None or self.match(uid)

    def role(self, label: str | None = None) -> str:
        """The agent's role for a unit of this kind (`label`: the unit's `kind` word, when the kind has several)."""
        return dict(self.sent)[label] if label else self.sent[0][1]

    def word(self, label: str | None = None) -> str:
        """The unit's `kind` word."""
        assert label is None or label in dict(self.sent), (self.name, label)
        return label or self.sent[0][0]


def is_(uid: str) -> Callable[[str], bool]:
    return lambda u: u == uid


def starts(*prefixes: str) -> Callable[[str], bool]:
    return lambda u: u.startswith(prefixes)


def of(*kinds: str) -> Callable[[str], bool]:
    """A group's unit `<kind>.<group>` of one of these kinds."""
    return lambda u: u.partition(".")[0] in kinds


def base(phase: str) -> str:
    """A phase without its round: `testfix3` -> `testfix`."""
    return phase.rstrip("0123456789")


def first(kinds: tuple[Kind, ...], phase: str, uid: str, part: str) -> Kind | None:
    """The kind of unit `uid` sent in `phase`, among those that have `part` ("brief" or "check"): the first record
    of the phase that fits."""
    b = base(phase)
    return next((k for k in kinds if getattr(k, part) is not None and k.phase == b and k.fits(uid)), None)
