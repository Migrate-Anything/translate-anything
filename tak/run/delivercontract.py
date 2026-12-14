"""The delivery contract (DELIVER.toml): read and checked, its paths in the workspace, and the rule of the files it
keeps and deletes (`_judge`: every reader of the two lists asks it, so they agree)."""

from __future__ import annotations

import difflib
import os
from functools import lru_cache
from pathlib import Path, PurePosixPath

import tomllib

from tak.core.paths import glob_part, glob_path, inside
from tak.core.util import (
    TakError,
    read_json,
    slug,
    write_json,
)
from tak.run.ws import Workspace

PHASE = "deliver"


UID = "deliver"


KEYS = {"place": str, "delete": list, "keep": list, "ignore": list, "env": dict, "timeout": int, "build": list,
        "abi": bool}


BUILD_KEYS = {"name": str, "commands": list, "checks": list, "source": bool, "install": dict}


TREE_SHOWN = 30          # install tree differences listed per build


OVER_SHOWN = 3           # files a line about a `keep` name that lost names


def ddir(ws: Workspace) -> Path:
    return ws.top.tak / "deliver"


def contract_path(ws: Workspace) -> Path:
    return ws.top.tak / "rules" / "DELIVER.toml"


def delivered(ws: Workspace) -> Path:
    return ws.top.root / "delivered"


def baseline_path(ws: Workspace, name: str) -> Path:
    return ddir(ws) / "baseline" / f"{slug(name)}.json"


def _base(ws: Workspace, name: str) -> dict:
    """One build's baseline ({} before it is made)."""
    return read_json(baseline_path(ws, name), default={})


def active(ws: Workspace) -> bool:
    return contract_path(ws).is_file()


# ---------------------------------------------------------------- the contract
def _commands(v) -> bool:
    """A list of commands: every entry a string with more than spaces in it (an empty list is one)."""
    return isinstance(v, list) and all(isinstance(c, str) and c.strip() for c in v)


def contract_errors(data: dict, source: Path | None = None, files: list[str] | None = None) -> list[str]:
    """What is wrong with a contract (its [deliver] table); `source` also checks that each `keep` keeps a file
    (`files`: the source's, when the caller walked it already)."""
    def unknown(d: dict, keys: dict, where: str) -> list[str]:
        out = []
        for k in d:
            if k not in keys:
                near = difflib.get_close_matches(k, list(keys), n=1)
                out.append(f"{where}: unknown key {k!r}" + (f" (did you mean {near[0]!r}?)" if near else ""))
        return out

    if not isinstance(data, dict):
        return ["the contract needs a [deliver] table"]
    errs = unknown(data, KEYS, "[deliver]")
    for k, t in KEYS.items():
        if k in data and not isinstance(data[k], t):
            errs.append(f"[deliver] {k} must be a {t.__name__}")
    if errs:
        return errs
    place = data.get("place", ".")
    if not inside(place):
        errs.append(f"[deliver] place must be a folder inside the repo, not {place!r}")
    for k in ("delete", "keep", "ignore"):
        # as `place` and the install paths: a `..` part names nothing under the root, so such a pattern matches no
        # path and its line of the contract would do nothing, with no word said
        bad = [p for p in data.get(k, []) if not isinstance(p, str) or not p.strip("/") or not inside(p)]
        if bad:
            errs.append(f"[deliver] {k}: each entry is a pattern relative to the repo root, not {bad[:3]}")
    if any(not isinstance(v, str) for v in data.get("env", {}).values()):
        errs.append("[deliver] env: every value is a string")
    if data.get("timeout", 1) <= 0:
        errs.append("[deliver] timeout must be more than 0 seconds")
    builds = data.get("build", [])
    if not builds:
        errs.append("the contract needs at least one [[deliver.build]] (name, commands): the check of a delivery is "
                    "that the repo's own build still works")
    names = set()
    for i, b in enumerate(builds):
        where = f"[[deliver.build]] {i + 1}"
        if not isinstance(b, dict):
            errs.append(f"{where} must be a table")
            continue
        errs += unknown(b, BUILD_KEYS, where)
        n = b.get("name")
        if not isinstance(n, str) or not n.strip():
            errs.append(f"{where} needs a name")
        elif slug(n) in names:
            errs.append(f"{where}: the name {n!r} is used twice")
        else:
            names.add(slug(n))
        for k in ("commands", "checks"):
            if not _commands(b.get(k, [])):
                errs.append(f"{where} {k} must be a list of commands")
        for k, t in (("source", bool), ("install", dict)):
            if k in b and not isinstance(b[k], t):
                errs.append(f"{where} {k} must be a {t.__name__}")
        inst = b.get("install")
        if b.get("source", True) is False and not inst:
            errs.append(f"{where}: source = false (the source has no such build) needs `install`, the paths the "
                        'build must install: {"bin/tool" = "exec", "share/doc/x/README" = "file", ...}')
        if inst and b.get("source", True) is not False:
            errs.append(f"{where}: `install` is only for a build the source does not have (source = false); a build "
                        "the source has is measured by running it on the source")
        if isinstance(inst, dict):
            for f, k in inst.items():
                if not inside(f):
                    errs.append(f"{where} install: {f!r} must be a path inside the install folder")
                if not isinstance(k, str) or not (k in ("file", "exec") or k.startswith("link:") and len(k) > 5):
                    errs.append(f'{where} install: {f!r} is "file", "exec" or "link:<target>", not {k!r}')
    if source is not None and not errs:
        files = _files(source, data.get("ignore", [])) if files is None else files
        for p in data.get("keep", []):
            one = {"keep": [p], "delete": data.get("delete", [])}
            hit = lost = None
            for f in files:
                if glob_part(f, p):
                    kept, why = _judge(one, f)
                    if kept:
                        break
                    hit, lost = hit or f, lost or why
            else:
                if hit is None:
                    errs.append(f"[deliver] keep: {p!r} matches no file of the source {source}")
                elif lost:
                    # a line of the contract that does nothing is said at init, as the one above: the writer meant
                    # a file to stay, and the delivery would delete it with no word
                    errs.append(f"[deliver] keep: {p!r} keeps no file: every file it matches (`{hit}`) is inside a "
                                f"folder `delete` removes whole ({lost[1]!r}), and a name with no `/` does not "
                                f"reach in there. To keep one, write its path (`{hit}`), or `**/{p.rstrip('/')}` "
                                "for every depth")
    return errs


