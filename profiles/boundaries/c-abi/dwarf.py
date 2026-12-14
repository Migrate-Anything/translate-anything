"""Reads llvm-dwarfdump's text for tak, through the reader contract (tak/run/recipe.py run_reader: the tool's stdout
on stdin, one JSON object printed). The c-abi card names it beside each dump command (layout_reader, probe_reader,
object_info_reader).

  dwarf.py layout     `llvm-dwarfdump --debug-info --show-children OBJ` (the card's layout_dump) ->
                      {"debug_info", "format", "aligned", "types": [{"kind", "name", "tag", "size", "header", "line",
                      "align"?, "packed"?, "fields"?: [{"name", "offset", "size", "trailing"?}], "enumerators"?,
                      "trailing_array"?, "warnings": [{"type", "field"?, "why"}]}], "vars": {name: type name}}:
                      the complete named structs, unions and enums at the top of a compile unit (a struct's named
                      fields, through anonymous structs a named field holds; bitfields, anonymous members and the
                      names in TAK_NEVER left out with a warning) and the external global variables of a struct or
                      union type. TAK_PROBE (JSON, tak/boundary/probe.py's answers {"format", "align"}) gives the
                      alignment of the basic types, used only for an object of the probe's own file format.
  dwarf.py probe      the same dump of the card's probe.c -> {"format", "align": {"by_name": {DWARF name: n},
                      "by_kind": {"<encoding>/<size>" | "pointer/<size>" | "enum/<size>": n}}}: the start of `x` in each
                      struct tak_align_*; a key two types answer differently is left out.
  dwarf.py sources    `llvm-dwarfdump --debug-info -r 0 --debug-line OBJ` (the card's object_info), run in the build
                      copy's root -> {"source", "files"}: the file the compile unit names and every file its line
                      tables name, relative to that root (files outside it left out); {} when none.

"""
import json
import os
import posixpath
import re
import sys
from pathlib import Path

AGGREGATES = ("DW_TAG_structure_type", "DW_TAG_union_type")
QUALIFIERS = ("DW_TAG_typedef", "DW_TAG_const_type", "DW_TAG_volatile_type", "DW_TAG_restrict_type",
              "DW_TAG_atomic_type")
KIND = {"DW_TAG_structure_type": "struct", "DW_TAG_union_type": "union", "DW_TAG_enumeration_type": "enum"}
STRUCT = "tak_align_"                           # the probe's structs (probe.c)
FORMAT = re.compile(r"^\S.*:\s+file format (\S+)", re.MULTILINE)

_DIE = re.compile(r"^0x([0-9a-fA-F]+):( +)(DW_TAG_\w+|NULL)")
_ATTR = re.compile(r"^\s+(DW_AT_\w+)\s+\((.*)\)\s*$")
_REF = re.compile(r"^0x([0-9a-fA-F]+)(?: \"|$)")


def file_format(text: str) -> str:
    """The object file format llvm-dwarfdump names on its first line ("elf64-x86-64"); "" when none."""
    m = FORMAT.search(text)
    return m.group(1) if m else ""


def _value(v: str):
    if v.startswith('"') and v.endswith('"'):
        return v[1:-1]
    if m := _REF.match(v):
        return ("ref", int(m.group(1), 16)) if " " in v else int(m.group(1), 16)
    if v in ("true", "false"):
        return v == "true"
    tok = v.split()[-1] if v.split() else v
    try:
        return int(tok, 0)
    except ValueError:
        return v


def _dies(text: str) -> dict[int, dict]:
    """Every DIE of the dump: {offset: {"tag", "at": {DW_AT_x: value}, "kids": [offsets], "parent"}}."""
    dies: dict[int, dict] = {}
    stack: list[tuple[int, int]] = []           # (depth, offset)
    cur = None
    for line in text.splitlines():
        if m := _DIE.match(line):
            depth = len(m.group(2))
            while stack and stack[-1][0] >= depth:
                stack.pop()
            if m.group(3) == "NULL":
                cur = None
                continue
            off = int(m.group(1), 16)
            parent = stack[-1][1] if stack else None
            cur = dies[off] = {"tag": m.group(3), "at": {}, "kids": [], "parent": parent}
            if parent is not None:
                dies[parent]["kids"].append(off)
            stack.append((depth, off))
        elif cur is not None and (a := _ATTR.match(line)):
            val = _value(a.group(2))
            cur["at"][a.group(1)] = val[1] if isinstance(val, tuple) else val
    return dies


