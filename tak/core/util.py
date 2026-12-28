"""Small shared helpers: JSON IO, the run's clock (UTC stamps), subprocess, token estimates, tool lookup."""

from __future__ import annotations

import ast
import datetime as _dt
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from tak.core import octets, proc
from tak.core.octets import escape
from tak.core.paths import under_any

PLUGIN_ROOT = Path(os.environ.get("TAK_PLUGIN_ROOT", Path(__file__).resolve().parents[2]))


def kit_file(rel: str) -> str:
    """Return the absolute path of a kit file for use in agent instructions."""
    return str(PLUGIN_ROOT / rel)


class TakError(Exception):
    """User-facing error; printed without a traceback."""


class NotJson(ValueError):
    """A file that is there and does not read as the JSON asked for: no JSON, no UTF-8, a folder in its place, or
    (read_object) a JSON value that is no object. Its text names the file; `why` is the reason alone, for a caller
    that names the file in its own words. A check that meets one fails its unit's receipt with the text
    (tak/phases/common/checks.py `run`); a command outside a check ends with it as with a TakError (tak/cli).
    It is a ValueError, as the JSON decoder's own error is. It is not a TakError: many readers take a TakError as
    "the file is not there yet" and go on without it, which must not happen to a file that is there and broken."""

    def __init__(self, path: Path, why: object, text: str | None = None):
        super().__init__(text or f"{path} is not JSON: {why}")
        self.path, self.why = path, str(why)


def flock_or_raise(path: Path, message: str):
    """path opened and locked for this process alone (flock, no wait): the open file, which holds the lock until it
    is closed. Another process holds it: TakError(message)."""
    fh = open(path, "w")  # noqa: SIM115
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        raise TakError(message) from None
    return fh


def stop_inside(path: Path | str) -> list[int]:
    """Stop kit-started processes whose working directory is inside path and return their PIDs (Linux only).
    Send SIGTERM, then SIGKILL after KILL_GRACE. Require TAK_PLUGIN_ROOT in the environment and exclude this
    process and its ancestors. Daemons working elsewhere and user-started processes are left alone."""
    if not os.path.isdir("/proc/self"):
        return []
    root = os.path.realpath(path)
    mine, uid, hits = proc.ancestors(), os.getuid(), []
    for e in os.scandir("/proc"):
        if not e.name.isdigit() or int(e.name) in mine:
            continue
        try:
            if e.stat().st_uid != uid:
                continue
            cwd = os.readlink(f"/proc/{e.name}/cwd")
        except OSError:
            continue
        if under_any(cwd, [root]) and _kits(e.name):
            hits.append(int(e.name))
    if not hits:
        return []
    proc.terminate(hits, KILL_GRACE, then_kill=1)
    return hits


KIT_MARK = "TAK_PLUGIN_ROOT"     # in the environment of what the kit starts (stop_inside)


def _kits(pid: str) -> bool:
    try:
        with open(f"/proc/{pid}/environ", "rb") as fh:
            env = fh.read()
    except OSError:
        return False
    mark = KIT_MARK.encode() + b"="
    return env.startswith(mark) or b"\0" + mark in env


def rmtree(path: Path | str, ignore_errors: bool = False) -> None:
    """Remove a folder tak or a tool it ran made, also when the tool left it read-only: Go keeps its module cache
    read-only on purpose, tak locks copies of the source (srclock). shutil.rmtree stops at the first entry it may
    not delete. On a permission error the owner is given read, write and search on
    every folder of the tree (never through a symlink: nothing outside the tree changes), and it is removed again.
    `ignore_errors`: as shutil's, after that second try. What still runs in the folder is stopped first
    (stop_inside)."""
    p = Path(path)
    if p.is_dir() and not p.is_symlink():
        stop_inside(p)
    try:
        shutil.rmtree(p)
        return
    except FileNotFoundError:
        if ignore_errors:
            return
        raise
    except PermissionError:
        pass
    except OSError:
        if ignore_errors:
            return
        raise
    need = stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR

    def open_up(d: str) -> None:
        try:
            st = os.lstat(d)
            if stat.S_ISDIR(st.st_mode) and (st.st_mode & need) != need:
                os.chmod(d, st.st_mode | need)
        except OSError:
            pass
    open_up(str(p))
    for d, dirs, _ in os.walk(p):           # each folder is opened up before the walk lists it
        for n in dirs:
            open_up(os.path.join(d, n))
    shutil.rmtree(p, ignore_errors=ignore_errors)


