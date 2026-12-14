"""What is wrong with the tables of a profile: a language's [source] (side_problems) and a target's [target]
(target_problems), with its `layout`, `generator` and `out_faces` tables.

Each function gives a list of problems, each led by its field's name, and stops nothing itself. A run loads a
profile leniently: a field with a problem is read as empty, with a note (tak/profiles/pairs.py `_lenient`).
`tak verify target` and the check of a drafted profile are strict about the same list (pairs.target_of,
tak/phases/analyze/drafts.py). The tables of keys here (LAYOUT_KEYS, FACE_KEYS, GENERATOR_KEYS) are also where each key
is said.
"""

from __future__ import annotations

import re
import string
from pathlib import Path

from tak.core import lexical
from tak.core.util import TakError, rx_error
from tak.profiles import cards, readernames

LAYOUT_KEYS = {    # key -> (required, what it is)
    "export_dir": (True, "folder of the crate that holds the export layer (src/ffi)"),
    "file": (True, "the file tak writes in export_dir"),
    "comment": (True, "line comment opener of the file"),
    "header": (False, "lines after the comment, as written"),
    "field": (True, "assert on a field: {path} {field} {offset} {type} {name}"),
    "size": (True, "assert on a size: {path} {size} {type}"),
    "align": (True, "assert on an alignment: {path} {align} {type}"),
    "enum_size": (True, "assert on an enum's size: {path} {size} {type}"),
    "enumerator": (True, "assert on an enumerator: {prefix} {ident} {value} {type} {name}"),
    "brief": (True, "what the planner tells the agent about the types in the layer: {dir} {file}"),
    "path_prefix": (False, "first part of a type's path from the file (super)"),
    "path_sep": (True, "joins the parts of a path (::)"),
    "path_skip": (False, "file names that add no part to the path (mod)"),
    "mod_files": (True, "files, relative to export_dir, that declare the layout file as a module"),
    "mod_decl": (True, "the line that declares it"),
    "mod_regex": (True, "finds that declaration"),
    "raw_ident": (False, "a reserved word as a name: {name}"),
    "reserved": (False, "reserved words"),
    "raw_never": (False, "names raw_ident cannot quote"),
}


LAYOUT_LISTS = ("header", "path_skip", "mod_files", "reserved", "raw_never")


def _rx(bad: list, label: str, rx, fill: dict | None = None) -> None:
    """One regex field: a string that (after its {placeholders} are filled) compiles."""
    if not isinstance(rx, str):
        bad.append(f"{label} must be a string (a regex)")
        return
    try:
        re.compile(rx.format(**fill) if fill is not None else rx)
    except (re.error, KeyError, IndexError, ValueError) as e:
        bad.append(f"{label} {rx!r} is not a regex{' with placeholders ' + ', '.join('{' + k + '}' for k in fill) if fill else ''}: {e}")


def _rx_all(bad: list, label: str, v, fill: dict | None = None) -> None:
    if isinstance(v, dict):
        for k, x in v.items():
            _rx(bad, f"{label}.{k}", x, fill)
    elif isinstance(v, list):
        for i, x in enumerate(v):
            _rx(bad, f"{label}[{i}]", x, fill)
    elif v:
        _rx(bad, label, v, fill)


SIDE_REGEXES = ("import_local", "write_call", "stdlib_regex", "package_regex", "setup_error", "mangled_regex")


def dep_table_problems(side) -> list[str]:
    """The word lists the dependency scan reads from a profile are lists of words (a dot name is never read, so it
    is not worth listing in skip_dirs)."""
    bad: list[str] = []
    for k in ("skip_dirs", "dev_words"):
        v = getattr(side, k, [])
        if not (isinstance(v, list) and all(isinstance(x, str) and x for x in v)):
            bad.append(f"{k} is a list of words")
    if any(isinstance(x, str) and x.startswith(".") for x in side.skip_dirs if isinstance(side.skip_dirs, list)):
        bad.append("skip_dirs: a folder with a dot name is never read, leave it out")
    a = side.import_aliases
    if not (isinstance(a, dict) and all(isinstance(k, str) and k and isinstance(v, str) and v for k, v in a.items())):
        bad.append("import_aliases is {import name = package name}")
    return bad


def names_root_problems(specs) -> list[str]:
    """An entry's `root` of local_names_from is a path beside its manifest: relative, and not above it."""
    bad = []
    for i, d in enumerate(specs if isinstance(specs, list) else []):
        r = d.get("root") if isinstance(d, dict) else None
        if r is not None and not (isinstance(r, str) and r and not r.startswith("/") and ".." not in r.split("/")):
            bad.append(f"local_names_from[{i}].root is the folder (or file) beside the manifest that the name stands "
                       'for, as a path from the manifest\'s folder ("." for that folder): leave it out when the '
                       "name stands for none")
    return bad


