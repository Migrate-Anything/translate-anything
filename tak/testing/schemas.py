"""The format texts of the files an agent writes for the kit, by name: `tak schema <name>` prints one.

A brief that needs a format names the command (`cmd`), never the kit's code file. A brief that points at a kit
file's docstring sends the agent into the file: it reads the code around the docstring, then the other kit files the
docstring names (the agent that builds the measure opened kit code in every one of seven runs, and kit code was a
sixth of everything it read). Wrong = that agent or a sub agent of its opens a file of the kit's code; measured on one
small Python repo: wrong 5 of 5 with the file pointers, 0 of 5 with the command (twice), and the agent writes as many
cases in the same time.

Each text is the constant SCHEMA of the module that reads the file, so it changes with the code. It is written for
one reader, the agent that writes the file: the keys, how tak uses each one, what the check refuses. It names no
file and no function of the kit (tests/testing/test_schemas.py), and it is one of the words an agent reads: a change
to it is measured first (the step run again 5 times, before and after the change).

A module whose own check message names its text (the corpus, reach) writes the command as it is: this file imports
that module, so the module cannot import this one.
"""

from __future__ import annotations

from tak.core.util import TakError
from tak.source import materials
from tak.testing import acceptance, kept, stub
from tak.testing.diff import corpus, difftest, reach

TEXTS = {
    "difftest": difftest.SCHEMA,
    "corpus": corpus.SCHEMA,
    "reach": reach.SCHEMA,
    "stub": stub.SCHEMA,
    "acceptance": acceptance.SCHEMA,
    "kept": kept.SCHEMA,
    "materials": materials.SCHEMA,
}


def text(name: str) -> str:
    """The format text `name`."""
    if name not in TEXTS:
        raise TakError(f"tak has no format text `{name}`; it has: {', '.join(TEXTS)}")
    return TEXTS[name]


def cmd(name: str) -> str:
    """The command that prints the format text `name`, as a brief writes it."""
    text(name)
    return f"tak schema {name}"
