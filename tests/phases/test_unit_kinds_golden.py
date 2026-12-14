"""The answers of the kit's table of unit kinds (tak/phases/table.py), kept word for word (tests/golden/unit_kinds.json): for every phase
and a wide set of unit ids, which function writes the brief, which checks the answer (and its slow, own and batch
forms), whether the brief is given the docs' tree, and what `tak verify <word> [id]` picks. A change of the table
that changes an answer changes this file, and is seen. The file was first written from the two tables the one table
took the place of (a table of briefs and a table of checks): the one table gave their answers, id for id."""

import json
import os
from pathlib import Path

from helpers import unitkinds as U
from test_brief_kinds import SAMPLES

from tak.core.util import TakError
from tak.phases import table
from tak.phases.analyze import drafts, recipecheck
from tak.phases.build import verify
from tak.phases.common import master
from tak.phases.measure import measure
from tak.phases.modules import wire
from tak.source import analyze, deps, materials
from tak.source.analyze import keptbook, owners, split, suitereview
from tak.testing import acceptance
from tak.testing.diff import reach, sourceside
from tak.testing.translated import sourcelist, testcmd, testmap, tests

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "unit_kinds.json"
ACC = acceptance.base
CONSTANTS = [analyze.base.SPLIT + ".", owners.PREFIX, drafts.PROFILE, drafts.BRIDGE, recipecheck.PREFIX,
             suitereview.UID, analyze.base.UID, "native.", "gen.", deps.CONSOLIDATE, deps.LIST_UID,
             deps.uid(""), verify.GATE, master.UID, measure.UID, sourceside.TARGET_UNIT, sourceside.UNIT,
             keptbook.PREFIX, ACC.FEATURES, ACC.COVERAGE, ACC.NEEDS, ACC.API, ACC.REVIEW, ACC.REPO, ACC.PREFIX,
             sourcelist.RULE, tests.NA, testcmd.GATE, reach.UNIT, testmap.CONFIRM, wire.KEPT, wire.ACC_BUILD,
             wire.SNIP, materials.PLAN, materials.MANIFEST, materials.REWRITE + ".", materials.FIX + ".",
             materials.REVIEW + ".", materials.REVIEW2 + ".", split.round_uid(""), "resplit.", "hyb.", "env.",
             "decisions.review", "boundary."]
IDS = U.ids(CONSTANTS, [s for ss in SAMPLES.values() for s in ss])
PHASES = [p + r for p in (*U.PHASES, *U.ODD) for r in U.ROUNDS]
SAMPLE_IDS = sorted({s for ss in SAMPLES.values() for s in ss})


def _golden(name: str, got: dict) -> dict:
    data = json.loads(GOLDEN.read_text()) if GOLDEN.exists() else {}
    if os.environ.get("TAK_GOLDEN"):
        data[name] = U.packed(got)
        GOLDEN.write_text(U.written(data))
    return data.get(name)


def new_answers() -> dict:
    out = {}
    for phase in PHASES:
        for uid in IDS:
            k = table.brief_of(phase, uid)
            try:
                c = table.check_of(phase, uid).check
                check = {"check": U.said(c.run), "slow": c.slow, "own": U.said(c.own),
                         "batch": U.said(c.batch), "verb": c.verb}
            except TakError:
                check = {"check": "no check"}
            out[phase, uid] = {"brief": U.said(k.brief) if k else None, "docs": table.docs_of(phase, uid), **check}
    return out


def new_verbs(ws) -> dict:
    out = {}
    for verb in sorted(table.verbs() | {"nokind"}):
        for i, extras in [*((i, ([], ["more"])) for i in U.VERB_IDS), *((i, ([],)) for i in SAMPLE_IDS)]:
            for extra in extras:
                try:
                    c, phase, uid = table.by_cli(ws, verb, i, extra)
                    a = {"check": U.said(c.own or c.run), "slow": c.slow, "phase": phase, "uid": uid}
                except TakError as e:
                    a = {"error": str(e).replace(str(ws.root), "<ws>")[:160]}
                except Exception as e:  # noqa: BLE001
                    a = {"raised": type(e).__name__}
                out[verb, f"{i!r}+{len(extra)}"] = a
    return out


def test_the_one_table_gives_the_answers_kept():
    got, want = U.packed(new_answers()), _golden("units", new_answers())
    assert got == want, {ph: (got.get(ph), want.get(ph)) for ph in sorted(set(got) | set(want))
                         if got.get(ph) != want.get(ph)}


def test_the_one_table_picks_the_checks_kept_for_tak_verify(ws):
    got, want = U.packed(new_verbs(ws)), _golden("verbs", new_verbs(ws))
    assert got == want, {v: (got.get(v), want.get(v)) for v in sorted(set(got) | set(want)) if got.get(v) != want.get(v)}