# The regexes of a language's [source], each ONE string that compiles. Four parts, so the loader's notes keep their
# order (side_problems) and the draft's own check says the same sentences (regex_problems, tak/phases/analyze/drafts.py).
# A list or a table in such a field was once taken as "several regexes" and passed when each compiled: the loader
# kept the list, and the first step of a run that compiled the field stopped tak with TypeError.
def _field_regexes(side) -> list[str]:
    bad: list[str] = []
    for k in SIDE_REGEXES:
        if v := getattr(side, k, ""):
            _rx(bad, k, v)
    return bad


def _entry_regexes(side, name: str, keys: tuple[str, ...]) -> list[str]:
    bad: list[str] = []
    specs = getattr(side, name, [])
    for i, d in enumerate(specs if isinstance(specs, list) else []):
        for k in keys:
            if isinstance(d, dict) and d.get(k):
                _rx(bad, f"{name}[{i}].{k}", d[k])
    return bad


def _late_regexes(side) -> list[str]:
    """The two compiled where a run uses them (the entry points of the acceptance brief, the listing of the source
    tests): checked like the others, so a broken one is an empty field and a note, not an error in the middle of a
    run."""
    bad = _entry_regexes(side, "entry_hints", ("regex",))
    if isinstance(side.test_list, dict) and side.test_list.get("only"):
        _rx(bad, "test_list.only", side.test_list["only"])
    return bad


def regex_problems(side) -> list[str]:
    """Every regex of a language's [source] that is no string or does not compile, one sentence each."""
    return [*_field_regexes(side), *_entry_regexes(side, "local_names_from", ("regex",)),
            *_entry_regexes(side, "manifest_deps", ("regex", "block")), *_late_regexes(side)]


def side_problems(side) -> list[str]:
    """What the loader leaves out of a language profile, with a note: its regexes (regex_problems, here in the
    order of its fields), its tables and lists of another shape."""
    bad: list[str] = []
    if side.lexical:
        bad += lexical.problems(side.lexical)
    bad += _field_regexes(side)
    bad += dep_table_problems(side)
    if side.in_faces:
        bad += faces_problems(side.in_faces, None, "in_faces")
    bad += _entry_regexes(side, "local_names_from", ("regex",))
    bad += names_root_problems(side.local_names_from)
    bad += _entry_regexes(side, "manifest_deps", ("regex", "block"))
    bad += _late_regexes(side)
    for k in ("import_roots", "build_files"):
        v = getattr(side, k, [])
        if not (isinstance(v, list) and all(isinstance(x, str) and x for x in v)):
            bad.append(f"{k} is a list of paths")
    if not (isinstance(side.import_self, list) and all(isinstance(x, str) and x for x in side.import_self)):
        bad.append("import_self is a list of names")
    return bad


FACE_KEYS = {
    "way": (True, ("the word the boundary-designer writes in `way` for it; a card's name (profiles/boundaries/<way>) "
                   "when the card's checks apply to it (c-abi, binding)")),
    "summary": (True, "how code of another language reaches this one that way, one sentence (the briefs)"),
    "build_types": (False, "the library types the module's package builds, a list (Rust: rlib, staticlib)"),
    "unsafe_allowed_in": (False, ("globs, relative to the module's package, where the layer may use what the "
                                  "target forbids (`forbidden`)")),
    "facade_dir": (False, "the package's folder of facade headers, each at the old header's path under it"),
    "artifact": (False, "the file the callers load or link, relative to the build dir, with {package}"),
    "crates": (False, "packages the layer may use besides the dependency lock, a list"),
    "std_only": (False, "how the layer works in a run that allows no package; empty: it cannot"),
    "link_libs": (False, "the system libraries the library needs on the link line (words, as the C compiler takes them)"),
    "library_fix": (False, "how a shared library is built from the static one (the deliverer's brief)"),
    "library_hide": (False, ("how the target keeps a name out of a library's exports, one phrase (the check's "
                             "message when a delivered library exports more names than the old one)")),
    "library_imports_runtime": (False, "names (globs) the target's runtime takes from the C library"),
    "library_imports_groups": (False, "{what it does: [globs]}: names no reason lets into a delivered library"),
    "build_cmd": (False, "the command that builds the artifact, with {package}"),
    "rules": (False, ("a file of this target's folder: the target's rules for the layer (it stands in for the "
                      "card's generic rules file in the briefs)")),
    "hybrid": (False, "a file of this target's folder: how the old build links the artifact (the mixed build's brief)"),
    "drop_hint": (False, ("what else a dropped layer with facade headers leaves in the package's build script and "
                          "manifest, one sentence (the final wire brief)")),
}


