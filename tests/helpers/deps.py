"""A fake dep-lister: it answers every package of the draft as the draft does and adds nothing, so a test
about something else sees the deps phase as before the list step."""

from helpers.actions import units_of
from tak.core.util import write_json

WHY = "the fake lister answers as the draft does"


def lister_dispatch(a) -> bool:
    """A dispatch of the dep-lister."""
    if a.get("action") != "workflow":
        return False
    return any(u.get("agent") == "dep-lister" for u in units_of(a))


def write_list(ws, changes=None, drop=None):
    """list.json: each package of the draft with its draft_action (a why for a drop), then `changes` (name -> item:
    replaces that package's answer, or adds a package; None removes it)."""
    from tak.source import deps
    items = {p["name"]: {"name": p["name"], "action": p["draft_action"],
                         **({"why": WHY} if p["draft_action"] == "drop" else {})}
             for p in deps.draft(ws)["packages"]}
    for n, x in (changes or {}).items():
        if x is None:
            items.pop(n, None)
        else:
            items[n] = {"name": n, **x}
    write_json(deps.list_path(ws), {"packages": list(items.values())})


def list_by_draft(a):
    """Answer a dep-lister dispatch as the draft does, verify and close it."""
    from conftest import hand_in, ws_of

    from tak.source import deps
    w = ws_of(a)
    write_list(w)
    assert deps.verify_list(w)["ok"], deps.verify_list(w)["errors"]
    hand_in(w, a["label"])


def finish_list(ws, changes=None):
    """After `tak deps scan`: the list as the draft answers it (with `changes`), checked, and the final list written
    (what the deps phase does once the dep-lister passed)."""
    from tak.source import deps
    write_list(ws, changes)
    r = deps.verify_list(ws)
    assert r["ok"], r["errors"]
    return deps.finalize(ws)
