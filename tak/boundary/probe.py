"""What the C compiler of this machine says about the C side of a boundary: asked, not guessed.

The compiler supplies two platform-dependent values:

- basic type alignment, used by tak/boundary/layout.py to check struct layouts. Size alone does not determine
  alignment: `double _Complex` on x86-64 occupies 16 bytes but aligns to 8.
- the prefix the platform puts before every C name in an object file (`_` on Mach-O, none on ELF). Only this platform prefix is removed; underscores belonging to the symbol are preserved.

The boundary's `probe` (c-abi: profiles/boundaries/c-abi/probe.c) is compiled once a run with its snippet_compile
and its debug_flags (cc: -g), in .tak/analyze/c_probe/. Its debug info (layout_dump) gives, for each `struct { char c; T x; }`, the byte
where x starts: the alignment of T in a struct, as the compiler lays it out. link_defined, read as it prints it,
gives the name of `tak_probe_symbol`: what is before it is the prefix.

.tak/analyze/c_probe.json  tak: {"key", "format": the object file format ("elf64-x86-64"), "prefix",
                           "align": {"by_name": {DWARF name: n}, "by_kind": {"<encoding>/<size>": n, "pointer/<size>",
                           "enum/<size>"}}, "error"?: why there is no answer}

A key that two probe types answer differently (clang names every complex type "complex") is left out: the other
table answers. An object of another file format than the probe's (an old build with -m32) gets no alignment answer.
"""

from __future__ import annotations

import hashlib
import shlex
from pathlib import Path

from tak.boundary import objsyms
from tak.core.util import read_json, run_proc, write_json
from tak.run.recipe import run_reader
from tak.run.ws import Workspace

SYMBOL = "tak_probe_symbol"


def path(ws: Workspace) -> Path:
    return ws.top.tak / "analyze" / "c_probe.json"


def _boundary(ws: Workspace):
    # not at the top: tak.boundary.linksurface imports this file
    from tak.boundary import linksurface
    b = linksurface.boundary(ws)
    return b if b and b.probe else None


def _key(b) -> str:
    f = b.dir / b.probe
    text = f.read_text(errors="replace") if f.is_file() else ""
    reader = "".join(Path(w).read_text(errors="replace") for w in shlex.split(b.probe_reader.removeprefix("cmd:"))
                     if Path(w).is_file())          # the reader script's own text: a new reading, a new answer
    parts = (text, reader, b.snippet_compile, b.debug_flags, b.snippet_object, b.layout_dump, b.probe_reader,
             b.link_defined)
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


def get(ws: Workspace) -> dict:
    """The probe's answers (made once, then read from c_probe.json); {} when the source's boundary has no probe."""
    b = _boundary(ws)
    if b is None:
        return {}
    key = _key(b)
    got = read_json(path(ws), default={}) or {}
    if got.get("key") == key:
        return got
    with ws.top.lock("c_probe"):              # threads and processes of one run compile it once
        got = read_json(path(ws), default={}) or {}
        if got.get("key") == key:
            return got
        out = {"key": key, **run(b, ws.top.tak / "analyze" / "c_probe")}
        write_json(path(ws), out)
    return out


def prefix(ws) -> str:
    """The platform's symbol prefix, by the probe ('' with none, or when the probe could not say)."""
    if ws is None:
        return ""
    return get(ws).get("prefix", "")


def run(b, work: Path) -> dict:
    """Compile the probe in `work` and read it: {"format", "prefix", "align"} or {"error"}."""
    src = b.dir / b.probe
    if not src.is_file():
        return {"error": f"no probe file {src}"}
    if not (b.snippet_compile and b.snippet_object and b.layout_dump and b.probe_reader and b.link_defined):
        return {"error": f"the boundary {b.kind} has a probe and lacks snippet_compile, snippet_object, layout_dump, "
                         "probe_reader or link_defined to compile and read it"}
    work.mkdir(parents=True, exist_ok=True)
    f = work / src.name
    f.write_text(src.read_text())
    tmp = str(work)
    r = run_proc(b.snippet_compile.format(file=shlex.quote(str(f)), flags=b.debug_flags, tmp=shlex.quote(tmp)),
                 shell=True, cwd=tmp, timeout=120)
    obj = Path(b.snippet_object.format(tmp=tmp, stem=f.stem))
    if r.returncode != 0 or not obj.is_file():
        return {"error": f"`{b.snippet_compile}` on {src.name} failed (exit {r.returncode}): "
                         f"{(r.stderr or r.stdout).strip()[-600:]}"}
    d = run_proc(b.layout_dump.format(obj=shlex.quote(str(obj))), shell=True, errors="replace", timeout=120)
    got, why = run_reader(b.probe_reader.removeprefix("cmd:"), d.stdout)
    align = (got or {}).get("align") or {}
    fmt = (got or {}).get("format") or ""
    if not align.get("by_name") and not align.get("by_kind"):
        return {"error": f"`{b.layout_dump}` on the probe's object, read by `{b.probe_reader}`, gave no alignment: "
                         f"{why or (d.stderr or d.stdout).strip()[-600:]}"}
    raw = objsyms.read(b.link_defined.format(obj=shlex.quote(str(obj))))
    hit = sorted(n for n in raw["names"] if n.endswith(SYMBOL))
    if len(hit) != 1:
        return {"error": f"`{b.link_defined}` on the probe's object names {SYMBOL} {len(hit)} times "
                         f"({hit[:4]}): the platform's symbol prefix is not known"}
    return {"format": fmt, "prefix": hit[0][:-len(SYMBOL)], "align": align}
