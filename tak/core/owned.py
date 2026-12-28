"""What sits under a workspace's .tak/, and which of it only tak writes: one list for the two readers.

NAMES: every name that may sit right under .tak/, whoever writes it. tak/run/scratch.py calls any other entry a
stray (an agent's file left where it does not belong).
PROTECTED, PATTERNS: the paths under .tak/ (relative to it; a module's records under modules/<id>/ follow the same
rules) that only tak writes; hooks/guard.py denies an agent's file tool there. The rest of .tak/ is agents' answers
and drafts (a `draft/` folder tak checks and freezes, e.g. recipes/draft/, review/draft/), or tak's records an agent
has no reason to touch. Phase freezes (analyze/ after analyze, deps/ after deps, the measures during the test-fix
loop) are the guard's own rules, not here. One folder of tak's records is an agent's to write too:
deliver/overlay/files/, what the deliverer wrote, for the agent of a fix loop that runs again.

A new record under .tak/: its name goes in NAMES (tests/core/test_scratch.py reads the code for names), and, when no
agent may write it, in PROTECTED.
hooks/guard.py loads this file by its path, outside the tak package: standard library only, no import of tak.
"""

from __future__ import annotations

import re

NAMES = frozenset({
    "acceptance", "analyze", "attempts", "boundary", "budget.json", "build", "commands", "decisions", "deliver",
    "deliver_notes.json", "deps", "difftest", "dispatch", "drafts", "env", "fix", "gen", "guard", "hints", "hybrid",
    "implement", "integrate", "integrate.json", "interrupts", "job.json", "job.lock", "kept", "layouts.json", "link",
    "locks", "logs", "materials", "measure", "modules", "owners", "plan", "receipts", "recipes", "review",
    "routing_hints.json", "rules", "runlog", "runlog.json", "said", "secrets.env", "source_docs", "source_lock.json",
    "source_strays",
    "src_view", "state.json", "symbols", "tests", "warnings.jsonl", "wf", "wire", "work"})
MODULE_NAMES = frozenset({"hybrid.patch"})       # only under modules/<id>/ (tak/phases/modules/hybrid.py)

PROTECTED = (
    "state.json", "budget.json", "receipts", "env/units", "env/env.sh", "build/", "attempts", "interrupts", "dispatch",
    "said/", "source_docs", "owners", "routing_hints.json",
    "source_lock.json",        # the guard trusts it to know whether the source is locked
    "guard/",                  # the guard's denials, the copies tak/driver/frozen.py puts back
    "fix/",                    # what the master of a fix loop handed in, copied by its check (tak/phases/common/master.py)
    "measure/",                # the same of the master of the measure (tak/phases/measure/measure.py)
    "work/",                   # who does what (tak/units/workmap.py) and the work given to a team (tak/driver/team.py)
    "wire/final",              # a split repo's final check: the results of each round (tak/phases/modules/wire.py)
    "tests/results_", "tests/inventory.json", "tests/round_", "tests/registered", "tests/maps",
    "tests/ledger",            # ledger.json of the test-fix loop, ledger_<loop>.json of the others
    "tests/recheck.json",      # what the old program answered when asked again; it sends a case to a fixer or not
    "tests/exports_",          # the public API check of a round
    "tests/rerun/",            # what tak ran again for a unit
    "tests/not_applicable.json", "tests/gaps.json", "tests/source_list", "tests/source_rule.json",
    "tests/wrong_tests.json",
    "difftest/results_", "difftest/source_copy", "difftest/source_check.json",
    "difftest/driver_review.json", "difftest/reach.json", "difftest/reach/",
    "difftest/source_side/", "difftest/pipe_review.json",   # the source side tak holds, its review
    "difftest/corpus/",        # the old program's answers tak records (and sets aside when one cannot be read)
    "deps/inventory.json", "deps/draft.json", "deps/env.json", "deps/source_env", "deps/build",
    "deps/deps.lock.json", "deps/DEPS.md", "deps/DROPPED.md", "deps/specs", "deps/vendor",
    "acceptance/expected", "acceptance/stubs", "acceptance/results_", "acceptance/round_",
    "acceptance/coverage.json", "acceptance/mined", "acceptance/repos.json", "acceptance/skips.json",
    "acceptance/NEEDS.md", "acceptance/wrong_snippets.json",
    "materials/inventory.json", "materials/copied.json", "materials/groups.json",
    "analyze/facts.json", "analyze/TREE.md", "analyze/ANALYSIS.md", "analyze/modules.json",
    "analyze/layouts.json", "layouts.json", "rules/DELIVER.toml",
    "analyze/c_probe",         # the C layout probe's answers and build, made once by whichever tak command asks first
    "drafts/",                 # drafts tak computed for a target file (the C layout checks), to copy
    "logs/",                   # the whole outputs of what tak ran: evidence (tak/core/logs.py)
    "rules/profiles",          # the run's copy of the kit's profiles: no agent writes it
    "rules/profiles.json", "runlog/kit.jsonl",                 # the kit's version per start
    "recipes/source", "recipes/target", "recipes/check",       # a frozen recipe, and where tak tries one
                                                               # (the recipe-writer writes recipes/draft/)
    "recipes/wrong.json", "recipes/history.json")              # reports on a frozen recipe, its changes
PATTERNS = (
    re.compile(r"^deps/probes/[^/]+/recorded\.json$"),         # a probe's recorded output
    re.compile(r"^(kept/(results_|map\.json$|[^/]+/(baseline\.json|source(/|$)|target(/|$)))"
               r"|link/|wire/kept/[^/]+/|wire/kept_results_|wire/acceptance/|acceptance/source(/|$)"
               r"|acceptance/source\.built\.json$|integrate/|hybrid\.patch$)"),    # kept suites, the mixed build
    re.compile(r"^decisions/(?!draft/)"),      # checked decision reviews and reports (tak/units/decisions.py)
    # The delivery's records, but for the files the deliverer wrote that tak keeps when the fix loop runs again
    # (tak/testing/deliver/place.py save_overlay): every round of that loop puts them on its tree, so the loop's
    # agent changes them with the code (when it moves files, a kept build file it could not write would go on
    # listing the old paths, and the contract's build would fail in the round).
    re.compile(r"^deliver/(?!overlay/files/)"))


def protected(rel: str) -> bool:
    """Only tak writes `rel` (a path relative to .tak/, or to a module's modules/<id>/)."""
    return any(rel == p or rel.startswith(p) for p in PROTECTED) or any(r.match(rel) for r in PATTERNS)


def below(top: str) -> tuple[str, ...]:
    """The PROTECTED name prefixes inside the folder `top` (e.g. "difftest": results_, source_copy, ...)."""
    return tuple(p[len(top) + 1:].rstrip("/") for p in PROTECTED if p.startswith(top + "/"))
