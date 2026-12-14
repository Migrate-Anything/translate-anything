"""The source side of the difftest harness: written first, held by tak.

Why: difftest compares the old code with the new through small programs written for the measure: a driver on each
side of a library, a twin in the source language (a program on the old code). What the source side prints is THE
ANSWER of difftest and of the corpus.

The rule (one for every hand-written source side, a twin or a driver, and for both directions): the source side is
a pipe. The run's input reaches the old code's own entry point as the run got it, and what the old code returns is
printed so that two different answers of the old code print differently. Everything that makes the two sides agree
(the new code's "no value" spelled in the source's word, an error kind's name) is the TARGET side's work. A
difference the target side cannot print away is a real one: it fails in the test rounds and goes to the code.

Flow (one agent writes both sides: the one that builds the measure, tak/phases/measure/measure.py; the page of each side is
its brief, tak/phases/measure/brief_tests.py):
  write   the part `difftest.source` (`tak verify harness source`): config.json's source side (`source_build`, each
          program's "source", the corpus, the cases, the twins, the source drivers). It can be written before the
          new code exists: its check builds and runs the old code only.
  hold    when it passes, tak keeps a copy (`freeze`: .tak/difftest/source_side/, its files and the source side of
          config.json). The check of the whole harness compares with it (`hold`): what changed since is taken (its
          owner changed it), the copy follows, the answers are recorded again, and a line of the warnings book names
          the files, so a reader knows the answers the new code is held to are not those of the first check.
  target  the part `difftest.harness` (`tak verify harness`): `target_build`, each program's "target", the target
          drivers, "reach", written to what the source side prints.

Covers: any program whose source side is written for the measure, in any language pair. Does not cover: a source
side bent to what the new code prints (the line of the warnings book says that it changed, not whether the change
is right: nobody reads the source side as a pipe any more, nor the two drivers side by side); a value no corpus
input reaches; an expected value changed in a translated test."""

from __future__ import annotations

import shutil
from pathlib import Path

from tak.core.util import file_sha, now, read_json, rmtree, write_json
from tak.run.ws import Workspace

PHASE = "tests"
UNIT = "difftest.source"
TARGET_UNIT = "difftest.harness"
# config.json keys the target side writes; every other key is the source side's
TARGET_TOP = ("target_build", "reach", "reach_none_reason")
TARGET_PROG = ("target", "target_files", "not_called")
SHOWN = 20


def _dt(ws: Workspace) -> Path:
    return ws.tak / "difftest"


# ---------------------------------------------------------------- the source side of config.json
def _prog_view(p):
    if not isinstance(p, dict):
        return p
    v = {k: x for k, x in p.items() if k not in TARGET_PROG and k != "driver"}
    d = p.get("driver")
    if isinstance(d, dict) and d.get("source") is not None:
        v["driver"] = {"source": d["source"]}
    return v


def view(cfg: dict) -> dict:
    """config.json without the target side's keys (TARGET_TOP, TARGET_PROG, a driver's "target")."""
    out = {k: v for k, v in cfg.items() if k not in TARGET_TOP and k != "programs"}
    if "programs" in cfg:
        ps = cfg["programs"]
        out["programs"] = {n: _prog_view(p) for n, p in ps.items()} if isinstance(ps, dict) else ps
    return out


def _merge(frozen: dict, cur: dict) -> dict:
    """The held source side with the target side `cur` has now. A program the source side does not have is not
    kept: the programs are the source side's. A driver's "source" list the source side left out may be given."""
    out = {k: v for k, v in cur.items() if k in TARGET_TOP}
    out |= {k: v for k, v in frozen.items() if k != "programs"}
    fp = frozen.get("programs")
    cp = cur.get("programs") if isinstance(cur.get("programs"), dict) else {}
    if not isinstance(fp, dict):
        if "programs" in frozen:
            out["programs"] = fp
        return out
    out["programs"] = {}
    for n, p in fp.items():
        c = cp.get(n) if isinstance(cp.get(n), dict) else {}
        if not isinstance(p, dict):
            out["programs"][n] = p
            continue
        q = {**{k: v for k, v in p.items() if k != "driver"}, **{k: v for k, v in c.items() if k in TARGET_PROG}}
        cd = c.get("driver") if isinstance(c.get("driver"), dict) else {}
        ds = (p.get("driver") or {}).get("source", cd.get("source"))
        if ds is not None or cd.get("target") is not None:
            q["driver"] = {**({"source": ds} if ds is not None else {}),
                           **({"target": cd["target"]} if cd.get("target") is not None else {})}
        out["programs"][n] = q
    return out


def _config_diff(frozen: dict, cur: dict) -> list[str]:
    """What of config.json's source side is not as held (names of keys, for a reader)."""
    v = view(cur)
    fp, vp = frozen.get("programs"), v.get("programs")
    same_order = not (isinstance(fp, dict) and isinstance(vp, dict)) or list(fp) == list(vp)
    if _merge(frozen, cur) == cur and same_order:
        return []
    out = [f"config.json `{k}`" for k in sorted(set(frozen) | set(v)) if k != "programs" and frozen.get(k) != v.get(k)]
    if not (isinstance(fp, dict) and isinstance(vp, dict)):
        return out + (["config.json `programs`"] if fp != vp else [])
    out += [f"config.json program `{n}` (not a program of the source side)" for n in vp if n not in fp]
    out += [f"config.json program `{n}` (taken out)" for n in fp if n not in vp]
    for n in fp:
        a, b = fp[n], vp.get(n)
        if n not in vp or not (isinstance(a, dict) and isinstance(b, dict)):
            continue
        for k in sorted(set(a) | set(b)):
            if a.get(k) != b.get(k) and not (k == "driver" and "driver" not in a):
                out.append(f"config.json program `{n}`: `{k}`")
    return out or ["config.json (the order of its programs)"]