_NO_DEFAULT: Any = object()


def read_json(path: Path, default: Any = _NO_DEFAULT) -> Any:
    """The JSON of a file. A file that is not there reads as `default` when one is given, `None` too (a check then
    goes on to say what the file must hold); with no `default` it is an error. A file that is there and does not
    read (no JSON, no UTF-8, a folder) is NotJson, with or without a `default`."""
    if not path.exists():
        if default is not _NO_DEFAULT:
            return default
        raise TakError(f"missing file: {path}")
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise NotJson(path, e) from e


def read_object(path: Path, default: Any = _NO_DEFAULT) -> Any:
    """read_json for a file every reader takes as one JSON object (an agent's config or answer whose check has no
    sentence of its own for another value): a list, a text or a number there is NotJson too."""
    d = read_json(path, default)
    if path.exists() and not isinstance(d, dict):
        raise NotJson(path, "it holds no object", f"{path} must hold one JSON object")
    return d


def read_jsonl(path: Path) -> list[dict]:
    """The objects of a book written a line at a time (none when it is not there). A writer killed, or a full disk,
    cuts the last line short and may cut a character in two: such a line, and any line that is no JSON object, is
    left out, and bytes that are not UTF-8 read as U+FFFD."""
    return jsonl_objects(path.read_text(errors="replace")) if path.is_file() else []


def json_file(path: str) -> Any:
    """The JSON of a file handed to a `tak` command; TakError when the file is not there or is no JSON."""
    p = Path(path)
    if not p.is_file():
        raise TakError(f"no such file: {path}")
    try:
        return json.loads(p.read_text())
    except ValueError as e:
        raise TakError(f"{path} is not JSON: {e}") from e


def json_lines(text: str) -> list[str]:
    """The lines of a text that holds one JSON value a line, cut at "\n" and nowhere else. Not str.splitlines():
    it also cuts at U+2028, U+2029 and U+0085 (and at form feed and the like), which a JSON writer that keeps
    non-ASCII as it is (`ensure_ascii=False` here; Claude Code's and Codex's logs) leaves inside a string, so a line
    with one in its text came out as two halves that are no JSON. A "\r" left at a line's end is white space to
    json.loads."""
    return text.split("\n")


def jsonl_objects(text: str) -> list[dict]:
    """The objects of a text that holds one JSON value a line (a book, a program's output): a line that is no JSON,
    or no JSON object, is left out."""
    out = []
    for line in json_lines(text):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def answer_list(path: Path, key: str) -> list[dict] | None:
    """The objects of the list `key` of an answer file (what is no object in it is left out); None when the file
    is not there, or holds no object, or `key` is no list. A file that is no JSON is an error (NotJson)."""
    d = read_json(path, default={})
    es = d.get(key) if isinstance(d, dict) else None
    return [e for e in es if isinstance(e, dict)] if isinstance(es, list) else None


