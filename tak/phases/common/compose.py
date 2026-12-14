"""What every brief gets around its own text: the kit's hints of this unit at its end, each of the kit's own words
it uses said once, where the kit is, and on top the notice of a run of the unit that died or was interrupted.
tak/phases/table.py `brief` finds the unit's kind and gives its builder here."""

from __future__ import annotations

from collections.abc import Callable

from tak.core.util import PLUGIN_ROOT, one_line
from tak.driver.dispatch import last_death, was_interrupted
from tak.phases.common.briefing import words
from tak.run import hints
from tak.run.ws import Workspace

# Show absolute paths to kit documentation so agents can locate it directly.
WHERE = ("\n## Where things are\n"
         "The kit (read only) is `{kit}`: every `tak/...` file this brief names is under it.\n")
INTERRUPTED = ("A previous run of this unit was interrupted (killed, stuck, or a session limit). "
               "Your files may hold partial work: continue from it, don't start over.")
DIED = ("A previous run of this unit ended without a result: {why}. This happens when one reply grows too long: "
        "the agent drafts a whole file (in its thinking, or in one Write) and the reply is cut at the output limit, "
        "so everything in it is lost and nothing reaches the disk. Keep what is already on disk and continue from it, "
        "in small steps.")


def _died(ws, phase, uid) -> str | None:
    """Why the unit's last run in this phase died of its agent's own doing."""
    return last_death(ws, (phase,), uid)


def framed(ws: Workspace, phase: str, uid: str, build: Callable[[], str]) -> str:
    """The brief of a unit: `build()` is its own text (the hints it offers while it is made are booked for this
    unit, and dropped when it fails)."""
    hints.start(ws, phase, uid)
    try:
        text = build()
    except BaseException:
        hints.drop(phase, uid)
        raise
    text += WHERE.format(kit=PLUGIN_ROOT)
    notes = hints.brief_section(ws, phase, uid)       # every hint of the brief, at its end, with one word for all
    text += words(text + notes) + notes         # the kit's own words the brief (or a hint) uses, each said once
    if why := _died(ws, phase, uid):
        text = f"> {DIED.format(why=one_line(why, 300))}\n\n" + text
    elif was_interrupted(ws, phase, uid):
        text = (f"> {INTERRUPTED}\n\n") + text
    return text
