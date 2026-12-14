"""Briefs for the materials: surveyor, writer, reviewer."""

from __future__ import annotations

from tak.core.util import TakError
from tak.phases.common.briefing import _common, _paths
from tak.phases.finish import matcheck
from tak.run import hints as H
from tak.run import scratch
from tak.source import deps
from tak.source import materials as M
from tak.testing import acceptance, schemas

# ---------------------------------------------------------------- materials
MAT_IDENTITY = """Who the project is (same rules for every repo):
- Keep the project's name. The README says once, near the top, that this is the {lang} version of the project
  (with a link to the original{remote}).
- A changelog keeps every old entry as it is (it is history) and gets one new entry on top: rewritten in {lang}.
  Do not make a changelog the source does not have.
- Every fact about the target comes from the target: its manifest, its `--help`, its code. Never invent a
  command, flag, option, path or feature. Drop what the target does not have, and say so where a user would look.
- Run the target's programs from a new folder of your scratch folder (`cd "$(mktemp -d -p {scratch})"`), never
  inside the target repo: a file they leave in the target fails the check. Do not run long jobs or anything that
  calls a paid service (an LLM, a cloud API); `--help` and quick offline commands are enough.
"""


def _mat_facts(ws) -> str:
    progs = matcheck.programs(ws)
    man = ws.target / ws.profile.target.manifest if ws.profile.target.manifest else None
    return "".join([
        "\n## Facts about the target\n",
        "".join(f"- program `{n}`: `{p}` (run `{p} --help`; build it first if it is missing: "
                f"`{ws.profile.target.build or 'see the manifest'}`)\n" for n, p in progs.items()) or
        "- no programs listed by the difftest harness: read the manifest and the entry points\n",
        _paths("Read", [man if man and man.exists() else "", acceptance.base.features_path(ws)
                        if acceptance.base.features_path(ws).exists() else "", deps.deps_md(ws)
                        if deps.deps_md(ws).exists() else ""])])


def _frame(ws, uid) -> tuple[str, str]:
    """What every materials brief starts from: (its Finish line, the target's identity block). Each reads the
    source's remote, the ones that show no identity too, as when one function built them all."""
    fin = f"Finish: `tak verify materials {uid} --ws {ws.root}` must print \"ok\": true.\n"
    remote = M.source_remote(ws)
    ident = MAT_IDENTITY.format(lang=ws.profile.target.lang, remote=f": {remote}" if remote else " if there is one",
                                scratch=scratch.folder(ws, "materials", uid))
    return fin, ident


def _group_parts(ws, uid) -> tuple:
    """A group's unit `<kind>.<group>`: (kind, group, its file pairs, their rows, the features its docs describe)."""
    kind, g = uid.split(".", 1)
    pairs = matcheck.groups(ws).get(g, [])
    rows = "".join(f"- `{ws.source / s}` -> `{ws.target / t}`\n" for s, t in pairs)
    ev = matcheck.evidence(ws, [s for s, _ in pairs])
    evs = ("\nUser-facing features the source docs here describe (from the acceptance feature list):\n"
           + "".join(f"- {e}\n" for e in ev)) if ev else ""
    return kind, g, pairs, rows, evs


def _kept_block(ws, inv, kept) -> str:
    """The files the analysis said stay as they are and the target does not hold (M.KEPT_ROLES): none, no word."""
    if not kept:
        return ""
    roles = "; ".join(f"`{r}`: {what}" for r, what in M.KEPT_ROLES.items() if any(f["role"] == r for f in kept))
    # These files were in no inventory, so no agent gave them a verdict and no step carried them: in 15 of 15 old
    # runs that had some, none was in the target (cmark: a copied `bench/stats.py` imports the copied library
    # `bench/statistics.py`, which stayed behind; tinydb: a docs theme; zlib: the docs of a folder the old build
    # does not compile; jsonnet: the three JavaScript libraries of its docs site, 3,232 files). The words say what
    # the rows are and that they need a verdict; whether to copy or drop is the surveyor's. One row per entry of
    # the analysis, not per directory: jsonnet's libraries are 1,029 directories.
    # measured on cmark (C to Rust: files of role vendored, unbuilt and interface) and tinydb (Python to Kotlin: a
    # docs theme): wrong 0 of 5 and 0 of 5 with the rows (with no rows no verdict can be given), where wrong is a
    # plan that fails its check, a code file of these roles given `rewrite`, a script copied without the library
    # it imports, or a theme dropped while the docs build that uses it is kept.
    return (f"\nThe inventory also lists {len(kept)} files that the analysis said stay as they are and that no code step\n"
            f"put in the target ({roles}).\nGive each a verdict too. One row per entry of the analysis:\n"
            "\n| path | role | files | size | the analysis says |\n|---|---|---|---|---|\n"
            + "\n".join(M.kept_rows(ws, inv)) + "\n")