def load_contract(path: Path, source: Path | None = None, files: list[str] | None = None) -> dict:
    """The contract's [deliver] table with the defaults filled in; TakError lists every problem (`source`, `files`:
    contract_errors)."""
    try:
        raw = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise TakError(f"delivery contract {path}: {e}") from e
    extra = [k for k in raw if k != "deliver"]
    errs = ([f"unknown table(s) {extra}: everything goes under [deliver]"] if extra else []) + \
        contract_errors(raw.get("deliver"), source, files)
    if errs:
        raise TakError(f"delivery contract {path}: " + "; ".join(errs))
    d = raw["deliver"]
    return {"place": d.get("place", "."), "delete": d.get("delete", []), "keep": d.get("keep", []),
            "abi": d.get("abi", True),
            "ignore": d.get("ignore", []), "env": d.get("env", {}), "timeout": d.get("timeout", 3600),
            "build": [{"name": b["name"], "commands": b.get("commands", []), "checks": b.get("checks", []),
                       "source": b.get("source", True), "install": b.get("install", {})} for b in d["build"]]}


def contract(ws: Workspace) -> dict:
    return load_contract(contract_path(ws))


def copy_contract(ws: Workspace, path: Path) -> None:
    """Checked against the source, then copied in, so the run does not depend on a file outside the workspace. The
    source's files a `keep` name matches and the contract deletes all the same (`overridden`) are written down and
    said in a note: nothing is stopped, the writer reads which reading tak took."""
    files = _files(ws.source, load_contract(path)["ignore"])     # the source is walked once
    c = load_contract(path, ws.source, files)
    contract_path(ws).parent.mkdir(parents=True, exist_ok=True)
    contract_path(ws).write_text(path.read_text())
    lost = overridden(c, files)
    if lost:
        write_json(overridden_path(ws), {"files": [list(x) for x in lost]})
    else:
        overridden_path(ws).unlink(missing_ok=True)
    if line := overridden_line(ws):
        ws.top.note(f"delivery contract: {line}", once=True)


# ---------------------------------------------------------------- what the contract keeps and deletes
def _whole(pat: str) -> str:
    """The folder a `delete` pattern removes as a whole: `x`, `x/*`, `x/**` and `x/**/*` all say "all of the folder
    x". The trailing `*` and `**` parts are cut while a name is left before them."""
    parts = pat.rstrip("/").split("/")
    while len(parts) > 1 and parts[-1] in ("*", "**"):
        parts.pop()
    return "/".join(parts)


@lru_cache(maxsize=8192)
def _folder_deleted(delete: tuple[str, ...], folder: str) -> str | None:
    """The `delete` pattern that removes the folder (or a folder above it) as a whole, else None. A pattern with a
    `/` is read from the repo root as ever: `third_party/**` removes `third_party`, not `doc/third_party`. Asked
    with the pattern's folder too (_whole), so the answer does not hang on whether `x/**` matches `x` itself (it
    does not before Python 3.13)."""
    parts = PurePosixPath(folder).parts
    for d in delete:
        p = d.rstrip("/")
        if glob_part(folder, p):
            return d
        if "/" in p and (w := _whole(p)) != p \
                and any(glob_path("/".join(parts[:j]), w) for j in range(1, len(parts) + 1)):
            return d
    return None


