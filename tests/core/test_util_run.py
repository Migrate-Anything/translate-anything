"""util.run_timed, util.flock_or_raise and ws.stamp_at: the answers the hand-written copies they took the place of
gave."""

import pytest

from tak.core.util import TakError, epoch, flock_or_raise, run_timed, stamp_at


def test_run_timed_gives_exit_124_past_its_time(tmp_path):
    r = run_timed("sleep 5", 1, shell=True, cwd=tmp_path)
    assert (r.returncode, r.stdout, r.stderr) == (124, "", "timed out after 1s")
    assert run_timed(["echo", "hi"], 30).stdout == "hi\n"


def test_flock_or_raise_is_held_alone(tmp_path):
    held = flock_or_raise(tmp_path / "x.lock", "x is held")
    try:
        with pytest.raises(TakError, match="^x is held$") as e:
            flock_or_raise(tmp_path / "x.lock", "x is held")
        assert e.value.__cause__ is None and e.value.__suppress_context__
    finally:
        held.close()
    flock_or_raise(tmp_path / "x.lock", "x is held").close()           # free again


def test_stamp_at_is_epoch_the_other_way():
    assert stamp_at(0) == "1970-01-01T00:00:00" and stamp_at(epoch("2026-11-26T21:54:37")) == "2026-11-26T21:54:37"
