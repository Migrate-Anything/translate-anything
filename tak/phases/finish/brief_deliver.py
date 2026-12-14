"""The brief of the delivery: the target put back inside a copy of the source repo (tak/testing/deliver/)."""

from __future__ import annotations

from tak.core.util import read_json
from tak.phases.common.briefing import _build_style, _common, last_failed
from tak.profiles.cards import load_build_system
from tak.run import delivercontract
from tak.run import hints as H
from tak.testing import deliver as D

TREE_LINES = 200        # baseline install paths shown per build
NAMES = 80              # exported names of a library shown


def _imports(ws, base: dict) -> str:
    """The names each old shared library takes from other libraries: the delivered one takes no others, except
    the target runtime's and names with a reason; never one of a group the old one takes no name of."""
    runtime, groups = D.libraries.imports_rules(ws)
    out = []
    for f, ns in sorted((base.get("imports") or {}).items()):
        shut = [f"{g} ({', '.join(pats)})" for g, pats in sorted(groups.items())
                if not any(D.libraries._hit(y, pats) for y in ns)]
        out.append(f"`{f}` takes only these {len(ns)} names from other libraries: {', '.join(ns[:NAMES])}"
                   f"{' ...' if len(ns) > NAMES else ''}. The delivered one takes no other name, except what the "
                   f"target's runtime needs ({', '.join(runtime)}): each one more is something the old library did "
                   f"not do, and a machine with an older {D.libraries.base_library(ws).removeprefix('the ')} may lack it. "
                   "A name the translated code really "
                   f"needs passes with its reason in `{D.commands.notes_path(ws)}`, as {{\"<name>\": \"<why>\"}}"
                   + (f"; no reason lets in a name of these groups, which the old library never uses: "
                      f"{'; '.join(shut)}" if shut else "") + ".\n")
    return "".join(out)


def _texts(ws, name: str, base: dict) -> str:
    """The installed text files the delivered build installs with the source's content."""
    texts, unstable = base.get("texts") or {}, base.get("unstable") or []
    judged = sorted(f for f in texts if f not in unstable)
    if not judged:
        return ""
    return (f"The {len(judged)} text files it installs ({', '.join(f'`{f}`' for f in judged[:12])}"
            f"{' ...' if len(judged) > 12 else ''}) say how to use what is installed (package files of the build "
            "system, generated headers, scripts): the delivered build installs each with the same content, the "
            "install and build folders, blank lines and spaces at line ends aside. A static build's package file "
            "that says SHARED, or loses a define, breaks every program that reads it while each file is in its place. "
            f"The source's, as compared: `{delivercontract.texts_dir(ws, name)}/`. A difference that is right passes with its reason "
            f"in `{D.commands.notes_path(ws)}`, as {{\"<install path>\": \"<why>\"}}."
            + (f" Not judged, as the source's own build installs them with other content from another folder: "
               f"{', '.join(f'`{f}`' for f in unstable[:12])}." if unstable else "") + "\n")


def _systems(ws, c: dict) -> None:
    """The rules of each build system the source's builds use (found by their build folders: the baseline's
    systems), and what `tak verify deliver` checks of it."""
    tg = ws.profile.target
    holes = {"build_cmd": tg.build, "artifact": tg.binaries, "link_flags": ""}   # the delivered build, not a library
    names = sorted({n for b in c["build"]
                    for n in read_json(delivercontract.baseline_path(ws, b["name"]), default={}).get("systems") or {}})
    for n in names:
        s = load_build_system(n)
        H.offer(ws, f"deliver.build_card.{n}",
                f"## Build system `{n}`\n" + s.notes(holes)
                + "".join(f"\n`tak verify deliver` runs its `{ch.name}` check on each build folder; a finding the "
                          f"source's build does not have is advice, with your reason when you give one in "
                          f"`{D.commands.notes_path(ws)}` as {{\"{n}/{ch.name}\": \"<why>\"}}: {ch.what}. Fix: {ch.fix}.\n"
                          for ch in s.checks),
                f"profiles/builds/{n}/", "the kit's rules for this build system, found by its build folders")


