"""The delivery's lines in REPORT.md."""

from __future__ import annotations

from tak.core.util import (
    TakError,
    one_line,
)
from tak.run.delivercontract import (
    PHASE,
    TREE_SHOWN,
    UID,
    _base,
    active,
    contract,
    contract_path,
    ddir,
    delivered,
    overridden_line,
)
from tak.run.ws import Workspace
from tak.testing.deliver.commands import reasons
from tak.testing.deliver.install import baseline_errors, baselined
from tak.testing.deliver.libraries import base_library, imports_rules, new_imports
from tak.testing.deliver.place import (
    measure_files,
    measure_of,
    overlay_changed,
    overlay_dir,
    own_tests,
    placed,
    prepared,
    target_files,
    unheld,
)
from tak.testing.deliver.rounds import read_bugs
from tak.testing.target import tfiles

UNHELD_SHOWN = 12        # files on no book REPORT.md names in the Delivery (its own section, with no contract: 30)


# ---------------------------------------------------------------- report
def headline(ws: Workspace) -> list[str]:
    """REPORT.md's first lines when the delivered repo did not pass its check: it is there (committed as "tak:
    delivery failed its check"), and a person or a grader must not take it for a delivery."""
    if not active(ws) or not delivered(ws).is_dir():
        return []
    rec = ws.receipt(PHASE, UID) or {}
    if rec.get("ok"):
        return []
    errs = rec.get("errors") or ["no check ran"]
    first = one_line(str(errs[0]), 400)
    left = [x for x in read_bugs(ws).values() if x.get("status") == "left"]
    return [f"> **The delivery did not pass its check.** `{delivered(ws)}` is what the deliverer left (git: \"tak: "
            f"delivery failed its check\"); {len(errs)} problems, the first: {first}"
            + (f" The deliverer says {len(left)} of them are the code's: "
               + ", ".join(f"`{x['file']}`" for x in left[:8]) + "." if left else "")
            + " (Delivery, below.)", ""]


def section(ws: Workspace) -> list[str]:
    if not active(ws):
        return []
    out = ["## Delivery", "", (f"The run's delivery contract (`{contract_path(ws)}`) asks for the target inside the "
           "source repo, with the repo's own build.")]
    try:
        c = contract(ws)
    except TakError as e:
        return out + ["", f"The contract does not load: {e}", ""]
    bad = baseline_errors(ws) if baselined(ws) else []
    if not baselined(ws) or bad:
        return out + ["", "The source's own build did not run with the contract's commands, so there was nothing to "
                      "check a delivery against" + (f": {bad[:3]}" if bad else "."), ""]
    p = placed(ws)
    rec = ws.receipt(PHASE, UID) or {}
    out += ["", f"The delivered repo is `{delivered(ws)}`: {p.get('start', '?')}, with the target's "
            f"{len(p.get('files', []))} files at `{c['place']}`."
            + (f" The target's files replaced {len(p['replaced'])} of the repo's." if p.get("replaced") else "")
            + _measure_line(ws, p) + _unheld_line(ws) + _own_tests_line(ws)
            + (f" Of the contract's two lists: {line}." if (line := overridden_line(ws)) else ""),
            "", "| build | installed by the source | delivered build |", "|---|---|---|"]
    for b in c["build"]:
        base = _base(ws, b["name"])
        got = rec.get("builds", {}).get(b["name"])
        out.append(f"| `{b['name']}` | {len(base.get('tree', {}))} paths"
                   + (" (no such build: the contract's list)" if base.get("from_contract") else "") + " | "
                   + ("not run" if got is None else f"{'ok' if got['ok'] else 'failed'}, {got['installed']} paths")
                   + " |")
    libs = []
    for b in c["build"]:
        base = _base(ws, b["name"])
        got = rec.get("builds", {}).get(b["name"]) or {}
        for f, old in sorted((base.get("needs") or {}).items()):
            new = (got.get("needs") or {}).get(f)
            ld = (got.get("loads") or {}).get(f)
            libs.append(f"| `{b['name']}` | `{f}` | {', '.join(old) or 'nothing'} | "
                        + ("not checked" if new is None else ", ".join(new) or "nothing") + " | "
                        + ("not checked" if ld is None else "yes" if not ld else
                           f"**no**: {ld[:200]}" if not (base.get("loads") or {}).get(f) else
                           "no (nor the source's)") + " |")
    out += tree_section(ws, c, rec) + imports_section(ws, c, rec) + texts_section(ws, c, rec) \
        + findings_section(ws, c, rec)
    if libs:
        out += ["", (f"Shared libraries: what each needs at run time, and whether a program with only "
                f"{base_library(ws)} loads it (the delivered one may need no library the source's did not, besides the loader):"), "",
                "| build | library | the source's needs | the delivered one needs | it loads |", "|---|---|---|---|---|"
                ] + libs
    if rec.get("ok"):
        said = any((v.get("tree") or {}).get("reason") for v in rec.get("builds", {}).values())
        out += ["", ("It passed its check: the old files are gone, the kept ones are unchanged, and every build of a "
                "clean copy installs the same paths as the source's"
                + (" (or another, with the deliverer's reason above)" if said else "")
                + ", its text files with the same content.")]
    else:
        out += ["", "**It did not pass its check.** Still wrong:", ""] + \
               [f"- {one_line(e, 400)}" for e in rec.get("errors", ["not checked"])[:10]]
    if ch := overlay_changed(ws, c["ignore"]):
        out += ["", (f"The fix loop ran again for failures the deliverer said were the code's, and its agent changed "
                     f"{len(ch)} of the files the deliverer had written besides the code (`{overlay_dir(ws)}/files/`; "
                     "it may, when a change of the code needs it: a build file that names a file it moved). No rule "
                     "judged these changes, and the deliverer worked on from them: "
                     + ", ".join(f"`{f}`" for f in ch[:20]) + (" ..." if len(ch) > 20 else "") + ".")]
    return out + ["", (f"Copy it into a repo with `tak deliver export <dir> --ws {ws.root}` (the folder ends up with "
                      "exactly these files; its `.git` stays)."), ""]


