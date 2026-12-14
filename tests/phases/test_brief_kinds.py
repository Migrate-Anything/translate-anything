"""The kit's kinds of unit (tak/phases/table.py KINDS): each kind is found for its own unit ids, the kinds with only
a brief or only a check are the ones known, a record that takes every other id of its phase comes last, and the
snapshot (tests/golden/snapshot/) says which kinds it holds."""

from pathlib import Path

from tak.phases import loops, machine, table
from tak.run.ws import PHASES

# Unit ids of each kind with a brief, one or more: a new kind needs its own here
SAMPLES = {
    "analyze.split": ["split.root"], "analyze.place": ["place.1"], "analyze.profile": ["profile.c"],
    "analyze.bridge": ["bridge.c"],
    "analyze.recipe": ["recipe.source", "recipe.target"], "analyze.suites": ["suites"], "analyze": ["analyze"],
    "analyze.other": ["zz"],
    "env": ["env.build.cmake"], "gen.native": ["native.zlib"], "gen": ["gen.parser"],
    "deps.consolidate": ["consolidate"], "deps.list": ["list"], "deps.dep": ["dep.serde"], "deps.other": ["zz"],
    "plan": ["ROOT", "Lexer"], "boundary": ["boundary.core"], "decide.review": ["decisions.review"],
    "decide": ["ROOT"], "scaffold.gate": ["gate"], "scaffold": ["Lexer", "int.ROOT"], "implement": ["Lexer"],
    "review": ["review.1"], "testfix.master": ["master"], "intfix.master": ["master"], "wirefix.master": ["master"],
    "buildfix.master": ["master"], "measure.master": ["master"], "tests.master": ["master"],
    "tests.harness.target": ["difftest.harness"], "tests.harness.source": ["difftest.source"],
    "tests.kept": ["kept.unit", "kept.unit.target"], "tests.acc.features": ["acc.features"],
    "tests.acc.coverage": ["acc.coverage"], "tests.acc.needs": ["acc.needs"], "tests.acc.api": ["acc.api.1"],
    "tests.acc.review": ["acc.review.lexer"], "tests.acc.repo": ["acc.repo.someone_tool"],
    "tests.acc.group": ["acc.generate"], "tests.source_rule": ["source_rule"], "tests.na": ["na"],
    "tests": ["tests_lexer_test_c"], "integrate": ["hyb.core"], "resplit": ["resplit.core"],
    "wire.kept": ["wire.kept.unit"], "wire.acc.build": ["wire.acc.build"], "wire.snippets": ["wire.snip.1"],
    "wire": ["wire.cli.core"], "materials.plan": ["plan"], "materials.manifest": ["manifest"],
    "materials.rewrite": ["rw.guide", "fx.guide"], "materials.review": ["rv.guide", "rv2.guide"],
    "materials": ["zz.guide"], "deliver": ["deliver"],
}
# The checks of units tak runs itself, before or without an agent, and the three only `tak verify` reaches: no brief
CHECK_ONLY = {"tests.gate": "tak compiles the translated tests (tak/testing/translated/testcmd.py gate)",
              "tests.reach": "tak runs the harness and measures what it reaches (tak/testing/diff/reach.py)",
              "tests.confirm": "tak runs the runner's list of the translated tests (tak/testing/translated/testmap.py)",
              "split.whole": "`tak verify split`: the whole split, once every round passed",
              "kept.any": "`tak verify kept <id>` with an id no kept suite's unit has",
              "acceptance.any": "`tak verify acceptance <id>` with an id no acceptance unit has"}
# A brief no check answers: `tak brief analyze <another id>` and `tak brief deps <an id that is no package's>` print
# a brief, and the checks take only their own ids. Kept as the two old tables had it (said at each record).
BRIEF_ONLY = {"analyze.other", "deps.other"}
# The kinds no golden file of the snapshot holds (tests/phases/test_snapshot.py): a comparison of two kits on copies
# of old runs reaches those the old runs dispatched
NOT_COVERED = {
    "analyze.profile", "analyze.bridge", "analyze.recipe", "analyze.other", "decide", "env", "gen.native", "gen",
    "deps.consolidate", "deps.dep", "deps.other", "buildfix.master",
    "tests.harness.target", "tests.harness.source", "tests.kept", "tests.acc.features", "tests.acc.coverage",
    "tests.acc.needs", "tests.acc.api", "tests.acc.review", "tests.acc.repo", "tests.acc.group", "tests.source_rule",
    "tests.na", "tests", "resplit", "wire.kept", "wire.acc.build", "wire.snippets", "materials.manifest",
    "materials.rewrite", "materials.review", "materials", "deliver",
}
GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "snapshot"