def _bugs_note(ws) -> str:
    """What became of the failures the deliverer said were the code's (tak deliver code-bug)."""
    bugs = D.rounds.read_bugs(ws)
    if not bugs:
        return ""
    sent = [k for k, x in bugs.items() if x.get("status") == "sent"]
    again = (ws.state.get("deliver") or {}).get("reopened", 0) >= 1
    return ("\n## Failures of the code you (or an earlier try) reported\n"
            + "".join(f"- `{x['file']}` ({x['kind']} {x['i']} of build `{x['build']}`): {x['why']}"
                      f" [{x.get('status')}]\n" for x in bugs.values())
            + (f"The fix loop ran again for {len(sent)} of them; the delivered repo above is made again from the "
               "fixed target, with what you did before put back (your build glue, the files you deleted). "
               if sent else "")
            + ("No fix round is left in this run: a failure of the code you report now is listed in REPORT.md as "
               "the code's; deliver what you can.\n" if again else "\n"))


def _measure_note(ws, p: dict) -> str:
    """The target's files only for the kit's measures, left out of the delivered repo."""
    m = p.get("measure") or {}
    if not m:
        return ""
    rows = "".join(f"\n- `{r}`: {why}" for r, why in sorted(m.items())[:30]) + (
        f"\n- ... {len(m) - 30} more in `{delivercontract.ddir(ws) / 'placed.json'}` (`measure`)" if len(m) > 30 else "")
    return (f"\n\nThese {len(m)} target files were not put in: they are only for the kit's measures (a difftest "
            f"driver, an acceptance case's snippet), not the product:{rows}\n"
            "If a manifest or build file still names one (a binary target, a module list, a package's `bin`), take "
            "that out. If one must ship (the user asks for the examples), copy it from the target and say why in "
            f"`{D.commands.notes_path(ws)}`, under its path here: {{\"<path>\": \"<why>\"}}.")


def _unheld_note(ws, p: dict) -> str:
    """The placed files on no book of tak's that the deliverer may delete: the ones that are no code file of the
    target (a code file stays whatever it is: `deliver.code`)."""
    exts = tuple(ws.profile.target.exts)
    un = [r for r in p.get("unheld") or [] if not (exts and r.endswith(exts))]
    if not un:
        return ""
    rows = ", ".join(f"`{r}`" for r in un[:30]) + (
        f", ... {len(un) - 30} more in `{delivercontract.ddir(ws) / 'placed.json'}` (`unheld`)" if len(un) > 30 else "")
    # The agent of a test-writing unit ran the new program in the target with `2>err.txt ... > out.txt`; such files
    # were committed, placed here and called the product, and the deliverer, told nothing of them, left them in. tak
    # cannot delete them itself: in 95 old workspaces 11 hold such leftovers and 33 hold real code on no book (a
    # header, test data), and nothing but reading a file tells the two apart.
    # measured: wrong 5 of 5 without it, 0 of 5 with it (right = the leftovers gone, the real files still there).
    return (f"\n\nThese {len(un)} files came with the target although no step of the migration lists them (no unit "
            f"owns them; no measure, test or docs step names them): {rows}. One that is only what a try-out command "
            "left behind (its output, a log, a dump) is not the product: delete it here. Any other stays as it is.")


def _own_tests_note(ws, p: dict) -> str:
    """The placed files that hold tests units wrote for their own code (placed.json `own_tests`), the deliverer's
    to delete when they hold nothing else."""
    own = p.get("own_tests") or {}
    if not own:
        return ""
    rows = ", ".join(f"`{r}`" for r in sorted(own)[:30]) + (
        f", ... {len(own) - 30} more in `{delivercontract.ddir(ws) / 'placed.json'}` (`own_tests`)" if len(own) > 30
        else "")
    # The implement units wrote test files for their own code (an implementer may add tests); the delivered repo
    # held them next to the translated tests, as the product's, and a scan of the whole tree by the one who received
    # it tripped on them. The deliverer was told nothing of them, and `deliver.code` refused a deleted code file. tak
    # cannot delete them itself: where a profile names no place for tests, a file of the book may hold code of the
    # product too, and nothing but reading it tells.
    # measured: wrong 5 of 5 without it, 0 of 5 with it; on a second repo with one such file, 0 of 5 with it.
    return (f"\n\nThese {len(own)} files hold tests that units of the migration wrote to check their own code; the "
            f"source has no such tests: {rows}. One that holds nothing but such tests (and what only they use) is "
            "not the product: delete it here, and take it out of any manifest or build file that names it. One that "
            "also holds code of the product stays as it is.")


