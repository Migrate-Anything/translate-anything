"""The whole output of what tak ran, kept on disk; the records keep an excerpt and say where the rest is.

A text longer than what a record keeps is written
whole to `<ws.tak>/logs/<kind>/<round>/<name>.log` (gzip when big), and the record keeps `excerpt()`: its head and its
tail with one line between them, `[... N lines left out; the whole output: tak show <id> --ws <root>]`. A failed build
and a test round's runner output are always kept (`save`): an agent may cite them.

Each saved log has one line in `<ws.tak>/logs/index.jsonl` (id, key, kind, round, unit, command, exit code, sha256 of
the text, size): `tak show <key or id>` finds it there, and tak/core/evidence.py checks a citation `cmd:<id>:<a>-<b>`
against it (the hash: a log changed after tak wrote it is not evidence; hooks/guard.py keeps agents out of logs/).

Only what would be cut is written, so a run whose cases print little writes almost nothing (php-src's 23,697 kept
cases print 1.3 KB at the median and 1.4 KB at p99, under the 1500 a record keeps). All the logs of a workspace stay
under TAK_LOG_CAP_MB (default 2048); past it a record keeps its excerpt and says the whole text was not kept."""

from __future__ import annotations

import fcntl
import gzip
import hashlib
import os
import re
from pathlib import Path

from tak.core.util import TakError, append_jsonl, now, read_jsonl, slug, write_atomic

GZIP_AT = 256 << 10         # a log over 256 KB is written compressed (a failed cargo build's JSON: MBs)
INDEX = "index.jsonl"
SHOW_MAX = 2000             # lines `tak show` prints when no part is asked for
POINTER = re.compile(r"\[\.\.\. \d+ (?:lines|characters) left out; (?P<where>the whole output[^\]\n]*)\]")


def logs_dir(ws) -> Path:
    return ws.tak / "logs"


def cap_bytes() -> int:
    try:
        return int(float(os.environ.get("TAK_LOG_CAP_MB", "2048")) * (1 << 20))
    except ValueError:
        return 2048 << 20


def _bytes(s: str) -> bytes:
    """A program's output may hold bytes that are not UTF-8 (surrogate escapes, tak/core/octets.py): kept as is."""
    try:
        return s.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError:
        return s.encode("utf-8", "backslashreplace")


def _text(cmd, exit, key: str, stdout: str, stderr: str, text: str | None) -> str:
    head = []
    if cmd is not None:
        head.append(f"$ {cmd if isinstance(cmd, str) else ' '.join(map(str, cmd))}")
    if exit is not None:
        head.append(f"# exit {exit}")
    head.append(f"# key {key}")
    if text is not None:
        return "\n".join(head) + "\n" + text
    return "\n".join(head) + "\n--- stdout ---\n" + (stdout or "") + "\n--- stderr ---\n" + (stderr or "")


def _ws_root(ws) -> Path:
    return getattr(ws, "top", ws).root


def ref(ws, log_id: str) -> str:
    return f"tak show {log_id} --ws {_ws_root(ws)}"


def save(ws, kind: str, key: str, *, cmd=None, exit=None, stdout: str = "", stderr: str = "", text: str | None = None,
         round=None, unit: str | None = None, also: list[str] | None = None) -> dict:
    """Write one log; return {"id", "log"} (the path), or {"id": None, "skipped": why} past the cap. `also`: more
    failure keys this log is the output of (a test round's runner output is also `tests:build` when it did not
    build)."""
    body = _bytes(_text(cmd, exit, key, stdout, stderr, text))
    d = logs_dir(ws)
    sub = Path(slug(kind)) / ("-" if round is None else slug(str(round)))
    if unit:
        sub = sub / slug(unit)
    name = f"{slug(key)[:80]}-{hashlib.sha256(key.encode('utf-8', 'surrogateescape')).hexdigest()[:8]}"
    d.mkdir(parents=True, exist_ok=True)
    with open(d / ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        idx = d / INDEX
        used = _used(d, idx)
        if used + len(body) > cap_bytes():
            return {"id": None, "skipped": f"the run's logs reached TAK_LOG_CAP_MB ({cap_bytes() >> 20})"}
        (d / sub).mkdir(parents=True, exist_ok=True)
        n, stem = 1, name
        while (d / sub / f"{stem}.log").exists() or (d / sub / f"{stem}.log.gz").exists():
            n += 1
            stem = f"{name}.{n}"
        gz = len(body) > GZIP_AT
        final = d / sub / f"{stem}.log{'.gz' if gz else ''}"
        write_atomic(final, gzip.compress(body, 6) if gz else body)
        log_id = str(sub / stem)
        rec = {"id": log_id, "key": key, **({"also": list(also)} if also else {}), "kind": kind, "round": round,
               "unit": unit,
               "cmd": None if cmd is None else (cmd if isinstance(cmd, str) else " ".join(map(str, cmd))),
               "exit": exit, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body),
               "file": str(final.relative_to(d)), "at": now()}
        append_jsonl(idx, rec)
        (d / USED).write_text(f"{used + len(body)} {idx.stat().st_size}")
    return {"id": log_id, "log": str(final)}


USED = ".used"              # "<bytes of the logs> <size of the index then>": the sum is not read again at each save


def _used(d: Path, idx: Path) -> int:
    """The bytes the index's logs hold (under the lock): the number saved with the index's size, or summed again when
    the index is not the one it was saved with (a run of an older tak, a copy)."""
    if not idx.exists():
        return 0
    try:
        n, size = (d / USED).read_text().split()
        if int(size) == idx.stat().st_size:
            return int(n)
    except (OSError, ValueError):
        pass
    used = 0
    for e in read_jsonl(idx):
        try:
            used += int(e.get("bytes", 0))
        except (ValueError, TypeError):
            pass
    return used