MEASURE_SHOWN = 12       # measure files REPORT.md names


def _measure_line(ws: Workspace, p: dict) -> str:
    """REPORT.md, Delivery: the target's files only for the kit's measures, left out (and those the deliverer put
    back, with its reason)."""
    m = p.get("measure") or {}
    if not m:
        return ""
    why = reasons(ws)
    back = {r: why[r] for r in m if r in why and (delivered(ws) / r).exists()}
    names = ", ".join(f"`{r}`" for r in sorted(m)[:MEASURE_SHOWN]) + (" ..." if len(m) > MEASURE_SHOWN else "")
    return (f" {len(m) - len(back)} files of the target are only for the kit's measures (difftest drivers, "
            f"acceptance snippets) and were left out: {names}."
            + ("".join(f" The deliverer put `{r}` back: {w}." for r, w in sorted(back.items())) if back else ""))


def _names(fs: list[str], shown: int) -> str:
    return ", ".join(f"`{r}`" for r in fs[:shown]) + (" ..." if len(fs) > shown else "")


def _unheld_line(ws: Workspace) -> str:
    """REPORT.md, Delivery: the target's files on no book of tak's that were placed, the ones the deliverer deleted
    and the ones delivered as they are."""
    u = unheld(ws)
    if u["where"] != "delivered" or not (u["files"] or u["deleted"]):
        return ""
    gone, here = u["deleted"], u["files"]
    return (f" {len(gone) + len(here)} of the target's files are on no book of tak's (no unit owns them; no measure, "
            "test or docs step lists them)"
            + (f": the deliverer deleted {len(gone)} ({_names(gone, UNHELD_SHOWN)})" if gone else "")
            + ((";" if gone else ":") + f" {len(here)} are delivered as they are: {_names(here, UNHELD_SHOWN)}"
               if here else "")
            + f" (`{ddir(ws) / 'placed.json'}`, `unheld`).")


def _own_tests_line(ws: Workspace) -> str:
    """REPORT.md, Delivery: the placed files that hold tests units wrote for their own code, the ones the deliverer
    deleted and the ones delivered as they are."""
    u = own_tests(ws)
    if u["where"] != "delivered" or not (u["files"] or u["deleted"]):
        return ""
    gone, here = u["deleted"], u["files"]
    return (f" {len(gone) + len(here)} of the target's files hold tests that units of the migration wrote to check "
            "their own code (the source has no such tests; they stay in the target folder)"
            + (f": the deliverer deleted {len(gone)} ({_names(gone, UNHELD_SHOWN)})" if gone else "")
            + ((";" if gone else ":") + f" {len(here)} are delivered as they are: {_names(here, UNHELD_SHOWN)}"
               if here else "")
            + f" (`{ddir(ws) / 'placed.json'}`, `own_tests`).")


