"""Reads cargo's build messages for tak, through the recipe's build reader contract (tak/run/recipe.py: the tool's
stdout on stdin, one JSON value printed). Run in the target's root.

  cargo.py build          `cargo build|check|clippy --message-format json`: [{file, line, level, text}], one for each
                          compiler error or warning. A file is relative to the target's root when cargo's path is under
                          it (tak makes every path relative too).

"""
import json
import sys
from pathlib import Path


def _user_span(root: Path, sp: dict | None) -> dict | None:
    """An error inside a macro of the standard library (a failed `assert!` in a const, a bad `format!` argument)
    has its primary span in the library's source (/rustc/<hash>/library/core/src/panic.rs): the place in the
    target's code is the macro call, up the expansion chain."""
    seen = 0
    while sp and sp.get("expansion") and seen < 20:
        fp = Path(sp.get("file_name", ""))
        if not fp.is_absolute() or fp.resolve().is_relative_to(root):
            break
        sp, seen = sp["expansion"].get("span"), seen + 1
    return sp


def build(stream: str, root: Path) -> list[dict]:
    diags = []
    for line in stream.splitlines():
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("reason") != "compiler-message":
            continue
        msg = obj.get("message", {})
        level = msg.get("level", "")
        if level not in ("error", "warning"):
            continue
        spans = msg.get("spans") or []
        prim = _user_span(root, next((s for s in spans if s.get("is_primary")), spans[0] if spans else None))
        file = ""
        if prim:
            fp = Path(prim["file_name"])
            if not fp.is_absolute():
                # cargo reports paths relative to the workspace root in most setups; else to the package's folder
                cand = root / fp
                fp = cand if cand.exists() or not obj.get("manifest_path") else Path(obj["manifest_path"]).parent / fp
            try:
                file = str(fp.resolve().relative_to(root))
            except ValueError:
                file = str(fp)
        diags.append({"level": level, "file": file, "line": prim.get("line_start") if prim else None,
                      "text": (msg.get("rendered") or msg.get("message", ""))[:4000]})
    return diags


if __name__ == "__main__":
    if sys.argv[1:2] != ["build"]:
        sys.exit("usage: cargo.py build  (cargo's JSON messages on stdin)")
    print(json.dumps(build(sys.stdin.read(), Path.cwd().resolve())))