def kinds(u, off: int) -> list[tuple[str, str]]:
    """The keys a type is known by: ("by_name", DWARF name) for a basic type, ("by_kind", "<encoding>/<size>"),
    ("by_kind", "pointer/<size>"), ("by_kind", "enum/<size>"). [] for any other type."""
    off = u.strip(off)
    if off not in u.d:
        return []
    x = u.d[off]
    at = x["at"]
    size = at.get("DW_AT_byte_size")
    if not isinstance(size, int):
        return []
    if x["tag"] == "DW_TAG_base_type":
        out = [("by_kind", f"{at.get('DW_AT_encoding', '')}/{size}")]
        return out + ([("by_name", at["DW_AT_name"])] if at.get("DW_AT_name") else [])
    if x["tag"] in ("DW_TAG_pointer_type", "DW_TAG_reference_type", "DW_TAG_rvalue_reference_type",
                    "DW_TAG_ptr_to_member_type"):
        return [("by_kind", f"pointer/{size}")]
    if x["tag"] == "DW_TAG_enumeration_type":
        return [("by_kind", f"enum/{size}")]
    return []


class Unit:
    """The types of one object's dump. `aligns`: the C compiler's answers for the basic types (the probe's
    "align"); None: no alignment is known."""

    def __init__(self, text: str, aligns: dict | None = None, never: frozenset = frozenset()):
        self.never = never                          # field names the target cannot write (even quoted): not checked
        self.d = _dies(text)
        self.aligns = aligns
        self.has_debug_info = any(x["tag"] == "DW_TAG_compile_unit" for x in self.d.values())
        self.typedefs: dict[int, list[str]] = {}
        for x in self.d.values():
            if x["tag"] == "DW_TAG_typedef" and isinstance(t := x["at"].get("DW_AT_type"), int) and t in self.d:
                self.typedefs.setdefault(self.strip(t), []).append(x["at"].get("DW_AT_name", ""))

    def strip(self, off: int) -> int:
        """Through typedefs and qualifiers to the type itself."""
        seen = set()
        while off in self.d and self.d[off]["tag"] in QUALIFIERS and off not in seen:
            seen.add(off)
            t = self.d[off]["at"].get("DW_AT_type")
            if not isinstance(t, int):
                break
            off = t
        return off

    def name(self, off: int) -> str:
        """The name C code uses: the typedef's (`zval`), else the tag (`cJSON`); "" for an anonymous type."""
        x = self.d[off]
        tds = [n for n in self.typedefs.get(off, []) if n]
        return tds[0] if tds else x["at"].get("DW_AT_name", "")

    def size(self, off: int) -> int:
        if off not in self.d:
            return 0
        x = self.d[off]
        if isinstance(x["at"].get("DW_AT_byte_size"), int):
            return x["at"]["DW_AT_byte_size"]
        if x["tag"] in QUALIFIERS:
            return self.size(self.strip(off))
        if x["tag"] == "DW_TAG_array_type":
            return self.size(x["at"].get("DW_AT_type", -1)) * self.count(off)
        return 0

    def count(self, off: int) -> int:
        """An array's elements, every dimension (0 for `char data[]`)."""
        n = 1
        for k in self.d[off]["kids"]:
            at = self.d[k]["at"]
            if isinstance(at.get("DW_AT_count"), int):
                n *= at["DW_AT_count"]
            elif isinstance(at.get("DW_AT_upper_bound"), int):
                n *= at["DW_AT_upper_bound"] + 1
            else:
                return 0
        return n

    def align(self, off: int) -> int | None:
        """A type's alignment in a struct, None when not known: an explicit one (`_Alignas`, DW_AT_alignment), an
        array's element's, a struct's largest member's, else the C compiler's answer for a basic type, a pointer or
        an enum (the probe)."""
        off = self.strip(off)
        if off not in self.d:
            return None
        x = self.d[off]
        if isinstance(x["at"].get("DW_AT_alignment"), int):
            return x["at"]["DW_AT_alignment"]
        if x["tag"] == "DW_TAG_array_type":
            return self.align(x["at"].get("DW_AT_type", -1))
        if x["tag"] in AGGREGATES:
            if self.packed(off):
                return 1
            got = [self.align(m["at"].get("DW_AT_type", -1)) for m in self.members(off)]
            return None if None in got else max(got or [1])
        if self.aligns is None:
            return None
        if x["tag"] == "DW_TAG_enumeration_type" and isinstance(t := x["at"].get("DW_AT_type"), int) and t in self.d:
            return self.align(t)
        keys = kinds(self, off)                  # by its DWARF name first, then by its kind
        return next((self.aligns.get(table, {})[k] for want in ("by_name", "by_kind") for table, k in keys
                     if table == want and k in self.aligns.get(table, {})), None)

    def unknown(self, off: int, seen: set | None = None) -> list[str]:
        """The types of a struct's members (nested too) whose alignment is not known."""
        seen = set() if seen is None else seen
        out = []
        for m in self.members(off):
            t = self.strip(m["at"].get("DW_AT_type", -1))
            if t in seen:
                continue
            seen.add(t)
            while t in self.d and self.d[t]["tag"] == "DW_TAG_array_type":
                t = self.strip(self.d[t]["at"].get("DW_AT_type", -1))
            if t in self.d and self.d[t]["tag"] in AGGREGATES:
                out += self.unknown(t, seen)
            elif self.align(t) is None:
                out.append(self.d[t]["at"].get("DW_AT_name") or self.d[t]["tag"] if t in self.d else "?")
        return out

    def members(self, off: int) -> list[dict]:
        return [self.d[k] for k in self.d[off]["kids"] if self.d[k]["tag"] == "DW_TAG_member"]

    def packed(self, off: int) -> bool:
        """A member off its natural alignment, or a size that is no multiple of it: `__attribute__((packed))`."""
        aligns = []
        for m in self.members(off):
            if "DW_AT_bit_size" in m["at"]:
                continue
            a = self.align(m["at"].get("DW_AT_type", -1))
            if a is None:                        # not known: it tells nothing
                continue
            aligns.append(a)
            if m["at"].get("DW_AT_data_member_location", 0) % a:
                return True
        return bool(aligns) and self.size(off) % max(aligns) != 0

    def fields(self, off: int, tname: str, prefix: str = "", base: int = 0, warns: list | None = None,
               top: bool = True) -> list[dict]:
        """Named fields with their offsets; an anonymous struct or union a named field holds is walked into
        (`u1.v.type`: a check reads nested fields), bitfields and anonymous members are left out (warned)."""
        warns = [] if warns is None else warns
        out = []
        ms = self.members(off)
        for i, m in enumerate(ms):
            at = m["at"]
            t = at.get("DW_AT_type", -1)
            o = base + (at.get("DW_AT_data_member_location", 0) if isinstance(at.get("DW_AT_data_member_location"),
                                                                              int) else 0)
            nm = at.get("DW_AT_name", "")
            inner = self.strip(t) if isinstance(t, int) else -1
            anon_inner = (t == inner and inner in self.d and self.d[inner]["tag"] in AGGREGATES
                          and not self.name(inner))
            if not nm:
                kids = [x["at"].get("DW_AT_name", "?") for x in self.members(inner)] if inner in self.d else []
                warns.append({"type": tname, "field": f"{prefix}<anonymous at byte {o}>",
                              "why": f"anonymous member: the target's check names each field, so {kids[:6]} "
                                     "are not checked"})
                continue
            if "DW_AT_bit_size" in at:
                warns.append({"type": tname, "field": prefix + nm, "why": "bitfield: the target has none, not checked "
                                                                           "(the struct's size still is)"})
                continue
            if nm in self.never:
                warns.append({"type": tname, "field": prefix + nm, "why": "a name the target cannot use even quoted"})
                continue
            out.append({"name": prefix + nm, "offset": o, "size": self.size(t)})
            if anon_inner:
                out += self.fields(inner, tname, f"{prefix}{nm}.", o, warns, top=False)
            if top and i == len(ms) - 1 and self.d.get(inner, {}).get("tag") == "DW_TAG_array_type" \
                    and self.count(inner) <= 1:
                warns.append({"type": tname, "field": nm, "why": "array at the end of the struct (C allocates "
                                                                 "more): its offset is checked, the size is not"})
                out[-1]["trailing"] = True
        return out

    def types(self, comp_dirs: dict[int, str]) -> list[dict]:
        """Complete named structs, unions and enums at the top of a compile unit."""
        out = []
        for off, x in self.d.items():
            if x["tag"] not in KIND or x["at"].get("DW_AT_declaration") or x["parent"] is None \
                    or self.d[x["parent"]]["tag"] != "DW_TAG_compile_unit":
                continue
            name = self.name(off)
            hdr = x["at"].get("DW_AT_decl_file")
            if not name or not isinstance(hdr, str):
                continue
            if not os.path.isabs(hdr):
                hdr = os.path.join(comp_dirs.get(x["parent"], ""), hdr)
            t = {"kind": KIND[x["tag"]], "name": name, "tag": x["at"].get("DW_AT_name", ""),
                 "size": self.size(off), "header": os.path.normpath(hdr), "line": x["at"].get("DW_AT_decl_line", 0)}
            warns: list[dict] = []
            if x["tag"] == "DW_TAG_enumeration_type":
                t["enumerators"] = {self.d[k]["at"].get("DW_AT_name", ""): self.d[k]["at"].get("DW_AT_const_value")
                                    for k in x["kids"] if self.d[k]["tag"] == "DW_TAG_enumerator"}
            else:
                t["fields"] = self.fields(off, name, warns=warns)
                if self.packed(off):
                    t["packed"] = True
                    warns.append({"type": name, "why": "packed struct: its alignment is not checked"})
                elif (a := self.align(off)) is not None:
                    t["align"] = a
                elif self.aligns is not None:            # (with no answers at all, layouts.json says why once)
                    warns.append({"type": name, "why": "alignment not checked: the C compiler's probe has no answer "
                                  f"for {', '.join(sorted(set(self.unknown(off)))[:4]) or 'a member'}"})
                if any(f.get("trailing") for f in t["fields"]):
                    t["trailing_array"] = True
            t["warnings"] = warns
            out.append(t)
        return out

    def vars(self) -> dict[str, str]:
        """Global variables this object defines whose type is a struct or union: {name: type name}."""
        out = {}
        for x in self.d.values():
            if x["tag"] != "DW_TAG_variable" or "DW_AT_location" not in x["at"] \
                    or x["parent"] is None or self.d[x["parent"]]["tag"] != "DW_TAG_compile_unit":
                continue
            spec = x["at"].get("DW_AT_specification")       # gcc: the definition points at the extern declaration
            at = {**(self.d[spec]["at"] if isinstance(spec, int) and spec in self.d else {}), **x["at"]}
            if not at.get("DW_AT_external"):
                continue
            t = self.strip(at.get("DW_AT_type", -1))
            if t in self.d and self.d[t]["tag"] in AGGREGATES:
                out[at.get("DW_AT_name", "")] = self.name(t)
        return out