# ---------------------------------------------------------------- the files of the source side, held
def side_files(ws: Workspace) -> list[Path]:
    """The files of .tak/difftest the old side reads: the cases, the twins, the source drivers and the helper
    scripts (every glue file but config.json and the ones a program names on its target side alone)."""
    # not at the top: tak.testing.diff.difftest imports this file
    from tak.testing.diff import difftest
    d = _dt(ws)
    glue, target_only = difftest.glue_files(ws)
    cfg = (d / "config.json").resolve()
    out = {p for p in glue if p not in set(target_only) and p != cfg}
    if (d / "cases").is_dir():
        out |= {p.resolve() for p in (d / "cases").glob("*.json")}
    return sorted(out)


def held_dir(ws: Workspace) -> Path:
    return _dt(ws) / "source_side"


def held(ws: Workspace) -> dict | None:
    r = read_json(held_dir(ws) / "frozen.json", default={})
    return r if isinstance(r, dict) and isinstance(r.get("files"), dict) and isinstance(r.get("config"), dict) else None


def freeze(ws: Workspace) -> dict:
    """tak's copy of the source side as it is now: its files and the source side of config.json."""
    d, h = _dt(ws).resolve(), held_dir(ws)
    if h.exists():
        rmtree(h)
    files = {}
    for p in side_files(ws):
        rel = str(p.relative_to(d))
        dest = h / "files" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest)
        files[rel] = file_sha(p)
    cfg = read_json(d / "config.json", default={})
    rec = {"at": now(), "files": files, "config": view(cfg if isinstance(cfg, dict) else {})}
    write_json(h / "frozen.json", rec)
    return rec


def hold(ws: Workspace) -> dict:
    """The check of the whole harness: is the source side as held? Nothing is held before the source unit passed
    (or on a harness of one unit): {}. What changed since is taken: the copy follows the change,
    {"changed": [...]}, and the answers are recorded again from the old code. One agent owns both sides of the
    harness (the one that builds the measure, then the one that owns the fix loop), so a change of the source
    side is its own to make. The caller writes the warning line in a fix loop."""
    rec = held(ws) if ws.is_done(PHASE, UNIT) else None
    if not rec:
        return {}
    d = _dt(ws)
    files = [rel for rel, sha in rec["files"].items() if not (d / rel).is_file() or file_sha(d / rel) != sha]
    cfg = read_json(d / "config.json", default={})
    cfg = cfg if isinstance(cfg, dict) else {}
    keys = _config_diff(rec["config"], cfg)
    if not files and not keys:
        return {}
    freeze(ws)
    return {"changed": files + keys}


def glue(ws: Workspace, cfg: dict | None = None) -> dict[str, list[Path]]:
    """{program: [file...]} of the programs whose source side is written for the measure: the source files of its
    "driver", and the twin folder its "source" runs from. A program of the old repo itself has none: no review."""
    # not at the top: tak.testing.diff.difftest imports this file
    from tak.testing.diff import difftest
    if cfg is None:
        cfg = difftest.config_or_empty(ws)
    out = {}
    for name, p in difftest.programs(cfg).items():
        fs = set(difftest.driver_files(ws, p).get("source") or [])
        parts = Path(str(p.get("source") or "")).parts
        if len(parts) > 1 and parts[0] == ".twins" and ".." not in parts:
            root = difftest.twins_dir(ws)
            folder, one = root / parts[1], root / Path(*parts[1:])
            if len(parts) > 2 and folder.is_dir():
                fs |= {x.resolve() for x in folder.rglob("*") if difftest._text_file(x)}
            elif one.is_file():
                fs.add(one.resolve())
        if fs:
            out[name] = sorted(fs)
    return out


def _show(ws: Workspace, f: Path) -> str:
    try:
        return str(f.relative_to(ws.root.resolve()))
    except ValueError:
        return str(f)


RULE = ("   THE SOURCE SIDE IS A PIPE. What it prints is the answer the new code is held to, so it changes nothing on "
        "the way, in either direction. In: the run's input goes to the old code's own entry point as the run got it "
        "(the bytes of stdin to the entry that takes bytes, a path to the one that takes a path); do not decode, "
        "re-encode, trim or split it first, or the old code's own handling of that input is never seen. Out: print "
        "each value the old code returns so that two different answers print two different texts: a missing value "
        "(null, nil, None, undefined) as its own word, never under the name of a real value of that kind (the "
        "root or default member, 0, -1, false, an empty text), even one no input here makes the old code return: "
        "the new code may return it, and the two outputs then match while the answers differ; an error as its kind with its message, never as an empty value; -1, an empty text, NaN, a number's "
        "form, an order as they are. Never choose what to print by what the new code prints or can say: making the "
        "two sides agree is the work of the target side, written after yours. Where the new code cannot say what "
        "the old code says, that is a real difference: the test rounds must see it.\n")


def target_note(ws: Workspace) -> str:
    """The page of the target side: where the source side written for the measure is."""
    g = glue(ws)
    if not g:
        return ""
    return ("   The source side written for the measure (read it: what it prints, in which order and words, is what "
            "your side prints):\n"
            + "".join(f"   - `{prog}`: " + ", ".join(f"`{_show(ws, f)}`" for f in fs[:8]) + "\n" for prog, fs in g.items()))