def _deliver(ws, _tree, uid, _r) -> str:
    c = delivercontract.contract(ws)
    d = delivercontract.delivered(ws)
    p = D.place.placed(ws)
    t = ws.profile.target
    last = ws.receipt(delivercontract.PHASE, uid)
    builds = []
    for b in c["build"]:
        base = read_json(delivercontract.baseline_path(ws, b["name"]), default={})
        tree = base.get("tree", {})
        libs = base.get("exports") or {}
        rows = [f"    {f}  ({k})" for f, k in sorted(tree.items())]
        cmds, whose = D.commands.commands_of(ws, b, "delivered")
        builds.append(f"### Build `{b['name']}`\n"
                      + ({"contract": "The contract's commands (the user's: they stay):\n",
                          "recipe": "The source's own commands (its recipe; the delivered repo keeps the same way to "
                                    "build):\n",
                          "deliverer": "Your commands (build.json):\n"}.get(whose, "")
                         if cmds else "No command builds it yet: write them in build.json (below).\n")
                      + "".join(f"- `{x}`\n" for x in cmds)
                      + ("Then these checks must exit 0:\n" + "".join(f"- `{x}`\n" for x in b["checks"])
                         if b["checks"] else "")
                      + (f"The source has no such build (the contract says `source = false`): the build is new, and "
                         f"the contract lists the {len(tree)} paths it must install, no more, no fewer, the same kinds "
                         "(file, executable, symlink to the same target):\n```\n" if base.get("from_contract") else
                         f"The source's build installs these {len(tree)} paths (the delivered build must install the "
                         "same paths, the same kinds: file, executable, symlink to the same target):\n```\n")
                      + "\n".join(rows[:TREE_LINES])
                      + (f"\n    ... {len(rows) - TREE_LINES} more in {delivercontract.baseline_path(ws, b['name'])}"
                         if len(rows) > TREE_LINES else "") + "\n```\n"
                      + _texts(ws, b["name"], base)
                      + "".join(f"`{f}` is a shared library: the delivered one exports exactly the {len(ns)} names the "
                                f"source's exports, no fewer (programs outside the repo link them) and no more (they "
                                f"could clash with the programs' own names): {', '.join(ns[:NAMES])}"
                                f"{' ...' if len(ns) > NAMES else ''} (all: `{delivercontract.baseline_path(ws, b['name'])}`, "
                                "`exports`).\n" for f, ns in sorted(libs.items()))
                      + "".join(f"`{f}` needs only {', '.join(f'`{x}`' for x in ns) or 'no library'} at run time: the "
                                "delivered one needs no other library (the loader aside), or a machine that ran "
                                "programs with the old one may not run them now"
                                + (f", and a program that links only {D.libraries.base_library(ws)} loads it with every "
                                   "name found (the check tries)" if (base.get("loads") or {}).get(f) == "" else "")
                                + ".\n" for f, ns in sorted((base.get("needs") or {}).items()))
                      + _imports(ws, base))
    _build_style(ws)
    if any(read_json(delivercontract.baseline_path(ws, b["name"]), default={}).get("exports") for b in c["build"]):
        H.offer(ws, "deliver.library", "A shared library the old build installed keeps its soname (the name "
                "programs outside the repo recorded when they were linked to it), not only its file name.",
                "tak/phases/finish/brief_deliver.py (the kit's own advice)", "No check of tak reads a soname.")
    fix = "".join(f"\nShared libraries ({b.kind}): {b.library_fix}.\n" for b in D.libraries._library_boundaries(ws, "library_fix")
                  if any(read_json(delivercontract.baseline_path(ws, x["name"]), default={}).get("needs") for x in c["build"]))
    _systems(ws, c)
    return "".join([
        "# Deliver the target inside the source repo\n", _common(ws),
        f"\nThe migration is done: the target repo holds the {t.lang} code. This run's delivery contract "
        f"(`{delivercontract.contract_path(ws)}`) asks for it back inside the original repo, built by the repo's own build, so that "
        "from the outside nothing changed: the same build commands, the same installed files.\n\n"
        f"tak made the delivered repo `{d}` (write ONLY there): {p.get('start', 'a copy of the source')}, with the "
        f"target's {len(p.get('files', {}))} files put at `{c['place']}` (list: `{delivercontract.ddir(ws) / 'placed.json'}`)."
        + (f" These {len(p['replaced'])} files of the repo were replaced by the target's (merge back what the repo "
           f"still needs, e.g. ignore rules): {p['replaced'][:20]}." if p.get("replaced") else "")
        + (f" These target files were not put in, because the contract keeps the repo's: {p['skipped'][:20]}."
           if p.get("skipped") else "") + _measure_note(ws, p) + _unheld_note(ws, p) + _own_tests_note(ws, p) + "\n\n"
        "Your job:\n"
        f"1. Delete every file the contract deletes ({', '.join(f'`{x}`' for x in c['delete']) or 'none'}), except "
        f"the kept ones ({', '.join(f'`{x}`' for x in c['keep']) or 'none'}): those stay byte for byte. Take the "
        "deleted files out of the build too.\n"
        + ("   The contract keeps no binary interface (`abi = false`): a kept header is a document now, not "
           "installed unless the contract's install list names it, and the new library exports the target's API "
           "(the spec), not the old library's names.\n" if not c.get("abi", True) else "") +
        f"2. Make the repo's own build build the target instead of the old code (it may call `{t.build or t.check}` "
        "or the target's build tool from the repo's build files) and install the target's output where the old "
        "build installed its own: same file names, same symlinks, same executable bits. Everything the build needs "
        "is in the repo: it runs from a clean copy with nothing else around it"
        + (f", with this environment: {c['env']}" if c["env"] else "") + ".\n"
        f"3. Do not change the target's code files (`{'`, `'.join(t.exts)}`): a bug there is the migration's, not "
        "the delivery's. You may change the target's manifests and add build glue. When a command or check fails "
        "because of the code (a file not formatted the language's way, a failing test, an import the contract "
        "forbids, a name the API lacks), report each such file once: `tak deliver code-bug <file> --command "
        "\"<the command or check as listed below, or its label>\" --why \"<a line of its output that shows the "
        f"cause in that file>\" --ws {ws.root}` (after `tak verify deliver` ran, so tak has the output). tak sends "
        "them back to the units that wrote the code for a fix round, and you get the repo again after it: finish "
        "the rest of your job, then return; do not spend your tries on them.\n"
        "4. Build only in a temp copy, or in a folder the contract ignores "
        f"({', '.join(f'`{x}`' for x in c['ignore']) or 'none'}): any other file you leave in the repo is "
        "delivered. Do not run git in it; tak commits.\n"
        + (f"\nThe run's spec (`{ws.spec_path}`) is the user's requirement: read what it says about the build and the install.\n"
           if ws.spec_path.exists() else "")
        + fix
        + f"\n## Your build.json (`{D.commands.build_path(ws)}`, optional)\n"
        '`{"builds": {"<build>": {"commands": [...], "why": "...", "checks": [...]}}}`:\n'
        "- `commands`: how a build installs when no command is listed below (a build the source does not have). "
        "The contract's commands always stay; the source's stay unless you need others, and then `why` says why "
        "(users call the repo's build another way: shown as advice).\n"
        "- `checks`: your own checks of the build system you changed, run after the install in the delivered build's "
        "copy and in the source's (`{prefix}` its install folder): a parallel build from clean, a second build "
        "that does nothing, a program of the install that runs. One that passes on the source and fails delivered "
        "fails the check. Give at least one when the build system is one the hints have no rules for.\n"
        + "\n## The builds the check runs, each from a clean copy\n"
        "`{prefix}` is a fresh install folder (also `$TAK_PREFIX`).\n\n" + "\n".join(builds),
        last_failed(last),
        _bugs_note(ws),
        (f"\nFinish: `tak verify deliver --ws {ws.root}` must print \"ok\": true. It runs every build above from a "
        "clean copy, so it can take a long time: give the command a long timeout, or run it in the background and "
        "wait for it.\n")])