def layout(text: str, probe: dict, never: frozenset) -> dict:
    fmt = file_format(text)
    use = bool(probe and probe.get("align") and fmt and fmt == probe.get("format"))
    u = Unit(text, probe["align"] if use else None, never)
    comp = {o: x["at"].get("DW_AT_comp_dir", "") for o, x in u.d.items() if x["tag"] == "DW_TAG_compile_unit"}
    return {"debug_info": u.has_debug_info, "format": fmt, "aligned": use, "types": u.types(comp), "vars": u.vars()}


def probe(text: str) -> dict:
    u = Unit(text)
    seen: dict[str, dict[str, set]] = {"by_name": {}, "by_kind": {}}
    for off, x in u.d.items():
        if x["tag"] != "DW_TAG_structure_type" or not str(x["at"].get("DW_AT_name", "")).startswith(STRUCT):
            continue
        m = next((m for m in u.members(off) if m["at"].get("DW_AT_name") == "x"), None)
        if m is None or not isinstance(m["at"].get("DW_AT_data_member_location"), int):
            continue
        a = m["at"]["DW_AT_data_member_location"]
        for table, k in kinds(u, m["at"].get("DW_AT_type", -1)):
            seen[table].setdefault(k, set()).add(a)
    return {"format": file_format(text),
            "align": {t: {k: next(iter(v)) for k, v in sorted(ks.items()) if len(v) == 1} for t, ks in seen.items()}}