def _all():
    return [(k, s) for k in table.KINDS if k.brief for s in SAMPLES[k.name]]


def test_every_kind_has_its_own_name_and_the_ones_with_a_brief_their_samples():
    names = [k.name for k in table.KINDS]
    assert len(names) == len(set(names))
    assert set(SAMPLES) == {k.name for k in table.KINDS if k.brief}


def test_each_sample_finds_its_own_kind():
    """The first record that fits wins: a kind written below a record that takes its ids is never reached."""
    for k, s in _all():
        assert table.brief_of(k.phase, s) is k, (k.name, s, table.brief_of(k.phase, s))
        assert table.brief_of(k.phase + "3", s) is k           # a round's number is left off


def test_a_phase_with_no_kind_and_a_unit_no_kind_takes_have_no_brief():
    assert table.brief_of("nophase", "x") is None
    assert table.brief_of("testfix", "Lexer") is None and table.brief_of("measure", "acc.features") is None


def test_the_kinds_with_only_a_brief_or_only_a_check_are_the_ones_known():
    assert {k.name for k in table.KINDS if k.brief and not k.check} == BRIEF_ONLY
    assert {k.name for k in table.KINDS if k.check and not k.brief} == set(CHECK_ONLY)
    assert all(k.phase is not None for k in table.KINDS if k.brief)
    # a kind with a brief and a check is the one both lookups find for its samples
    for k, s in _all():
        if k.check:
            assert table.check_of(k.phase, s) is k, (k.name, s)


def test_a_record_that_takes_every_other_id_is_the_last_of_its_phase():
    """Within a phase the first record that fits wins, so one with no `match` hides every record after it; and a
    check only `tak verify` reaches comes after the phase's records of its word."""
    for part in ("brief", "check"):
        seen = set()
        for k in table.KINDS:
            if getattr(k, part) is None or k.phase is None:
                continue
            assert k.phase not in seen, f"{k.name}: a record of {k.phase} with a {part} after one that takes every id"
            if k.match is None:
                seen.add(k.phase)
    verbs = [k.check.verb for k in table.KINDS if k.check]
    for i, k in enumerate(k for k in table.KINDS if k.check):
        if k.phase is None:
            assert k.check.verb not in verbs[i + 1:], k.name


def test_the_checks_of_one_word_read_the_arguments_of_tak_verify_alike():
    """`tak verify <word> [id]` is mapped to a phase and a unit by the first check of the word: every check of it
    has the same mapping."""
    args = {}
    for k in table.KINDS:
        if k.check:
            args.setdefault(k.check.verb, []).append(k.check.args)
    assert all(len({(a.__code__.co_code, a.__code__.co_consts) if a else None for a in fs}) == 1
               for fs in args.values()), {v: fs for v, fs in args.items() if len(set(fs)) > 1}


def test_the_fix_loops_masters_are_the_loops():
    masters = {k.phase for k in table.KINDS if k.name.endswith(".master")} - {"buildfix", "measure", "tests"}
    assert masters == set(loops.phases())


def test_no_dispatch_phase_is_a_phase_of_the_machine_by_another_name():
    """A kind's phase is the dispatch phase (the folder of its receipts): the ones that are also steps of the machine
    are spelt as it spells them."""
    odd = {"env", "boundary", "decide", "review", "buildfix", "intfix", "wirefix", "measure"}
    assert {k.phase for k in table.KINDS if k.phase} - set(PHASES) == odd


def test_the_snapshot_says_which_kinds_it_holds():
    """Each golden brief is `<run>/<workspace>/<phase>/<unit>.md`; a brief that could not be built holds no kind."""
    covered = set()
    for f in GOLDEN.glob("*/*/*/*.md"):
        if not f.read_text().startswith("ERROR:"):
            covered.add(table.brief_of(f.parent.name, f.stem).name)
    with_brief = {k.name for k in table.KINDS if k.brief}
    assert not covered & NOT_COVERED, covered & NOT_COVERED
    assert covered | NOT_COVERED == with_brief, with_brief - covered - NOT_COVERED


def test_every_phase_of_the_machine_has_its_step():
    """The loop of `tak next` (tak/phases/machine.py) takes the step of the run's phase from HANDLERS."""
    assert list(machine.HANDLERS) == PHASES