def append_jsonl(path: Path, *objs: Any, ensure_ascii: bool = True) -> None:
    """Add one line of JSON a value at the end of a book (its folder made; the file made, with no value too)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as fh:
        fh.writelines(json.dumps(o, ensure_ascii=ensure_ascii) + "\n" for o in objs)


def write_json(path: Path, data: Any) -> None:
    """Atomic (write_atomic): writers running at once never mix their bytes."""
    write_atomic(path, _dumps(data) + "\n")


@contextmanager
def swapped(path: Path, text: str):
    """`path` holds `text` inside the block (a broken file put in to see that a command finds it); after it, what it
    held before, or no file when there was none."""
    keep = path.read_text() if path.is_file() else None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    try:
        yield
    finally:
        if keep is None:
            path.unlink()
        else:
            path.write_text(keep)


def rx_error(rx: str, catch: tuple = (re.error,)) -> Exception | None:
    """Why `rx` does not compile; None when it does."""
    try:
        re.compile(rx)
    except catch as e:
        return e
    return None


def write_atomic(path: Path, data: str | bytes) -> None:
    """Put a whole file in place: a unique temp file (`.<name>.<random>.tmp`, which tak/driver/frozen.py `_busy` knows
    as one) renamed over `path`, so writers running at once never mix their bytes and a reader never sees half."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb" if isinstance(data, bytes) else "w") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _dumps(data: Any) -> str:
    """JSON text; a program's output holding bytes that are not UTF-8 (tak/core/octets.py) keeps them as escapes."""
    return escape(json.dumps(data, indent=2, ensure_ascii=False))


def json_sha(obj: Any, n: int | None = None, *, alg: str = "sha256", sort_keys: bool = True, **dumps: Any) -> str:
    """The hex digest of a value's JSON, cut to `n` characters. Such digests are kept in a run's books: a caller
    keeps the arguments it hashed with (its `default`, `ensure_ascii`, `alg`), or every answer kept goes stale."""
    return hashlib.new(alg, octets.encode(json.dumps(obj, sort_keys=sort_keys, **dumps))).hexdigest()[:n]


def file_sha(path: Path, n: int | None = None) -> str:
    """The sha256 hex digest of a file's bytes, read a megabyte at a time, cut to `n` characters."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:n]


def mtime(path: Path) -> int:
    """When a file was last changed (ns), 0 when it is not there: the key of a cache built from it."""
    return path.stat().st_mtime_ns if path.exists() else 0


def merge(base: dict, over: dict) -> dict:
    """Deep merge of nested dicts; `over` wins."""
    out = dict(base)
    for k, v in over.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def now() -> str:
    """Return a UTC timestamp without a timezone suffix, matching the run records."""
    return _dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def stamp_at(t: float) -> str:
    """Seconds since the epoch as now() writes a time (UTC, no zone): the other way of epoch."""
    return _dt.datetime.fromtimestamp(t, _dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def seconds_between(a: str, b: str) -> float:
    return (_dt.datetime.fromisoformat(b) - _dt.datetime.fromisoformat(a)).total_seconds()


def epoch(stamp: str) -> float:
    """A stamp of now() (or one with its zone) as seconds since the epoch, for a comparison with file times."""
    t = _dt.datetime.fromisoformat(stamp)
    return (t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)).timestamp()


def round_numbers(folder: Path, prefix: str) -> list[int]:
    """The rounds of the files `<prefix>_<n>.json` in `folder` (none when it is not there), in order. A name whose `n`
    is not all ASCII digits is no file of a round."""
    ns = []
    for p in folder.glob(f"{prefix}_*.json"):
        n = p.stem[len(prefix) + 1:]
        if n.isascii() and n.isdigit():
            ns.append(int(n))
    return sorted(ns)


def one_line(text: str, n: int | None = None) -> str:
    """The text on one line (each run of white space one blank), cut to `n` characters."""
    return " ".join(text.split())[:n]


def emit(data: Any) -> None:
    """Print machine-readable output for the driver / agents."""
    print(_dumps(data))


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def parse_listish(value: Any) -> list:
    """CodeWiki stores some list fields as stringified Python lists."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        s = value.strip()
        if s in ("", "None", "[]"):
            return []
        try:
            out = json.loads(s)
        except json.JSONDecodeError:
            try:
                out = ast.literal_eval(s)
            except (ValueError, SyntaxError):
                return []
        if isinstance(out, (list, tuple, set)):
            return list(out)
    return []


def run(cmd: list[str] | str, cwd: Path | None = None, timeout: int | None = None,
        env: dict | None = None, shell: bool = False, input: str | None = None) -> subprocess.CompletedProcess:
    full_env = {**os.environ, **(env or {})}
    return run_proc(cmd, cwd=cwd, timeout=timeout, env=full_env, shell=shell, input=input)