FACE_LISTS = ("build_types", "unsafe_allowed_in", "crates", "library_imports_runtime")


IN_FACE_KEYS = ("way", "summary")


def face_problems(f: object, tdir: Path | None = None, where: str = "out_faces") -> list[str]:
    """What is wrong with one out face of a target: a key that is not one, a value of the wrong kind, a file it
    names that the target's folder lacks."""
    if not isinstance(f, dict):
        return [f"{where} is a table {{way, summary, ...}}"]
    bad = [f"{where}.{k} is not a key (one of {', '.join(FACE_KEYS)})" for k in f if k not in FACE_KEYS]
    for k in FACE_LISTS:
        if k in f and not (isinstance(f[k], list) and all(isinstance(x, str) and x for x in f[k])):
            bad.append(f"{where}.{k} is a list of strings")
    for k in FACE_KEYS:
        if k not in FACE_LISTS and k != "library_imports_groups" and k in f and not isinstance(f[k], str):
            bad.append(f"{where}.{k} is a string")
    bad += [f"{where}.{k} is needed ({why})" for k, (need, why) in FACE_KEYS.items() if need and not f.get(k)]
    g = f.get("library_imports_groups", {})
    if not isinstance(g, dict) or not all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in g.values()):
        bad.append(f"{where}.library_imports_groups is {{what it does: [globs]}}")
    for k in ("rules", "hybrid"):
        if tdir and isinstance(f.get(k), str) and f[k] and (not (tdir / f[k]).is_file() or "/" in f[k]):
            bad.append(f"{where}.{k} '{f[k]}' is no file of {tdir}")
    return bad


def faces_problems(faces: object, tdir: Path | None, key: str) -> list[str]:
    """The faces of one profile (out_faces of a target.toml, in_faces of a lang.toml): a list of tables, each
    `way` once."""
    if not isinstance(faces, list):
        return [f"{key} is a list of tables {{way, summary, ...}}"]
    bad, seen = [], set()
    for i, f in enumerate(faces):
        if key == "in_faces":
            if not isinstance(f, dict) or set(f) - set(IN_FACE_KEYS) or not all(
                    isinstance(f.get(k), str) and f.get(k) for k in IN_FACE_KEYS):
                bad.append(f"{key}[{i}] is {{way, summary}}, both words")
        else:
            bad += face_problems(f, tdir, f"{key}[{i}]")
        w = f.get("way") if isinstance(f, dict) else None
        if w and w in seen:
            bad.append(f"{key}[{i}].way '{w}' is there twice")
        seen.add(w)
    return bad


# [target.generator]: how a module's build of this target uses a code generator rewritten in the target (tak/units/gen.py).
GENERATOR_HOLES = ("unit", "gen_pkg", "out")


GENERATOR_KEYS = {
    "hook": (True, ("a verb phrase after \"a module's {unit}\": how its build calls the generator's library on the inputs and takes the "
                    "file it writes into the code; holes {unit} (the target's word for a package), {gen_pkg} (the "
                    "generator's package), {out} (the file it writes for one input)")),
    "hook_file": (False, "the build file of the module that holds that call, which the module lists in its files (empty: none)"),
}


def generator_problems(g: dict) -> list[str]:
    """What is wrong with a target's `generator` table: a key that is not one, a missing hook, a hole it does not have."""
    bad = [f"generator.{k} is not a key (one of {', '.join(GENERATOR_KEYS)})" for k in g if k not in GENERATOR_KEYS]
    for k, (need, _) in GENERATOR_KEYS.items():
        if k in g and not isinstance(g[k], str):
            bad.append(f"generator.{k} is a string")
        elif need and not g.get(k):
            bad.append(f"generator.{k} is needed")
    try:
        holes = {f for _, f, _, _ in string.Formatter().parse(g.get("hook", "")) if f is not None}
    except ValueError:
        holes = set()
        bad.append("generator.hook has a lone brace")
    if holes - set(GENERATOR_HOLES):
        bad.append(f"generator.hook has holes {sorted(holes - set(GENERATOR_HOLES))} (only {', '.join(GENERATOR_HOLES)})")
    return bad


