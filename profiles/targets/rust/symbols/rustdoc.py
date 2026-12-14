"""Reads rustdoc's JSON for tak's symbols table (tak/testing/target/symbols.py, the `tak_json` form). Run in the target's root,
after `cargo doc` wrote its JSON (`--output-format json`) into OUT/doc.

  rustdoc.py OUT          prints {"files": [...], "items": [{name, kind, parent, file, line, col, end_line, end_col,
                          child?}]}: each item of the workspace's own crates, its file relative to the target's root;
                          the `A` of `impl Display for A` is its methods' parent, a struct its fields', an enum its
                          variants'; a module declared in one file (`mod x;`) whose code is in another is an item of
                          both, the declaring file's with `child`, the module's own file.

"""
import json
import sys
from pathlib import Path

KINDS = {"function": "fn", "struct": "type", "enum": "type", "union": "type", "trait": "type",
         "trait_alias": "type", "type_alias": "type", "extern_type": "type", "assoc_type": "type",
         "constant": "const", "static": "const", "assoc_const": "const", "struct_field": "field",
         "variant": "variant", "module": "module", "macro": "macro", "proc_macro": "macro"}


def _rel(root: Path, p: str) -> str:
    try:
        q = Path(p)
        return (q if q.is_absolute() else (root / q)).resolve().relative_to(root).as_posix()
    except ValueError:
        return ""


def _type_name(t) -> str:
    """The name of a rustdoc type (the `for` of an impl): its path's last segment, through references."""
    if not isinstance(t, dict):
        return ""
    if "resolved_path" in t:
        return str(t["resolved_path"].get("path") or t["resolved_path"].get("name") or "").rsplit("::", 1)[-1]
    if "borrowed_ref" in t:
        return _type_name(t["borrowed_ref"].get("type"))
    if "generic" in t:
        return str(t["generic"])
    if "primitive" in t:
        return str(t["primitive"])
    return ""


def _fields(kind) -> list:
    """The ids a struct's or a variant's `kind` holds ({plain: {fields}} / {tuple: [ids]})."""
    out = []
    for v in kind.values() if isinstance(kind, dict) else []:
        out += (v.get("fields") or []) if isinstance(v, dict) else [x for x in v or [] if x]
    return out


def table(out: Path, root: Path) -> dict:
    docs = sorted((out / "doc").glob("*.json"))
    if not docs:
        sys.exit(f"no rustdoc JSON in {out / 'doc'}")
    items, files = [], set()
    for d in docs:
        data = json.loads(d.read_text())
        index = data["index"]
        crate = data.get("root")
        crate_id = index[str(crate)].get("crate_id", 0) if str(crate) in index else 0
        parent: dict[str, str] = {}
        holder: dict[str, str] = {}                     # a module -> the module that declares it (`mod x;`)
        for mid, it in index.items():                   # who each item belongs to
            inner = it.get("inner") or {}
            if not isinstance(inner, dict):
                continue
            if "module" in inner:
                for c in inner["module"].get("items") or []:
                    holder[str(c)] = mid
            if "impl" in inner:
                name = _type_name(inner["impl"].get("for"))
                for c in inner["impl"].get("items") or []:
                    parent[str(c)] = name
            for k in ("trait", "struct", "union"):
                if k in inner:
                    kids = list(inner[k].get("items") or []) + _fields(inner[k].get("kind"))
                    kids += inner[k].get("fields") or []
                    for c in kids:
                        parent[str(c)] = it.get("name") or ""
            if "enum" in inner:
                for c in inner["enum"].get("variants") or []:
                    parent[str(c)] = it.get("name") or ""
            if "variant" in inner:
                for c in _fields(inner["variant"].get("kind")):
                    parent[str(c)] = it.get("name") or ""
        for iid, it in index.items():
            sp, inner, name = it.get("span"), it.get("inner") or {}, it.get("name")
            if it.get("crate_id", crate_id) != crate_id or not sp or not name or not isinstance(inner, dict):
                continue
            kind = KINDS.get(next(iter(inner), ""))
            f = _rel(root, sp["filename"])
            if not f:
                continue
            files.add(f)
            if kind is None:                            # an impl, a use: no item of its own
                continue
            (l1, c1), (l2, c2) = sp["begin"], sp["end"]
            items.append({"name": name, "kind": kind, "parent": parent.get(iid, ""), "file": f,
                          "line": int(l1), "col": int(c1), "end_line": int(l2), "end_col": int(c2)})
            up = index.get(holder.get(iid, ""), {}).get("span")
            if kind == "module" and up and (pf := _rel(root, up["filename"])) and pf != f:
                # `mod x;` in pf: rustdoc's span is x's own file; the file that declares it defines it too (no text
                # of its own there: no body, no lines)
                items.append({"name": name, "kind": kind, "parent": "", "file": pf, "line": 1, "col": 1,
                              "end_line": 1, "end_col": 1, "child": f})
    return {"files": sorted(files), "items": items}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: rustdoc.py OUT  (the folder cargo doc wrote its JSON into, under doc/)")
    print(json.dumps(table(Path(sys.argv[1]), Path.cwd().resolve())))
