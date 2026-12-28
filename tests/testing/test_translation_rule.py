"""Require translated tests to preserve assertions and expected values even when target representations differ."""

from tak.phases.measure import brief_tests as B


def test_the_translators_briefs_say_a_test_is_not_weaker_than_its_source(ws):
    rule = B.NOT_WEAKER
    for said in ("NOT WEAKER THAN THE SOURCE TEST", "never a stand-in the target can also return",
                 "first use everything the target offers", "FAILS", "A check keeps its strength",
                 "A helper you write", "The input is the source's input"):
        assert said in rule
    ws.set_phase("testfix")
    assert "what the test GIVES the library only" in B.KEEP_PURPOSE and "never replaced" in B.KEEP_PURPOSE
