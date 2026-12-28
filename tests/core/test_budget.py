"""tak/run/budget.py: a decision under dispute is sent back max_attempts times in the run."""

from tak.run import budget


def test_a_thing_is_sent_back_max_attempts_times(ws):
    assert ws.config["max_attempts"] == 2 and not budget.path(ws).exists()
    assert budget.send(ws, "alloc", "ROOT") and budget.send(ws, "alloc", "ROOT")
    assert not budget.send(ws, "alloc", "ROOT")                 # out: nothing counted
    assert budget.sends(ws, "errors") == []                     # each thing its own
    assert budget.went(ws, "alloc") == "sent back 2 times (ROOT, ROOT)"