def own_tests_section(ws: Workspace) -> list[str]:
    """REPORT.md for a run with no delivered repo: target/ is what the user gets, and it holds the files of tests
    units wrote for their own code. Nothing is deleted; the section names them."""
    u = own_tests(ws)
    if u["where"] != "target" or not u["files"]:
        return []
    fs = u["files"]
    return ["## Tests the units wrote", "",
            (f"`{ws.target}` holds {len(fs)} files with tests that units of the migration wrote to check their own "
             "code. The source has no such tests: they are not translations of its tests. Each test round ran "
             "them. A file that holds nothing but such tests is not the product; look before you ship:"), ""] \
        + [f"- `{f}`" for f in fs[:30]] + ([f"- ... {len(fs) - 30} more"] if len(fs) > 30 else []) + [""]


def unheld_section(ws: Workspace) -> list[str]:
    """REPORT.md for a run with no delivered repo: target/ is what the user gets, and nobody looked at its files
    that are on no book of tak's. Nothing is deleted; the section names them."""
    u = unheld(ws)
    if u["where"] != "target" or not u["files"]:
        return []
    fs = u["files"]
    return ["## Files on no book", "",
            (f"`{ws.target}` holds {len(fs)} files that no unit of the plan owns and no measure, test or docs step "
             "lists. tak commits them with the code. Some are real (a file a unit wrote and did not list), some are "
             "what a command an agent ran there left behind. Look before you ship:"), ""] \
        + [f"- `{f}`" for f in fs[:30]] + ([f"- ... {len(fs) - 30} more"] if len(fs) > 30 else []) + [""]


MOVED_SHOWN = 30         # moved files REPORT.md names


def moved_section(ws: Workspace) -> list[str]:
    """REPORT.md: the files the agent of a fix loop moved after a book of tak's named them. The books keep the old
    path and are read with the new one (tak/run/moved.py), which is a pairing made from the target's history: a
    person reads here which files were paired and on what evidence, most of all the ones paired by their name
    alone. Nothing when no file of a book moved."""
    rows = tfiles.moved_files(ws)
    if not rows:
        return []
    named = sum(1 for r in rows if r["by"] == "name")

    def how(r: dict) -> str:
        if r["by"] == "name":
            return "same file name, written again"
        return f"{r['score']}% of the text is the same" if r["score"] is not None else "paired by git"
    return ["## Files that changed place", "",
            (f"{len(rows)} files of `{ws.target}` were moved after a plan or a test unit named them: the agent of a "
             "fix loop owns every file and may move one. tak's books keep the path they were written with, and "
             "each of these files is read under the path it has now (its unit still owns it; a translated test is "
             "still one). The pairs come from the target's own git history: two files are one when half of the "
             "text or more is the same"
             + (f". {named} were written again in the same round and are paired by their file name alone (one "
                "file gone and one come with that name in one commit): look at those" if named else "") + "."),
            ""] \
        + [f"- `{r['from']}` → `{r['to']}` ({r['what']}; {how(r)})" for r in rows[:MOVED_SHOWN]] \
        + ([f"- ... {len(rows) - MOVED_SHOWN} more"] if len(rows) > MOVED_SHOWN else []) + [""]


def measure_section(ws: Workspace) -> list[str]:
    """REPORT.md for a run with no delivery contract: target/ is what the user gets, and it still holds the files
    only the kit's measures use (each round ran them). Nothing is deleted; the section names them."""
    if active(ws) or not ws.target.is_dir():
        return []
    try:
        mf = measure_files(ws)
        files = [f for f in target_files(ws) if measure_of(f, mf)]
    except TakError:
        return []
    if not files:
        return []
    rows = sorted({r: why for r, why in mf.items() if any(f == r or f.startswith(r) for f in files)}.items())
    return ["## Files only for measuring", "",
            (f"`{ws.target}` holds {len(files)} files the kit's measures added and use (a difftest driver, an "
             "acceptance case's snippet), not the product. They stay so the checks can run again; delete them "
             "before you ship the code:"), "", "| path in the target | used by |", "|---|---|"] \
        + [f"| `{r}` | {why} |" for r, why in rows] + [""]


