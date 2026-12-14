"""Run a build step only when what it reads changed: the kit's cache for the target profiles' test and list commands.

    python3 tak_once.py --out DIR [--files LIST|-]... [--dep PATH]... [--tool NAME]... [--env NAME]... [--empty-ok]
                        -- CMD ARG...

Why it exists. In the test-translation phase many agents check their test file at once with `tak tests list` and
`tak verify tests`, one at a time behind the workspace's build lock. A command that compiles the whole program again
on each call makes every agent wait for all the others' builds: in a ts→scala run, 121 lists ended one after the
other, 17 s to 26 min apart, and an agent ran 91 minutes, mostly waiting. The program seldom changes between two
lists, so the step that compiles it is wrapped here and skipped while nothing it reads changed.

The key is a sha256 of:
- the command after `--`, as the shell expanded it (so a flag or `${TAK_JAVA_RELEASE:-17}` is in it);
- each tool's identity (argv[0] and every --tool: its resolved path, size and modification time);
- the value of each --env variable;
- each file named in a --files list (one path a line, relative to the current folder) with the sha256 of its
  CONTENT, and the list itself; each --dep file's content. Content, not times: a file written again with the same
  text is the same input, and a file changed within one second of the last build is still seen.
  `--files -` reads the list on stdin (`find ... | sort | tak_once.py --files - ...`): no list file that every
  call writes again in the tree, and no path of one in the key. `@list@` in the command then names a file with that
  list, made for the time the command runs (`javac @@list@`).

A hit (DIR/.tak-once holds the same key): exit 0, print nothing, touch nothing. A miss: the command runs with `@out@`
in its arguments (and $TAK_ONCE_OUT) naming a fresh folder beside DIR; its output goes through. On success the inputs
are hashed again and the folder takes DIR's place; the key is kept only when no input changed while it ran (agents
edit the tree with no lock). On failure DIR is removed and nothing is kept, so the next call compiles again and prints
the errors again. TAK_ONCE=off or TAK_FRESH=1 (tak sets it for a test round and its gate, whose numbers a report
states) make every call a miss; what such a call builds is kept for the next one (a fresh build is the surest). --empty-ok: an empty --files list is a hit with an empty DIR, the command not run (a
program with no file yet). Each call appends {at, out, hit, seconds, exit} to <DIR's parent>/once.jsonl.

Beside other calls. tak runs the lists of the target's tests side by side when the list command says it can, and
sets $TAK_SLOT to the call's own number then (tak/testing/translated/testmap.py). Such a call may only read what was built:
other calls read DIR at this very moment, and putting a new build in its place would take the files from under
them. So with TAK_SLOT set a hit is a hit, and a miss builds nothing, removes nothing, says so on stderr and exits
BESIDE (75); tak then runs the whole command again alone, with TAK_SLOT empty, and that call builds. The log of
such a call is <DIR's parent>/once.<slot>.jsonl.

What it does not see: an input the command reads that is not named (a file outside --files, a variable not in
--env), and a tool replaced with one of the same size and time. The profile names them; a doubt is cleared by
removing DIR.

The same functions (content_hash, tool_id, key, publish) serve a runner written in Python
(profiles/targets/c/runner/tak_ctest.py keeps each object file this way).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

VERSION = "1"
STAMP = ".tak-once"
STDIN = "-"                 # --files -: the list is on stdin
LIST = "@list@"             # in the command: a file with the list given on stdin
BESIDE = 75                 # the exit of a call that runs beside others (TAK_SLOT) and would have to build


def fresh() -> bool:
    """Every call compiles: TAK_ONCE=off (to compare, or to rule the cache out) or TAK_FRESH=1 (a test round)."""
    return os.environ.get("TAK_ONCE", "").lower() in ("off", "0", "no") or os.environ.get("TAK_FRESH") == "1"


def content_hash(p: Path) -> str:
    h = hashlib.sha256()
    try:
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return "missing"
    return h.hexdigest()


def tool_id(name: str) -> str:
    """A tool by what runs: its resolved path, size and time (a JDK or compiler upgraded in place changes them)."""
    found = shutil.which(name) or name
    try:
        p = Path(found).resolve()
        st = p.stat()
        return f"{p}:{st.st_size}:{st.st_mtime_ns}"
    except OSError:
        return f"{name}:missing"


def key(argv: list[str], tools: list[str], env: list[str], files: list[Path], deps: list[Path],
        stdin: str = "") -> str:
    h = hashlib.sha256()

    def put(*parts: str) -> None:
        for x in parts:
            h.update(x.encode("utf-8", "surrogateescape") + b"\0")

    put("tak-once", VERSION, *argv, "\1")
    for t in [argv[0], *tools] if argv else tools:
        put(t, tool_id(t))
    for n in env:
        put(n, os.environ.get(n, "\2unset"))
    for lst in files:
        if str(lst) == STDIN:
            put("list", STDIN, hashlib.sha256(stdin.encode("utf-8", "surrogateescape")).hexdigest())
        else:
            put("list", str(lst), content_hash(lst))
        for f in _listed(lst, stdin):
            put(f, content_hash(Path(f)))
    for d in deps:
        put("dep", str(d), content_hash(d))
    return h.hexdigest()


def _listed(lst: Path, stdin: str = "") -> list[str]:
    try:
        text = stdin if str(lst) == STDIN else lst.read_text()
    except OSError:
        return []
    return [x.strip() for x in text.splitlines() if x.strip()]


def stamped(out: Path) -> str:
    try:
        return (out / STAMP).read_text().strip()
    except OSError:
        return ""


def publish(tmp: Path, out: Path, k: str | None) -> None:
    """Put the folder `tmp` in `out`'s place, with the key `k` (None: no key, the next call builds again). A folder
    cannot replace a folder that is not empty, so the old one is moved aside first and removed after."""
    if k:
        (tmp / STAMP).write_text(k + "\n")
    old = out.with_name(f".{out.name}.old.{os.getpid()}")
    if out.exists() or out.is_symlink():
        os.replace(out, old)
    os.replace(tmp, out)
    shutil.rmtree(old, ignore_errors=True)


def _sweep(out: Path) -> None:
    """Folders and list files left by a call that was killed (its pid is gone)."""
    for p in out.parent.glob(f".{out.name}.*.*"):
        pid = p.name.rsplit(".", 1)[-1]
        if pid.isdigit() and int(pid) != os.getpid() and not Path(f"/proc/{pid}").exists():
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)


def slot() -> str:
    """The number of a call that runs beside others (tak sets TAK_SLOT), as a file name may hold it; "": alone."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", os.environ.get("TAK_SLOT", ""))