def _survey(ws, tree, uid, _r) -> str:
    """The unit `plan`: a verdict for every non-code file, and the groups of the rewrites."""
    fin, _ = _frame(ws, uid)
    inv = M.inventory(ws)
    kept = M.kept(inv)
    plain = {"files": [f for f in inv["files"] if not f.get("role")]}
    have = M.target_noncode(ws)
    H.offer(ws, "materials.groups", f"the README alone; the other rewrite files by their directory, a directory cut "
            f"in parts of up to {M.budget_chars(ws)} characters of source", "tak/source/materials.py draft_groups",
            "the groups tak uses when the plan gives none")
    return "".join([
        "# Non-code files: what happens to each one\n", _common(ws),
        (f"\nThe code is migrated. The source also has {len(plain['files'])} files that are not code, not tests and not\n"
        f"vendored (README, docs, guides, licence, images, web pages, config...). They are listed in\n"
        f"`{M.mdir(ws) / 'inventory.json'}`. Give every one a verdict in `{M.plan_path(ws)}`\n"
        # the format by a command, not by the kit's code file (the story and the counts: tak/testing/schemas.py)
        f"(its format: `{schemas.cmd('materials')}`). One entry may cover a directory (path ends with /);\n"
        "the most specific entry wins.\n\n"
        "| verdict | when |\n|---|---|\n"
        "| `copy` | the file does not depend on the source language or its tools (licence, security policy, images) |\n"
        "| `rewrite` | people read it, and it talks about the source language, its tools, install steps, commands, flags,\n"
        "  file paths or code (README, guides, changelog, web page, dev hooks, editor or agent config) |\n"
        "| `regenerate` | a tool made it (generated docs, built sites, lock files); give `made_by` and `how` the user\n"
        "  can make it again with the target. tak does not run it; the report tells the user |\n"
        "| `drop` | junk (OS files, caches), or replaced by the target's own files (a package list the target manifest\n"
        "  replaces; package metadata goes to the manifest in another unit) |\n"
        "| `by_code` | the code phases already put it in the target (give that `target`) |\n\n"
        "Open a file when its name does not tell you. Keep the source layout unless the target's conventions need\n"
        "another place. A file the code owns in the target cannot be a copy or rewrite target.\n\n"
        "Then split the `rewrite` files into groups, one writer agent each, in `\"groups\"`: `[{\"id\": \"guide\",\n"
        "\"files\": [\"docs/guide/\", \"README.md\"]}]` (a file, or a directory ending with / for every rewrite file\n"
        "in it; every rewrite file in exactly one group; an id of letters, digits, - and _). Put together what a\n"
        f"writer should see at once (a guide and the pages it links), and keep a group under about "
        f"{M.budget_chars(ws)} characters\nof source so one agent can hold it. With no groups, tak uses its draft "
        "(in the hints).\n"),
        "\n| directory | files | size | kinds |\n|---|---|---|---|\n", "\n".join(M.summary(plain)), "\n",
        _kept_block(ws, inv, kept),
        (f"\nNon-code files already in the target ({len(have)}): {', '.join(have[:80])}"
        f"{' ...' if len(have) > 80 else ''}\n"),
        f"\nThe source repo is `{ws.source}`: read it, never change it.\n", fin])


def _manifest(ws, tree, uid, _r) -> str:
    """The unit `manifest`: the package metadata in the target's manifest."""
    fin, ident = _frame(ws, uid)
    return "".join([
        "# Package metadata in the target manifest\n", _common(ws), ident,
        (f"\nCopy the package metadata from the source's build files to `{ws.target / ws.profile.target.manifest}`:\n"
        "description, licence, authors, homepage / repository / docs links, keywords, categories, the readme path.\n"
        "Use the target's field names. Change no dependency, feature, build or workspace setting.\n"),
        _paths("Source build files", [ws.source / m for m in ws.profile.source.manifests
                                      if "*" not in m and (ws.source / m).exists()]),
        fin])


def _rewrite(ws, tree, uid, _r) -> str:
    """A group's rewrite (`rw.<group>`) or its fix after the review (`fx.<group>`)."""
    fin, ident = _frame(ws, uid)
    kind, g, _, rows, evs = _group_parts(ws, uid)
    review = ""
    if kind == M.FIX:
        probs = M.review_problems(ws, f"{M.REVIEW}.{g}")
        review = "\n## Fix these problems the review found\n" + "".join(
            f"- `{t}`: {p}\n" for t, ps in probs.items() for p in ps)
    return "".join([
        f"# Rewrite docs for the target: group `{g}`\n", _common(ws), ident,
        ("\nWrite each target file from its source file. Write it freely, so it reads well for a "
        f"{ws.profile.target.lang} user, but keep everything a user needs from the source version: what the\n"
        "project does, how to install, set up and use it, every feature and option the target has, examples, links,\n"
        "pictures. Replace the source language's tools and commands with the target's. Relative links and image\n"
        "paths must point at files in the target. Edit only the files listed here; never edit code.\n\n"),
        rows, evs, review, _mat_facts(ws), fin])


def _review_group(ws, tree, uid, _r) -> str:
    """A group's review (`rv.<group>`), or its review after the fix (`rv2.<group>`)."""
    fin, ident = _frame(ws, uid)
    _, g, pairs, rows, evs = _group_parts(ws, uid)
    return "".join([
        f"# Review the rewritten docs: group `{g}`\n", _common(ws), ident,
        ("\nRead each source file and its rewrite side by side. Run the target's programs (`--help`, and safe\n"
        "commands from the docs) to check what the docs claim. A problem is:\n"
        "- something a user needs that the source version has and the rewrite lost;\n"
        "- something made up: a command, flag, option, path, feature or number the target does not have;\n"
        f"- words left over from {ws.profile.source.lang} (its install command, test runner, file names) where the target differs;\n"
        "- a feature listed below that the rewrite does not describe.\n"
        "Say exactly where and what to change. Style is not a problem. Do not edit the docs.\n\n"),
        rows, evs, _mat_facts(ws),
        f"\nWrite `{M.review_path(ws, uid)}`: {{\"files\": {{\"<target path, as listed>\": {{\"ok\": true|false, "
        "\"problems\": [\"...\"]}}}}}}, one entry per file (target paths relative to the target repo: "
        + ", ".join(f"`{t}`" for _, t in pairs) + ").\n", fin])


def _unknown(ws, tree, uid, _r) -> str:
    """Any other unit of the phase: the same reads, then the error."""
    _frame(ws, uid)
    _group_parts(ws, uid)
    raise TakError(f"unknown materials unit {uid}")