def imports_section(ws: Workspace, c: dict, rec: dict) -> list[str]:
    """REPORT.md: per delivered library, the names it takes that the old one does not, by the target's runtime or
    with the deliverer's reason."""
    runtime, _ = imports_rules(ws)
    why, rows, said = reasons(ws), [], []
    for b in c["build"]:
        base = _base(ws, b["name"])
        got = (rec.get("builds", {}).get(b["name"]) or {}).get("imports") or {}
        for f, old in sorted((base.get("imports") or {}).items()):
            if f not in got:
                continue
            more = sorted(set(got[f]) - set(old))
            new = new_imports(old, got[f], runtime)
            given = [x for x in new if x in why]
            rows.append(f"| `{b['name']}` | `{f}` | {len(old)} | {len(got[f])} | {len(more) - len(new)} | "
                        f"{len(given)} | {len(new) - len(given)} |")
            said += [x for x in given if x not in said]
    if not rows:
        return []
    return (["", ("Names each shared library takes from other libraries (the delivered one may take only the source's, "
             "the target's runtime's, and names the deliverer gave a reason for):"), "",
             ("| build | library | the source's | the delivered one's | more, the runtime's | more, with a reason | "
             "more, no reason |"), "|---|---|---|---|---|---|---|"] + rows
            + ([""] + [f"- `{x}`: {why[x][:300]}" for x in said] if said else []))


def tree_section(ws: Workspace, c: dict, rec: dict) -> list[str]:
    """REPORT.md: the install paths a delivered build has other than the source's build (missing, more, another
    kind) that passed with the deliverer's reason, and the reason."""
    why = reasons(ws)
    rows = [f"- `{b['name']}`: `{f}`: {why.get(f, '')[:300]}" for b in c["build"]
            for f in ((rec.get("builds", {}).get(b["name"]) or {}).get("tree") or {}).get("reason") or []]
    if not rows:
        return []
    return ["", ("Install paths other than the source's build's (missing, more, or of another kind), with the "
                 "deliverer's reason:"), ""] + rows


def texts_section(ws: Workspace, c: dict, rec: dict) -> list[str]:
    """REPORT.md: per build, how many installed text files have the source's content, the ones that differ with
    the deliverer's reason (and the reason), and the ones the source's own build does not install the same twice."""
    why, rows, said = reasons(ws), [], []
    for b in c["build"]:
        t = (rec.get("builds", {}).get(b["name"]) or {}).get("texts")
        if t is None:
            continue
        judged = t["same"] + len(t["differ"]) + len(t["reason"])
        rows.append(f"| `{b['name']}` | {t['same']}/{judged} | {len(t['reason'])} | {len(t['differ'])} | "
                    f"{len(t['unstable'])} |")
        said += [f for f in t["reason"] if f not in said]
    if not rows:
        return []
    return (["", ("Installed text files with the source's content (the install and build folders, blank lines and "
             "spaces at line ends aside; not judged: files the source's own build, run twice from two folders, does "
             "not install the same):"), "",
             "| build | same content | differ, with a reason | differ, no reason | not judged |", "|---|---|---|---|---|"]
            + rows + ([""] + [f"- `{f}`: {why.get(f, '')[:300]}" for f in said] if said else []))


def findings_section(ws: Workspace, c: dict, rec: dict) -> list[str]:
    """REPORT.md: per build and check of its build system, the source's findings and the delivered build's new
    ones (listed)."""
    rows, new_all = [], []
    for b in c["build"]:
        want = _base(ws, b["name"]).get("findings") or {}
        got = (rec.get("builds", {}).get(b["name"]) or {}).get("findings")
        for key in sorted(set(want) | set(got or {})):
            new = None if got is None else sorted(set(got.get(key) or []) - set(want.get(key) or []))
            rows.append(f"| `{b['name']}` | `{key}` | {len(want.get(key) or [])} | "
                        + ("not checked" if new is None else str(len(new))) + " |")
            new_all += [f"- `{b['name']}`, `{key}`: {x}" for x in (new or [])[:TREE_SHOWN]]
    if not rows:
        return []
    return (["", ("Checks of the build system (profiles/builds/), run on the build folders of the source's build and "
             "of the delivered one (the delivered one may have no finding the source's does not):"), "",
             "| build | check | the source's findings | new in the delivered build |", "|---|---|---|---|"]
            + rows + ([""] + new_all if new_all else []))


def status(ws: Workspace) -> dict:
    if not active(ws):
        return {}
    rec = ws.receipt(PHASE, UID) or {}
    return {"prepared": prepared(ws), "ok": bool(rec.get("ok")), "errors": len(rec.get("errors", []))}