def run_caught(cmd: list[str] | str, **kw) -> tuple[subprocess.CompletedProcess | None, str]:
    """run, and the words of what stopped it when it did not run to its end (a timeout, a command that cannot
    start): (the result, "") or (None, the error's words)."""
    try:
        return run(cmd, **kw), ""
    except Exception as e:  # noqa: BLE001
        return None, str(e)


def run_timed(cmd: list[str] | str, timeout: int, **kw) -> subprocess.CompletedProcess:
    """run, and past `timeout` a result as a shell's `timeout` gives: exit 124, "timed out after <n>s" on stderr."""
    try:
        return run(cmd, timeout=timeout, **kw)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", f"timed out after {timeout}s")


# Every command tak runs (a repo's build, test case, harness, a profile's command) runs in a process group of its
# own: a test that signals its whole group (`kill -USR2 0`, as php-src's FPM tests do when a pid file is not there
# yet) reaches only itself, not tak; a timeout kills the whole group (the children a case started too, not only
# its `sh`). tak keeps the live groups, so a tak that is stopped stops them (stop_groups, from the cli's signal
# handler), and starts no more once stopping.
_GROUPS: set[int] = set()
_GLOCK = threading.Lock()
_STOPPING = False
KILL_GRACE = 5            # Grace period between SIGTERM and SIGKILL for a timed-out process group.
# Cap each test case's in-memory output as well as its runtime to bound memory use.
CASE_OUTPUT_MAX = 1 << 30      # bytes of one stream of a test case (run_proc raw)


class OutputCapped(subprocess.TimeoutExpired):
    """A test case stopped for printing more than `cap` bytes on one stream; its output is not kept. A
    TimeoutExpired, so every caller handles it as a case that did not end."""

    def __init__(self, cmd, cap: int):
        super().__init__(cmd, 0)
        self.cap = cap

    def __str__(self):
        return f"stopped after {self.cap} bytes of output on one stream (it prints without end)"


# Cap each test case's memory too: cases run one per CPU, and one case that allocates by a huge number it is given
# can take most of a machine shared by several runs in seconds, before its timeout. The memory of the case's whole
# tree of processes (proc.tree_memory: what is their own, not the libraries they share) is looked at every
# MEM_POLL seconds; over the cap the group is killed and MemoryCapped raised. Not RLIMIT_AS: runtimes that reserve
# much more address space than they use (a VM, a garbage-collected heap) would die for nothing, and a failed
# allocation would end the program with an answer of its own that tak could not tell from a real one.
MEM_POLL = 0.1
CASE_MEMORY_FLOOR = 4 << 30    # the least `auto` gives one case, however many run at once
CASE_MEMORY_SHARE = 0.5        # `auto`: this share of the machine's memory, split among the cases run at once
CASE_MEMORY_ENV = "TAK_CASE_MEMORY"    # beats the config (one knob for a machine shared by runs); read, never set
CASE_MEMORY_KEY = "tests.case_memory"
_CASE_MEMORY: int | None = None        # set_case_memory (the config, tak/cli ws_of); None: auto by the CPUs


class MemoryCapped(subprocess.TimeoutExpired):
    """A test case stopped for holding more than `cap` bytes of memory (`by_kernel`: the kernel killed it when the
    machine ran out); its output is not kept. A TimeoutExpired, so every caller handles it as a case that did not
    end."""

    def __init__(self, cmd, cap: int, by_kernel: bool = False):
        super().__init__(cmd, 0)
        self.cap, self.by_kernel = cap, by_kernel

    def __str__(self):
        if self.by_kernel:
            return ("killed by the kernel when the machine ran out of memory while it ran (tak makes a case's "
                    "programs the first the kernel kills)")
        return (f"stopped: it used more than {self.cap >> 20} MiB of memory (tak's cap for one case; config "
                f"{CASE_MEMORY_KEY})")


_SIZE = re.compile(r"(\d+)\s*([kmgt]?)(?:i?b)?", re.IGNORECASE)