def _judge(c: dict, rel: str) -> tuple[str | None, tuple[str, str] | None]:
    """A path of the repo (a file or a folder) against the contract's `keep`: (the pattern that keeps it or None,
    (a `keep` name that matched it and lost, the `delete` pattern it lost to) or None).

    `keep` wins over `delete`, with one exception: a `keep` entry with no `/` (a name at any depth: `LICENSE`,
    `examples`) does not reach into a folder `delete` removes as a whole. The name's outermost match in the path is
    taken; when a folder above that match is deleted whole, the entry does not keep the path. Without this rule, a
    contract with `delete = ["third_party/**"]` and `keep = ["LICENSE", "examples"]`, meant for the repo's root,
    also keeps files deep in `third_party/` with those names, so no delivery can both delete the folder and keep
    them, and the deliverer fails every try. An entry with a `/` says where it is (`src/api.h` out of a deleted
    `src`; `**/LICENSE` for every depth), and wins as ever. Measured on the seven contracts of a benchmark: 19
    files of their sources match both lists, 13 meant to stay (`test_cmd/x.cpp`: the kept folder is above; `zlib.h`
    and `*.h`: no folder is deleted) and they still do; the 6 above are now deleted."""
    parts = PurePosixPath(rel).parts
    lost = None
    for k in c["keep"]:
        p = k.rstrip("/")
        if "/" in p:
            if glob_part(rel, p):
                return k, None
            continue
        i = next((i for i, x in enumerate(parts) if PurePosixPath(x).match(p)), None)
        if i is None:
            continue
        d = _folder_deleted(tuple(c["delete"]), "/".join(parts[:i])) if i else None
        if d is None:
            return k, None
        lost = lost or (k, d)
    return None, lost


def _kept(c: dict, rel: str) -> str | None:
    """The contract's `keep` pattern that keeps a path of the repo (_judge has the rule), else None."""
    return _judge(c, rel)[0]


def _deletes(c: dict, rel: str) -> str | None:
    """The contract's `delete` pattern a path of the repo matches, when no `keep` pattern keeps it; else None."""
    if _kept(c, rel):
        return None
    return next((p for p in c["delete"] if glob_part(rel, p)), None)


def overridden(c: dict, files: list[str]) -> list[tuple[str, str, str]]:
    """The files a `keep` name matches and the contract deletes all the same (_judge): (file, the `keep` name, the
    `delete` pattern that removes a folder above it)."""
    out = []
    for f in files:
        kept, lost = _judge(c, f)
        if not kept and lost and _deletes(c, f):
            out.append((f, *lost))
    return out


def overridden_path(ws: Workspace) -> Path:
    return ddir(ws) / "overridden.json"


def overridden_line(ws: Workspace) -> str:
    """What `overridden` found when the contract was copied in, as one sentence for the people who read the run
    (`tak init`, REPORT.md); "" when it found nothing (or the contract was copied by a kit that did not look)."""
    lost = [x for x in read_json(overridden_path(ws), default={}).get("files") or [] if len(x) == 3]
    if not lost:
        return ""
    names = sorted({k for _, k, _ in lost})
    pats = sorted({d for _, _, d in lost})
    return (f"{len(lost)} file{'s' if len(lost) > 1 else ''} of the source match a name `keep` lists "
            f"({', '.join(f'`{k}`' for k in names)}) but are inside a folder `delete` removes whole "
            f"({', '.join(f'`{d}`' for d in pats)}): the contract deletes them ("
            + ", ".join(f"`{f}`" for f, _, _ in lost[:OVER_SHOWN]) + (" ..." if len(lost) > OVER_SHOWN else "")
            + f"; all: {overridden_path(ws)}). A `keep` name with no `/` does not reach into such a folder: to keep "
            "a file there, write its path in `keep`, or `**/<name>` for every depth")


def deleted(ws: Workspace, files: list[str]) -> list[tuple[str, str]]:
    """Files of the target repo the delivery would delete (their delivered path matches `delete` and no `keep`):
    (file, the pattern); [] with no contract. A plan that writes one (a grammar file `*.re` where the contract
    deletes every `.re`) is told before any code is written, not at the delivery."""
    if not active(ws):
        return []
    c = contract(ws)
    out = []
    for f in files:
        if p := _deletes(c, str(PurePosixPath(c["place"]) / f)):
            out.append((f, p))
    return out


def _rel(rel: Path, name: str) -> str:
    """The path of `name`, in the folder `rel` of a walk, from the walk's root."""
    return str(rel / name) if str(rel) != "." else name


def _ignored(rel: str, ignore: list[str]) -> bool:
    return any(glob_part(rel, p) for p in ignore)


def _files(root: Path, ignore: list[str]) -> list[str]:
    """Files and links under root (not .git, not what `ignore` drops), as paths from root."""
    out = []
    for dp, dns, fns in os.walk(root):
        rel = Path(dp).relative_to(root)
        keep = []
        for d in sorted(dns):
            r = _rel(rel, d)
            if d == ".git" or _ignored(r, ignore):
                continue
            if (Path(dp) / d).is_symlink():
                out.append(r)
            else:
                keep.append(d)
        dns[:] = keep
        for f in fns:
            r = _rel(rel, f)
            if not _ignored(r, ignore):
                out.append(r)
    return sorted(out)


def texts_dir(ws: Workspace, name: str) -> Path:
    return ddir(ws) / "baseline" / f"{slug(name)}.texts"
