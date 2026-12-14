"""The locks of a workspace, across processes: `lock` (exclusive or shared, taken again inside by the thread that
holds it, FAIR ones asked for in turn) and `place` (one of k places), with each wait and hold of a second or more in
.tak/runlog/locks.jsonl. Workspace (tak/run/ws.py) inherits them: they read only its `tak` folder and its `top`."""

from __future__ import annotations

import fcntl
import os
import random
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from tak.core.util import TakError, append_jsonl, now


class Locks:
    """The lock methods of a workspace (tak/run/ws.py Workspace, ModuleWorkspace)."""

    @contextmanager
    def lock(self, name: str, shared: bool = False):
        """The workspace lock `name`, across processes: exclusive, or `shared` (many readers at once, never with a
        writer). The thread that holds it may take it again inside (a check that calls another check under the same
        lock). Asking for it exclusive while this thread holds it shared is an error: two readers that both turned
        writer would wait on each other for ever. A command that has to wait says so on stderr, with who holds it
        (`<name>.who`): an agent that sees its command hang knows it waits on another tak command, not on a stranger.

        A lock of FAIR is asked for in turn, through a gate (`<name>.gate`, held only while asking): flock lets a new
        reader in while a writer waits, so with readers that follow one another the writer would wait for ever.
        With the gate a writer that waits keeps the readers that come after it behind it."""
        p = self.tak / "locks" / f"{name}.lock"
        key = (str(p), threading.get_ident())
        with _HELD_GUARD:
            held = _HELD.get(key)
        if held:
            if held[1] and not shared:
                raise TakError(f"the {name} lock is held shared by this thread: it cannot be taken exclusive inside")
            with _HELD_GUARD:
                held[0] += 1
            try:
                yield
            finally:
                with _HELD_GUARD:
                    held[0] -= 1
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        who = p.with_suffix(".who")
        t0 = time.monotonic()
        said = []

        def take(fh, mode) -> None:
            try:
                fcntl.flock(fh, mode | fcntl.LOCK_NB)
            except BlockingIOError:
                if not said:
                    said.append(_say_wait(name, who))
                fcntl.flock(fh, mode)

        with open(p, "a") as fh:
            mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
            if name in FAIR:
                with open(p.with_suffix(".gate"), "a") as gate:
                    take(gate, fcntl.LOCK_EX)
                    take(fh, mode)
                    fcntl.flock(gate, fcntl.LOCK_UN)
            else:
                take(fh, mode)
            t1 = time.monotonic()
            if not shared:
                try:
                    who.write_text(f"pid {os.getpid()} ({' '.join(['tak', *sys.argv[1:]])[:200]}) since {now()}\n")
                except OSError:
                    pass
            with _HELD_GUARD:
                _HELD[key] = [1, shared]
            try:
                yield
            finally:
                with _HELD_GUARD:
                    _HELD.pop(key, None)
                if not shared:
                    who.unlink(missing_ok=True)
                fcntl.flock(fh, fcntl.LOCK_UN)
                self._log_lock(name, shared, t1 - t0, time.monotonic() - t1)

    def holding(self, name: str) -> bool:
        """This thread holds the lock `name` (exclusive or shared)."""
        with _HELD_GUARD:
            return (str(self.tak / "locks" / f"{name}.lock"), threading.get_ident()) in _HELD

    @contextmanager
    def place(self, name: str, k: int):
        """One of the `k` places of the lock `name`, across processes: its number, 1 to k. At most k commands hold
        a place at once and no two the same one, so a command may keep a folder of its own under its number (the
        lists of the target's tests that run side by side, tak/testing/translated/testmap.py). The places are the top
        workspace's: the modules of a split repo write in one target. flock cannot wait for any one of k files, so a
        command that finds none free looks again every PLACE_POLL seconds; it holds the places' gate
        (`<name>.place.gate`) while it looks, and the commands that come after it wait at that gate. Without it a
        command that let its place go and asked again at once (an agent's `tak tests list`, then `tak verify tests`)
        took it back before a waiting command looked again: with 8 callers and 3 places the median wait was 0 s
        and the longest 80 s. The wait and the hold go to the run log as the lock `<name>.place`."""
        d = self.top.tak / "locks"
        d.mkdir(parents=True, exist_ok=True)
        t0, said, fh = time.monotonic(), False, None
        with open(d / f"{name}.place.gate", "a") as gate:
            try:
                fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                said = _say_wait(name, d / f"{name}.who")
                fcntl.flock(gate, fcntl.LOCK_EX)
            first = random.randrange(k)
            while fh is None:
                for i in range(k):
                    n = (first + i) % k + 1
                    f = open(d / f"{name}.place{n}.lock", "a")      # noqa: SIM115 (kept open while the place is held)
                    try:
                        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        fh = f
                        break
                    except BlockingIOError:
                        f.close()
                else:
                    said = said or _say_wait(name, d / f"{name}.who")
                    time.sleep(PLACE_POLL)
            fcntl.flock(gate, fcntl.LOCK_UN)
        t1 = time.monotonic()
        try:
            yield n
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)
            fh.close()
            self._log_lock(f"{name}.place", False, t1 - t0, time.monotonic() - t1)

    def _log_lock(self, name: str, shared: bool, wait: float, held: float) -> None:
        """One line of .tak/runlog/locks.jsonl: how long a command waited for a lock and then held it. Nothing else
        records it: in a ts→scala run every test translator's `tak tests list` rebuilt all the program under the build
        lock, and its 121 lists ended one after the other, 17 s to 26 min apart, but no file said how much of an
        agent's 91 minutes was waiting. The sum per lock goes to runlog.json (`lock_wait_hours`). Holds shorter than
        a second in all are left out: the state and ledger locks are taken thousands of times for milliseconds. A
        record that cannot be written is dropped; a measure never fails the command."""
        if wait + held < LOCK_LOG_FLOOR:
            return
        rec = {"at": now(), "lock": name, "shared": shared, "wait": round(wait, 2), "held": round(held, 2),
               "by": " ".join(sys.argv[1:])[:120]}
        try:
            append_jsonl(self.top.tak / "runlog" / "locks.jsonl", rec)
        except OSError:
            pass


def _say_wait(name: str, who: Path) -> bool:
    try:
        by = who.read_text().strip()
    except OSError:
        by = ""
    print(f"tak: waiting for the {name} lock of this workspace, held by {by or 'another tak command'}",
          file=sys.stderr, flush=True)
    return True


_HELD: dict[tuple[str, int], list] = {}     # (lock file, thread) -> [depth, shared]: the locks this process holds
_HELD_GUARD = threading.Lock()
LOCK_LOG_FLOOR = 1.0                        # seconds of wait + hold below which a lock's use is not recorded
# The locks asked for in turn (Workspace.lock). Only the build lock: its readers are the lists of the target's
# tests, each a command of its own. A thread that holds a lock shared while threads it waits for take it shared too
# (the old code's copy, read by a pool) would stand still behind a writer waiting at the gate.
FAIR = frozenset({"build"})
PLACE_POLL = 0.05                           # seconds between two looks for a free place (Workspace.place)