def layout_problems(lay: dict) -> list[str]:
    """What is wrong with a target's `layout` table: unknown or missing keys, a template with a placeholder it does
    not have, a regex that does not compile."""
    bad = [f"layout.{k} is not a key (one of {', '.join(LAYOUT_KEYS)})" for k in lay if k not in LAYOUT_KEYS]
    bad += [f"layout.{k} is missing ({why})" for k, (req, why) in LAYOUT_KEYS.items() if req and not lay.get(k)]
    for k in LAYOUT_LISTS:
        if k in lay and not (isinstance(lay[k], list) and all(isinstance(x, str) for x in lay[k])):
            bad.append(f"layout.{k} is a list of strings")
    if isinstance(lay.get("brief"), str):
        try:
            lay["brief"].format(dir="x", file="x")
        except (KeyError, IndexError, ValueError) as e:
            bad.append(f"layout.brief uses a placeholder it does not have ({e}); it has {{dir}} and {{file}}")
    for k in ("field", "size", "align", "enum_size", "enumerator", "raw_ident"):
        if isinstance(lay.get(k), str):
            want = {"field": "path field offset type name", "size": "path size type", "align": "path align type",
                    "enum_size": "path size type", "enumerator": "prefix ident value type name",
                    "raw_ident": "name"}[k].split()
            try:
                lay[k].format(**{w: "x" for w in want})
            except (KeyError, IndexError, ValueError) as e:
                bad.append(f"layout.{k} uses a placeholder it does not have ({e}); it has {{{'}, {'.join(want)}}}")
    if lay.get("mod_regex") and (e := rx_error(lay["mod_regex"])):
        bad.append(f"layout.mod_regex does not compile: {e}")
    return bad


def target_problems(t, tf: Path) -> list[str]:
    """What is wrong with a target's fields, each problem led by its field's name."""
    bad = []
    build, test, lst = readernames.BUILD, readernames.TEST, readernames.LIST
    if t.diagnostics not in build and not t.diagnostics.startswith("cmd:"):
        bad.append(f"diagnostics '{t.diagnostics}' (one of {', '.join(build)}, cmd:<command>)")
    if t.test_parser and t.test_parser not in test and not t.test_parser.startswith("cmd:"):
        bad.append(f"test_parser '{t.test_parser}' (one of {', '.join(test)}, cmd:<command>, or empty)")
    lp = (t.test_list or {}).get("parser") if isinstance(t.test_list, dict) else None
    if (t.test_list or {}).get("cmd") and not (lp in lst or str(lp or "").startswith("cmd:")):
        bad.append(f"test_list.parser '{lp}' (one of {', '.join(lst)}, cmd:<command>)")
    if t.packages:
        pk, rd = t.packages, (t.packages.get("reader") if isinstance(t.packages, dict) else None) or "json"
        if not isinstance(pk, dict) or not (isinstance(pk.get("cmd"), str) and pk["cmd"].strip()) or not (
                rd in readernames.PACKAGE_READERS or isinstance(rd, dict) and isinstance(rd.get("cmd"), str)) or not isinstance(
                pk.get("files", []), list):
            bad.append(f"packages is {{cmd, reader (one of {', '.join(readernames.PACKAGE_READERS)}, or {{cmd}}), files: [..]}}")
    if t.diagnostics == "regex":
        try:
            groups = set(re.compile(t.diag_regex).groupindex) if t.diag_regex else set()
        except re.error as e:
            groups = set()
            bad.append(f"diag_regex does not compile: {e}")
        if not {"file", "line", "text"} <= groups:
            bad.append("diagnostics = regex needs a diag_regex with the groups (?P<file>), (?P<line>) and (?P<text>)")
    if t.diag_levels and (not isinstance(t.diag_levels, dict) or set(t.diag_levels) - {"error", "warning"} or not all(
            isinstance(v, list) and all(isinstance(x, str) and x for x in v) for v in t.diag_levels.values())):
        bad.append("diag_levels is {error = [words], warning = [words]}")
    if t.symbols and (not isinstance(t.symbols, dict) or not t.symbols.get("cmd")
                      or t.symbols.get("parser") not in readernames.SYMBOLS):
        bad.append(f"symbols is {{cmd, parser}} with parser one of {', '.join(readernames.SYMBOLS)}")
    for name in t.grammar_tools:
        try:
            cards.load_grammar_tool(name)
        except TakError as e:
            bad.append(f"grammar_tools: {e}")
    _rx_all(bad, "crate_use_regex", t.crate_use_regex, {"crate": "x"})
    for k in ("forbidden", "forbidden_raw", "red_flags"):
        _rx_all(bad, k, getattr(t, k))
    if t.test_path:
        _rx_all(bad, "test_path[0]", t.test_path[:1])
    if t.layout:
        bad += layout_problems(t.layout)
    if t.out_faces:
        bad += faces_problems(t.out_faces, tf.parent, "out_faces")
    if t.generator:
        bad += generator_problems(t.generator)
    elif t.gen_out_ext:
        bad.append("gen_out_ext needs a [target.generator] table: how a module's build uses the generator")
    if t.manifest_names and not t.manifest:
        bad.append("manifest_names needs a manifest")
    if t.test_path and len(t.test_path) != 2:
        bad.append("test_path is [regex, replacement]")
    if t.lexical:
        bad += lexical.problems(t.lexical)
    return bad