def size_bytes(v: Any) -> int | None:
    """A size as the config gives it: a whole number of bytes (0: no cap) or a number with K, M, G or T (binary:
    "2G" is 2 GiB, "512MiB", "1gb"); None when it is not one."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v if v >= 0 else None
    if isinstance(v, str) and (m := _SIZE.fullmatch(v.strip())):
        return int(m.group(1)) << (10 * " kmgt".index(m.group(2).lower() or " "))
    return None


def case_memory_auto(jobs: int) -> int:
    """`auto`: CASE_MEMORY_SHARE of the machine's memory split among `jobs` cases at once, never under
    CASE_MEMORY_FLOOR (the floor alone where the machine does not say its memory)."""
    total = proc.mem_total()
    return max(CASE_MEMORY_FLOOR, int(total * CASE_MEMORY_SHARE) // max(1, jobs)) if total else CASE_MEMORY_FLOOR


def set_case_memory(n: int | None) -> None:
    """The cap of each case this process runs, from the run's config (None: auto)."""
    global _CASE_MEMORY
    _CASE_MEMORY = n


def case_memory() -> int:
    """Bytes of memory one test case may hold (0: no cap): CASE_MEMORY_ENV when it reads as a size, else the one
    set from the config, else auto by the CPUs."""
    if (n := size_bytes(os.environ.get(CASE_MEMORY_ENV, ""))) is not None:
        return n
    return _CASE_MEMORY if _CASE_MEMORY is not None else case_memory_auto(os.cpu_count() or 1)


def run_case(cmd: list[str] | str, cwd: Path | str, env: dict | None = None, timeout: float | None = None,
             input: str | None = None, shell: bool = False, max_output: int | None = None,
             max_memory: int | None = None) -> dict:
    """One run of a test case (run_proc raw, reaped): {"stdout", "stderr", "exit_code"}. A run that did not reach an
    end of its own has a word for its exit code and says why in its stderr: "exec_error" (it could not start),
    "timeout" (over `timeout`), "output_cap" (over `max_output` bytes on one stream), "mem_cap" (over `max_memory`
    bytes, default case_memory(); or killed by SIGKILL while the kernel killed for want of memory: /proc/vmstat
    oom_kill went up). The one place for all four compare engines."""
    kills = proc.oom_kills()
    try:
        r = run_proc(cmd, cwd=cwd, env=env, timeout=timeout, shell=shell, input=input, reap=True, raw=True,
                     max_output=max_output, max_memory=max_memory)
        if (r.returncode in (-signal.SIGKILL, 128 + signal.SIGKILL) and kills is not None
                and (proc.oom_kills() or 0) > kills):
            return {"stdout": "", "stderr": str(MemoryCapped(cmd, 0, by_kernel=True)), "exit_code": "mem_cap"}
        return {"stdout": r.stdout, "stderr": r.stderr, "exit_code": r.returncode}
    except OutputCapped as e:
        return {"stdout": "", "stderr": str(e), "exit_code": "output_cap"}
    except MemoryCapped as e:
        return {"stdout": "", "stderr": str(e), "exit_code": "mem_cap"}
    except subprocess.TimeoutExpired:
        return {"stdout": "", "stderr": f"timeout after {timeout}s", "exit_code": "timeout"}
    except (OSError, ValueError) as e:
        return {"stdout": "", "stderr": str(e), "exit_code": "exec_error"}