def _log(out: Path, rec: dict) -> None:
    try:
        with open(out.parent / (f"once.{slot()}.jsonl" if slot() else "once.jsonl"), "a") as f:
            f.write(json.dumps(rec) + "\n")
    except OSError:
        pass


def main(args: list[str] | None = None) -> int:
    args = sys.argv[1:] if args is None else args
    if "--" not in args:
        print("tak_once.py: no command (give it after --)", file=sys.stderr)
        return 2
    i = args.index("--")
    ap = argparse.ArgumentParser(prog="tak_once.py")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--files", action="append", default=[], type=Path)
    ap.add_argument("--dep", action="append", default=[], type=Path)
    ap.add_argument("--tool", action="append", default=[])
    ap.add_argument("--env", action="append", default=[])
    ap.add_argument("--empty-ok", action="store_true")
    a = ap.parse_args(args[:i])
    argv = args[i + 1:]
    if not argv:
        print("tak_once.py: no command after --", file=sys.stderr)
        return 2
    out: Path = a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    stdin = sys.stdin.read() if any(str(f) == STDIN for f in a.files) else ""
    beside = bool(slot())
    if not beside:              # a call beside others removes nothing: a folder it takes for dead may be a reader's
        _sweep(out)
    t0 = time.monotonic()
    at = time.strftime("%Y-%m-%dT%H:%M:%S")
    k = key(argv, a.tool, a.env, a.files, a.dep, stdin)
    if not fresh() and stamped(out) == k:
        _log(out, {"at": at, "out": str(out), "hit": True, "seconds": 0, "exit": 0})
        return 0
    if beside:
        print(f"tak_once.py: {out} has to be built again, and this call runs beside others (TAK_SLOT is set), which "
              f"read it now: not built here (exit {BESIDE}); run the command again alone, with TAK_SLOT empty",
              file=sys.stderr)
        _log(out, {"at": at, "out": str(out), "hit": False, "seconds": 0, "exit": BESIDE})
        return BESIDE
    tmp = out.with_name(f".{out.name}.tmp.{os.getpid()}")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    lst = out.with_name(f".{out.name}.list.{os.getpid()}")
    if a.empty_ok and a.files and not any(_listed(f, stdin) for f in a.files):
        rc = 0
    else:
        cmd = [x.replace("@out@", str(tmp)) for x in argv]
        try:
            if any(LIST in x for x in cmd):
                lst.write_text(stdin)
                cmd = [x.replace(LIST, str(lst)) for x in cmd]
            rc = subprocess.run(cmd, env={**os.environ, "TAK_ONCE_OUT": str(tmp)}, check=False).returncode
        except OSError as e:
            print(f"tak_once.py: {argv[0]}: {e}", file=sys.stderr)
            rc = 127
        finally:
            lst.unlink(missing_ok=True)
    if rc != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(out, ignore_errors=True)
    else:
        same = key(argv, a.tool, a.env, a.files, a.dep, stdin) == k
        publish(tmp, out, k if same else None)
    _log(out, {"at": at, "out": str(out), "hit": False, "seconds": round(time.monotonic() - t0, 2), "exit": rc})
    return rc


if __name__ == "__main__":
    sys.exit(main())