def excerpt(text: str, limit: int, rec: dict | None = None, ws=None, where: str | None = None) -> str:
    """`text` if it fits in `limit`, else its head (a third) and its tail (the rest), cut at line ends, with one line
    between them that says how much is left out and where the whole text is (`rec` from save, or `where`: a file
    that holds it)."""
    text = text or ""
    if len(text) <= limit:
        return text
    if where:
        where = f"the whole output: {where}"
    elif rec is None and (m := POINTER.search(text)):         # an excerpt cut again: it still says where the text is
        where = m["where"]
        text = text[:m.start()] + text[m.end():]
    elif rec and rec.get("id"):
        where = f"the whole output: {ref(ws, rec['id']) if ws is not None else 'tak show ' + rec['id']}"
    elif rec and rec.get("skipped"):
        where = f"the whole output was not kept: {rec['skipped']}"
    else:
        where = "the whole output was not kept"
    room = max(0, limit - len(where) - 40)      # the line between the head and the tail counts too
    h = room // 3
    t = room - h
    head = text[:h]
    if (i := head.rfind("\n")) > h // 2:
        head = head[:i + 1]
    tail = text[len(text) - t:]
    if 0 <= (j := tail.find("\n")) < t // 2:
        tail = tail[j + 1:]
    left = text[len(head):len(text) - len(tail)]
    n = left.count("\n")
    what = f"{n} lines" if n else f"{len(left)} characters"
    return f"{head}{'' if head.endswith(chr(10)) or not head else chr(10)}[... {what} left out; {where}]\n{tail}"


def keep(ws, kind: str, key: str, text: str, limit: int, **kw) -> str:
    """The excerpt a record keeps of `text`; the whole text is saved first when it does not fit."""
    text = text or ""
    if len(text) <= limit:
        return text
    return excerpt(text, limit, save(ws, kind, key, text=text, **kw), ws)


# ---------------------------------------------------------------- reading
def entries(ws) -> list[dict]:
    out = []
    for w in ws.both():
        idx = logs_dir(w) / INDEX
        if not idx.exists():
            continue
        for e in read_jsonl(idx):
            e["_dir"] = str(logs_dir(w))
            out.append(e)
    return out


def find(ws, what: str, round=None) -> list[dict]:
    """The logs an id or a key names, newest last (a key: those of `round` only when given)."""
    es = entries(ws)
    by_id = [e for e in es if e.get("id") == what]
    if by_id:
        return by_id
    hits = [e for e in es if e.get("key") == what or what in (e.get("also") or [])]
    if round is not None:
        hits = [e for e in hits if str(e.get("round")) == str(round)]
    return hits


def show(what: str, round_, hits: list[dict], lines: str | None = None, grep: str | None = None, context: int = 2,
         head: int | None = None, tail: int | None = None) -> str:
    """`tak show`: the newest of the logs `find` gave for `what`, numbered, or the part of it asked for (--lines,
    --grep with --context lines around, --head, --tail): an agent cites `cmd:<id>:<first>-<last>` from it
    (tak/core/evidence.py)."""
    if not hits:
        raise TakError(f"no saved output for `{what}`" + (f" in round {round_}" if round_ is not None else "")
                       + ": tak saves the whole output of a failed build, of a test round, and of a failure whose "
                       "output a record cut (the record's text says `tak show <id>` then); `tak show <key> --list` "
                       "lists what there is")
    e = hits[-1]
    text = text_of(e).splitlines()
    n = len(text)
    pick = list(range(n))
    if lines:
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", lines.strip())
        if not m:
            raise TakError("--lines: <first>-<last>, e.g. 120-180")
        lo, hi = int(m[1]), int(m[2] or m[1])
        pick = [i for i in pick if lo - 1 <= i < hi]
    if grep:
        try:
            rx = re.compile(grep)
        except re.error as err:
            raise TakError(f"--grep: {err}") from None
        hit = [i for i in pick if rx.search(text[i])]
        c = max(0, context)
        near = sorted({j for i in hit for j in range(max(0, i - c), min(n, i + c + 1))})
        keep = set(pick)
        pick = [i for i in near if i in keep]
    if head:
        pick = pick[:head]
    if tail:
        pick = pick[-tail:]
    more = ""
    if len(pick) > SHOW_MAX and not (head or tail):
        more = (f"# ... {len(pick) - SHOW_MAX} more lines: ask for a part with --lines, --grep, --head or --tail\n")
        pick = pick[:SHOW_MAX]
    out = [f"# log {e['id']} ({n} lines; key {e['key']}" + (f", round {e['round']}" if e.get("round") is not None
                                                             else "") + (f", unit {e['unit']}" if e.get("unit") else "")
           + (f", {len(hits) - 1} older" if len(hits) > 1 else "")
           + f"). Cite lines as cmd:{e['id']}:<first>-<last>"
           + ("" if intact(e) else ". WARNING: the file is not the one tak wrote")]
    prev = None
    for i in pick:
        if prev is not None and i != prev + 1:
            out.append("...")
        out.append(f"{i + 1:6}| {text[i]}")
        prev = i
    return "\n".join(out) + "\n" + more


def read(entry: dict) -> bytes:
    p = Path(entry["_dir"]) / entry["file"]
    b = p.read_bytes()
    return gzip.decompress(b) if p.name.endswith(".gz") else b


def text_of(entry: dict) -> str:
    return read(entry).decode("utf-8", "surrogateescape")


def intact(entry: dict) -> bool:
    try:
        return hashlib.sha256(read(entry)).hexdigest() == entry.get("sha256")
    except (OSError, gzip.BadGzipFile, EOFError):
        return False