_CU_DIE = re.compile(r"^0x[0-9a-f]+:\s+(DW_TAG_\w+)")
_CU_AT = re.compile(r'^\s+(DW_AT_name|DW_AT_comp_dir)\s+\((?:.*?= )?"(.*)"\)\s*$')
_DIRS = re.compile(r'^include_directories\[\s*(\d+)\]\s*=\s*(?:.*?= )?"(.*)"\s*$')
_FILE = re.compile(r"^file_names\[\s*(\d+)\]:")
_FNAME = re.compile(r'^\s+name:\s*(?:.*?= )?"(.*)"\s*$')
_FDIR = re.compile(r"^\s+dir_index:\s*(\d+)")


def sources(text: str, root: Path) -> dict:
    """A relative name is under its compile unit's folder (DW_AT_comp_dir); DWARF 4 counts the line table's folders
    from 1 (0: the compile unit's), DWARF 5 lists folder 0 itself."""
    cu: dict[str, str] = {}
    tag = ""
    tables: list[tuple[dict[int, str], list[tuple[str, int]]]] = []
    fname = None
    for line in text.splitlines():
        if m := _CU_DIE.match(line):
            tag = m.group(1)
        elif line.startswith("debug_line["):
            tables.append(({}, []))
            tag = ""
        elif tag in ("DW_TAG_compile_unit", "DW_TAG_skeleton_unit") and (m := _CU_AT.match(line)):
            cu.setdefault(m.group(1), m.group(2))
        elif tables and (m := _DIRS.match(line)):
            tables[-1][0][int(m.group(1))] = m.group(2)
        elif tables and _FILE.match(line):
            fname = None
        elif tables and (m := _FNAME.match(line)):
            fname = m.group(1)
        elif tables and fname is not None and (m := _FDIR.match(line)):
            tables[-1][1].append((fname, int(m.group(1))))
            fname = None
    comp = cu.get("DW_AT_comp_dir", "")
    base = os.path.realpath(root)

    def rel(*parts: str) -> str:
        p = os.path.normpath(os.path.join(comp, *parts))
        r = os.path.relpath(os.path.realpath(p) if os.path.isabs(p) else p, base)
        return "" if r.startswith("..") or os.path.isabs(r) else r.replace(os.sep, "/")
    src = rel(cu["DW_AT_name"]) if cu.get("DW_AT_name") and comp else ""
    files = {rel(dirs.get(i, ""), n) for dirs, fs in tables for n, i in fs}
    files.discard("")
    if src and not (Path(base) / src).is_file():     # an assembler names its file with no folder (asm/x.S is
        same = [f for f in files if posixpath.basename(f) == posixpath.basename(src) and (Path(base) / f).is_file()]
        src = same[0] if len(same) == 1 else ""      # `x.S`): the line table's file of that name
    if src:
        files.add(src)
    return {"source": src, "files": sorted(files)} if src or files else {}


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) == 2 else ""
    text = sys.stdin.read()
    if mode == "layout":
        out = layout(text, json.loads(os.environ.get("TAK_PROBE") or "{}"),
                     frozenset(json.loads(os.environ.get("TAK_NEVER") or "[]")))
    elif mode == "probe":
        out = probe(text)
    elif mode == "sources":
        out = sources(text, Path.cwd())
    else:
        sys.exit("usage: dwarf.py layout | probe | sources  (llvm-dwarfdump's text on stdin)")
    print(json.dumps(out))
