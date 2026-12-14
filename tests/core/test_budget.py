"""tak/run/budget.py: a thing that waits for a fix is sent back max_attempts times in the run,
all loops counted together; the same receiver on the same code is not sent it again."""

from tak.run import budget


def test_a_thing_is_sent_back_max_attempts_times(ws):
    assert ws.config["max_attempts"] == 2
    assert budget.send(ws, "own:src/x.rs", "ROOT") and not budget.out(ws, "own:src/x.rs")
    assert budget.send(ws, "own:src/x.rs", "int.ROOT") and budget.out(ws, "own:src/x.rs")
    assert not budget.send(ws, "own:src/x.rs", "ROOT")                  # out: nothing counted
    assert [s["to"] for s in budget.sends(ws, "own:src/x.rs")] == ["ROOT", "int.ROOT"]
    assert budget.sends(ws, "errors") == [] and not budget.out(ws, "errors")      # each thing its own


def test_the_same_receiver_on_the_same_code_is_not_sent_it_again(ws):
    assert budget.send(ws, "t", "Lexer", state="abc")
    assert not budget.send(ws, "t", "Lexer", state="abc")               # nothing changed for it to work on
    assert budget.send(ws, "t", "Parser", state="abc")                  # another receiver
    assert len(budget.sends(ws, "t")) == 2


def test_clear_and_the_words_of_the_line(ws):
    budget.send(ws, "t", "Lexer")
    budget.clear(ws, "t")
    assert budget.sends(ws, "t") == []
    budget.send(ws, "pin", "pin")
    budget.send(ws, "pin", "pin")
    assert len(budget.sends(ws, "pin")) == 2
    assert budget.went(ws, "pin") == "sent back 2 times (pin, pin)"


def test_a_run_with_nothing_sent_back_has_no_book(ws):
    budget.clear(ws, "t")
    assert not budget.out(ws, "t") and not budget.path(ws).exists()