def _killpg(pgid: int, sig: int) -> None:
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def run_proc(cmd: list[str] | str, cwd: Path | str | None = None, env: dict | None = None,
             timeout: float | None = None, shell: bool = False, input: str | None = None, reap: bool = False,
             errors: str | None = None, raw: bool = False, max_output: int | None = None,
             max_memory: int | None = None, *, _bytes: bool = False, _cap: int | None = None,
             _mem: int = 0) -> subprocess.CompletedProcess:
    """subprocess.run(capture_output=True, text=True) in a process group of its own (see above); `env` is the whole
    environment (None: tak's). No input: stdin is /dev/null (a group that is not the terminal's would stop on a
    read). Over `timeout`: SIGTERM to the group, SIGKILL after KILL_GRACE, then TimeoutExpired as subprocess.run
    raises it. `reap`: what is left in the group once the command ended is killed (a test case's server or
    daemon; not a build's, which may leave one on purpose). `raw`: a test case: its bytes kept exactly (input and
    output through tak/core/octets.py, surrogateescape; no newline translation), so outputs compare byte for byte;
    over `max_output` bytes (default CASE_OUTPUT_MAX) on one stream the group is killed and OutputCapped raised;
    over `max_memory` bytes held by its tree of processes (None: case_memory(); 0: no cap) the group is killed and
    MemoryCapped raised. A test case's processes are the first the kernel kills when the machine runs out of
    memory (proc.oom_first), not tak's nor another run's."""
    if _STOPPING:
        raise subprocess.SubprocessError("tak is stopping: no new command")
    if raw:
        try:
            r = run_proc(cmd, cwd, env, timeout, shell, None if input is None else octets.encode(input), reap,
                         _bytes=True, _cap=max_output or CASE_OUTPUT_MAX,
                         _mem=case_memory() if max_memory is None else max_memory)
        except (OutputCapped, MemoryCapped):
            raise
        except subprocess.TimeoutExpired as e:
            raise subprocess.TimeoutExpired(e.cmd, e.timeout, octets.decode(e.output), octets.decode(e.stderr)) \
                from None
        return subprocess.CompletedProcess(r.args, r.returncode, octets.decode(r.stdout), octets.decode(r.stderr))
    text = not _bytes
    if (env if env is not None else os.environ).get(KIT_MARK) is None:     # what it leaves is the kit's (stop_inside)
        env = {**(env if env is not None else os.environ), KIT_MARK: str(PLUGIN_ROOT)}
    p = subprocess.Popen(cmd, cwd=cwd, env=env, shell=shell, text=text, errors=errors if text else None,
                         process_group=0,
                         stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if _cap:                                  # a test case (raw): the kernel's first pick, before tak and other runs
        proc.oom_first(p.pid)
    with _GLOCK:
        _GROUPS.add(p.pid)
    try:
        try:
            out, err = (_communicate_capped(p, input, timeout, _cap, _mem) if _cap
                        else p.communicate(input, timeout=timeout))
        except subprocess.TimeoutExpired:
            if _cap:                          # its group is killed already
                raise
            _killpg(p.pid, signal.SIGTERM)
            try:
                out, err = p.communicate(timeout=KILL_GRACE)
            except subprocess.TimeoutExpired:
                _killpg(p.pid, signal.SIGKILL)
                out, err = p.communicate()
            _killpg(p.pid, signal.SIGKILL)
            raise subprocess.TimeoutExpired(p.args, timeout, out, err) from None
        except BaseException:
            _killpg(p.pid, signal.SIGKILL)
            p.wait()
            raise
        if reap:
            _killpg(p.pid, signal.SIGKILL)
        return subprocess.CompletedProcess(p.args, p.returncode, out, err)
    finally:
        with _GLOCK:
            _GROUPS.discard(p.pid)


def _communicate_capped(p: subprocess.Popen, input: bytes | None, timeout: float | None,
                        cap: int, mem: int = 0) -> tuple[bytes, bytes]:
    """p.communicate(input, timeout) on a byte-mode p, keeping at most `cap` bytes of each stream: over it the group
    is killed and OutputCapped raised; with `mem`, every MEM_POLL seconds the memory p's tree of processes holds
    (proc.tree_memory; each process found is made the kernel's first pick too): over `mem` bytes the group is
    killed and MemoryCapped raised; over `timeout`, SIGTERM to the group, SIGKILL after KILL_GRACE, and
    TimeoutExpired with the output so far, as run_proc does."""
    bufs, over = (bytearray(), bytearray()), threading.Event()

    def pump(stream, buf):
        try:
            while chunk := stream.read1(1 << 16):
                room = cap - len(buf)
                buf += chunk[:max(room, 0)]
                if len(chunk) > room:
                    over.set()
                    _killpg(p.pid, signal.SIGKILL)
                    return
        except (OSError, ValueError):
            pass

    def feed():
        try:
            if input:
                p.stdin.write(input)
        except OSError:                       # it ended (or stopped reading) before taking all its input
            pass
        finally:
            try:
                p.stdin.close()
            except OSError:
                pass

    ts = [threading.Thread(target=pump, args=(p.stdout, bufs[0]), daemon=True),
          threading.Thread(target=pump, args=(p.stderr, bufs[1]), daemon=True)]
    if p.stdin:
        ts.append(threading.Thread(target=feed, daemon=True))
    for th in ts:
        th.start()

    def join(until: float | None) -> bool:
        for th in ts:
            th.join(None if until is None else max(0.0, until - time.monotonic()))
        return not any(th.is_alive() for th in ts)
    end = None if timeout is None else time.monotonic() + timeout
    marked, big = {p.pid}, False
    while True:                               # a step of MEM_POLL with a memory cap, else the whole wait at once
        step = end if not mem else time.monotonic() + MEM_POLL if end is None else \
            min(end, time.monotonic() + MEM_POLL)
        done = join(step)
        if over.is_set():
            break
        if done:                              # both streams closed: the program may still run (and allocate)
            try:
                p.wait(None if step is None else max(0.0, step - time.monotonic()))
                return bytes(bufs[0]), bytes(bufs[1])
            except subprocess.TimeoutExpired:
                pass
        if mem:
            pids = proc.tree(p.pid)
            for q in pids:
                if q not in marked:
                    marked.add(q)
                    proc.oom_first(q)
            if proc.tree_memory(pids) > mem:
                big = True
                break
        if end is not None and time.monotonic() >= end:
            break
    if big or over.is_set():
        _killpg(p.pid, signal.SIGKILL)
        join(time.monotonic() + KILL_GRACE)
        p.wait()
        raise MemoryCapped(p.args, mem) if big else OutputCapped(p.args, cap)
    _killpg(p.pid, signal.SIGTERM)
    if not join(time.monotonic() + KILL_GRACE):
        _killpg(p.pid, signal.SIGKILL)
        join(time.monotonic() + KILL_GRACE)
    _killpg(p.pid, signal.SIGKILL)
    p.wait()
    raise subprocess.TimeoutExpired(p.args, timeout, bytes(bufs[0]), bytes(bufs[1]))


_STOP_NOTE: str | None = None


def stop_note(text: str | None) -> None:
    """What a signal's stop says of this command from now on, in place of "nothing is recorded" (`stop_words`): a
    command that only waits for work another process does loses nothing when it is stopped. None: the usual words."""
    global _STOP_NOTE
    _STOP_NOTE = text


def stop_words(signame: str) -> str:
    """What tak prints when a signal stops it."""
    if _STOP_NOTE:
        return f"tak was stopped by {signame} {_STOP_NOTE}"
    return f"tak was stopped by {signame} before it ended: nothing of this command is recorded; run it again"


def stop_groups() -> None:
    """tak is stopping (a signal): kill every group it runs, and start no new one."""
    global _STOPPING
    _STOPPING = True
    with _GLOCK:
        groups = list(_GROUPS)
    for g in groups:
        _killpg(g, signal.SIGKILL)


def find_tool(name: str, env_var: str | None = None) -> str | None:
    """Resolve an external tool: explicit env var, then PATH."""
    if env_var and os.environ.get(env_var):
        return os.environ[env_var]
    return shutil.which(name)


def slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_") or "node"


WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9]{2,}")
STOP = {"the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "into", "onto", "over", "under", "your", "you", "its", "has", "have", "not", "but", "all", "any", "can", "will", "shall", "must", "should", "may", "via", "per", "each", "such", "other", "than", "then", "them", "they", "their", "module", "modules", "system", "function", "functions", "support", "supports", "provides", "provide", "handling", "handles", "using"}


def keywords(text: str) -> list[str]:
    """Lower-cased content words, splitting camelCase and snake_case."""
    words = []
    for w in WORD_RE.findall(text.replace("_", " ")):
        for part in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", w):
            p = part.lower()
            if len(p) > 2 and p not in STOP:
                words.append(p)
    return words
