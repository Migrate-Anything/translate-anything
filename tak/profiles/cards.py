"""The cards of the profiles: one small file a thing, each read by its own loader.

  boundaries/<kind>/boundary.toml   [boundary]: one kind of edge between modules (c-abi, ...): how callers still in
                                    the old language reach a module that is now in the target; RULES.md, hybrid.md.
                                    The target's half of it is the target's out face of the same way (the
                                    `out_faces` of its target.toml)
  builds/<name>/build.toml          [build]: one build system (cmake, make, ...), found by the files it leaves in a build
                                    folder: commands that read a build folder for mistakes of the delivery's build
                                    glue (tak/testing/deliver/install.py); RULES.md: how to write that glue
  grammars/<tool>/tool.toml         [tool]: one parser or lexer generator, on either side
  providers/<name>/provider.toml    [provider]: how a model's API fails, in the provider's words. The runner's own:
                                    always read from the kit, never from a run's copy (providers_dir)

A card is a hint like every profile (tak/profiles/pairs.py); the folder they are read from is the one in use
(tak/profiles/folder.py).
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from tak.core.util import TakError, rx_error
from tak.profiles import folder


def out_faces_of(raw: dict) -> list[dict]:
    """A target's out faces from its [target] table (`out_faces`)."""
    if not isinstance(raw, dict):
        return []
    return [f for f in (raw.get("out_faces") or []) if isinstance(f, dict) and f.get("way")]


def target_faces(target: str) -> list[dict]:
    """The out faces of a target in the profiles in use (none for a target the kit has no profile for, or a run
    with hints off: its copy keeps no face)."""
    tf = folder.target_toml(target) if target else None
    return out_faces_of(folder.read_toml(tf).get("target", {})) if tf and tf.is_file() else []


def target_face(target: str, way: str) -> dict:
    """The target's out face of this way ({} when it has none)."""
    return next((f for f in target_faces(target) if f.get("way") == way), {})


@dataclass
class Boundary:
    kind: str
    dir: Path
    summary: str = ""
    face_summary: str = ""           # the target's out face of this way: its summary (load_boundary with a target)
    target_dir: Path | None = None   # the target profile folder it was loaded for (its rules and hybrid files)
    export_rules: str = ""           # the target's rules/hybrid files for the layer, names in target_dir
    export_hybrid: str = ""
    link_libs: str = ""              # the system libraries the target's library needs when linked into C
    build_cmd: str = ""              # the command that builds the target's static library
    exports: bool = True             # false: the target has no out face of this way (see serves)
    build_types: list[str] = field(default_factory=list)
    unsafe_allowed_in: list[str] = field(default_factory=list)
    keep_globs: list[str] = field(default_factory=list)
    export_check: str = ""
    artifact: str = ""
    missing_symbol_regex: str | list = ""   # a build error naming a symbol the target must export: group 1 = the
                                     # name, or the groups cls and name (a member); one regex or a list
    facade_dir: str = ""             # the crate's folder of facade headers: each replaces the old header at the same
                                     # path in every build of the callers (tak/boundary/exportlayer.py sync_facades); empty: none
    crates: list[str] = field(default_factory=list)   # the crates its layer may use besides the dependency lock
    drop_hint: str = ""              # what a dropped layer with facade headers leaves in the build files (the target's)
    std_only: str = ""               # how the layer works with no crate (a std_only run); empty: the card has no
                                     # way, and the boundary-designer finds one (check boundary.std_only)
    caller_langs: list[str] = field(default_factory=list)   # languages whose code calls through it: a kept test
                                                              # suite in one of them needs the export layer too
    link_defined: str = ""           # names one object file of the old build defines ({obj}); with link_undefined:
    link_undefined: str = ""         # the names it needs: a module's link surface (tak/boundary/linksurface.py)
    object_globs: list[str] = field(default_factory=list)   # the old build's object files, by name (*.o): what
                                     # link_defined and layout_dump read; needed with link_defined
    object_side_dirs: list[str] = field(default_factory=list)   # folders a build puts objects in beside its
                                     # sources' folder (libtool's .libs): the object stands for the parent folder's
    depfiles: list[str] = field(default_factory=list)   # the compiler's dependency files of an object, each read in
                                     # make's syntax (`obj: src headers`): {obj} the object, {objdir} its folder,
                                     # {srcdir} that folder less a side dir, {stem} its name less the ending
    compile_db: list[str] = field(default_factory=list)   # globs from a build copy's root of the build's compilation
                                     # database (compile_commands.json's form: [{directory, file, output}])
    debug_hint: str = ""             # how an old build keeps the debug info layout_dump reads (a flag of its build
                                     # systems), in the briefs and messages that ask for it
    debug_flags: str = ""            # the compiler flags that put that debug info in an object tak compiles itself
                                     # (the probe, through snippet_compile's {flags}): `-g` for cc
    layout_dump: str = ""            # an object file's debug info as text ({obj}): the struct layouts C code reads
                                     # (tak/boundary/layout.py); empty: no layout check
    layout_reader: str = ""          # cmd:<a script> reading layout_dump's text (tak/boundary/layout.py read: the
                                     # types and variables as JSON); {dir}: this card's folder
    probe_reader: str = ""           # cmd:<a script> reading the probe's dump: {"format", "align"} (probe.py)
    object_info_reader: str = ""     # cmd:<a script> reading object_info's text in a build copy's root: {"source",
                                     # "files"} (tak/boundary/linksurface.py)
    probe: str = ""                  # a C file of this profile's folder compiled once a run (snippet_compile, debug_flags) and
                                     # read with layout_dump and link_defined: the alignment of each basic type in a
                                     # struct and the platform's symbol prefix (tak/boundary/probe.py); empty: the
                                     # layouts get no alignment check and names no prefix is taken off
    object_info: str = ""            # an object file's compile unit and line table as text ({obj}; llvm-dwarfdump's
                                     # form): the source file it was built from and the files it included, as the
                                     # compiler saw them (tak/boundary/linksurface.py); empty: the old pairing rules
    linkages: list[str] = field(default_factory=list)   # the linkages of the names it carries (tak/boundary/linkage.py;
                                     # a language's Side.linkage): c-abi `c` only; empty: any
    snippet_build: str = ""          # an acceptance snippet in a caller language, built unchanged against the target's
                                     # export layer ({file}, {flags}: the case's target_flags, {tmp}: its run dir) ...
    snippet_run: str = ""            # ... and run ({tmp}); empty: the snippet's target side is written in the
                                     # target language (tak/testing/acceptance/base.py api_boundary)
    snippet_compile: str = ""        # the same snippet compiled, not linked, run in {tmp} ({file}, {flags}: the case's
                                     # own, which may name more source files) ...
    snippet_object: str = ""         # ... and its object ({tmp}, {stem}): its link_undefined are the names it calls
                                     # (tak/testing/acceptance/calls.py); either empty: the calls are not counted
    snippet_sanitize: str = ""       # flags added to {flags} to run such a snippet once more under a memory checker,
                                     # on the old library and on the target (tak/testing/acceptance/run.py); empty:
                                     # no memory check
    sanitize_report: str = ""        # a line of the run's stderr that starts a memory checker's report (a regex)
    thread_start: str = ""           # code that starts a thread (a regex): a case marked "threads" really does
    library_globs: list[str] = field(default_factory=list)   # file names of the shared libraries a build installs
                                     # for other programs to link (`lib*.so*`; symlinks left out) ...
    library_exports: str = ""        # ... and the names one of them exports ({artifact}): the old library's public
                                     # API, which the delivered one keeps exactly (tak/boundary/publicapi.py,
                                     # tak/testing/deliver/libraries.py); empty: not read
    library_needs: str = ""          # the libraries one needs at run time ({artifact}), one a line: the delivered
                                     # one needs no library the old one did not; empty: not read
    library_imports: str = ""        # the names one takes from other libraries ({artifact}): the delivered one takes
                                     # none the old one does not, except ...
    library_imports_runtime: list[str] = field(default_factory=list)   # ... the target's runtime's (globs), or one
                                     # the deliverer gives a reason for (tak/testing/deliver/libraries.py
                                     # imports_problems) ...
    library_imports_groups: dict[str, list[str]] = field(default_factory=dict)   # ... unless it is in a group here
                                     # ({what it does: [globs]}) the old one takes no name of: no reason lets it in
    library_always: list[str] = field(default_factory=list)   # names of libraries every process has (the loader):
                                     # needing one more of these is no problem
    library_load: str = ""           # loads one as a program with only the C library would ({artifact}, {tmp}: a
                                     # scratch dir, {dir}: this profile's dir): exit 0, or the error; the delivered
                                     # one loads where the old one does; empty: not checked
    library_fix: str = ""            # how the target builds a library that needs no more and loads (the check's
                                     # message and the deliverer's brief)
    library_hide: str = ""           # how the target hides a name from a library's exports (the check's message)
    base_library: str = ""           # what the library every program links is called (c-abi: the C library), in
                                     # the messages and briefs on what a delivered library takes or loads with

    @property
    def rules(self) -> Path:
        """The target's own rules for the layer when its card has them, else the kind's generic ones."""
        if self.target_dir and self.export_rules:
            return self.target_dir / self.export_rules
        return self.dir / "RULES.md"

    @property
    def hybrid(self) -> Path:
        if self.target_dir and self.export_hybrid:
            return self.target_dir / self.export_hybrid
        return self.dir / "hybrid.md"


GRAMMAR_KINDS = ("lr", "lexer")


@dataclass
class GrammarTool:
    """A parser or lexer generator (profiles/grammars/<name>/tool.toml), on either side: the old build runs it on a
    grammar file, or the target's build runs it on the rewritten one. One card a tool, not one a pair of languages:
    a grammar file of a tool of one kind is rewritten for a tool of the same kind the target lists."""
    name: str
    dir: Path
    kind: str = ""                   # lr: a parser generator (bison, grmtools); lexer: a scanner generator (re2c)
    summary: str = ""


def grammar_tool_names() -> list[str]:
    return folder.names("grammars", "tool.toml")


def load_grammar_tool(name: str) -> GrammarTool:
    f = folder.profiles_dir() / "grammars" / name / "tool.toml"
    if not name or "/" in name or not f.exists():
        raise TakError(f"no card for the grammar tool '{name}' (profiles/grammars/<tool>/tool.toml; the kit has: "
                       f"{', '.join(grammar_tool_names()) or 'none'})")
    try:
        g = GrammarTool(name=name, dir=f.parent, **folder.read_toml(f).get("tool", {}))
    except TypeError as e:
        raise TakError(f"invalid grammar tool card {f}: {e}") from e
    bad = []
    if g.kind not in GRAMMAR_KINDS:
        bad.append(f"kind '{g.kind}' (one of {', '.join(GRAMMAR_KINDS)})")
    if bad:
        raise TakError(f"invalid grammar tool card {f}: " + "; ".join(bad))
    return g


PROVIDER_KEYS = ("api_error", "own_fault", "context", "limit", "down", "refused", "refused_status")


def providers_dir() -> Path:
    """Load provider and gateway error rules from the installed kit so resumed runs receive current classifications."""
    return folder.kit_profiles_dir() / "providers"


def provider_cards() -> list[str]:
    return folder.names("providers", "provider.toml", folder.kit_profiles_dir())


def provider_rules(extra: dict | None = None) -> dict[str, list]:
    """How an agent or a driver run ends on the model's API, in the words of the providers: every card of
    profiles/providers/<name>/provider.toml of the kit (providers_dir) read together ({api_error: regular expressions
    that tell a failed call and its status, kept as written; own_fault, context, limit, down, refused: lower case
    words; refused_status: HTTP codes}), then `extra` (config `api_errors`, same keys) added (tak/driver/programs/ends.py). A bad
    card, key or pattern is an error."""
    out: dict[str, list] = {k: [] for k in PROVIDER_KEYS}
    if not provider_cards():
        raise TakError(f"no provider card in {providers_dir()} (providers/<name>/provider.toml): "
                       "without them every error of a model's API would be unknown")
    cards = [(f"provider card {providers_dir() / n / 'provider.toml'}",
              folder.read_toml(providers_dir() / n / "provider.toml").get("provider", {})) for n in provider_cards()]
    if extra:
        cards.append(("config api_errors", extra))
    for where, card in cards:
        bad = [k for k in card if k not in PROVIDER_KEYS]
        if bad:
            raise TakError(f"{where}: unknown keys {bad} (known: {', '.join(PROVIDER_KEYS)})")
        for k, v in card.items():
            ok = isinstance(v, list) and v and all(isinstance(x, int) if k == "refused_status" else
                                                   isinstance(x, str) and x.strip() for x in v)
            if not ok:
                raise TakError(f"{where}: {k} is a non-empty list of "
                               f"{'HTTP codes' if k == 'refused_status' else 'patterns' if k == 'api_error' else 'words'}")
            if k == "api_error":
                for x in v:
                    if e := rx_error(x):
                        raise TakError(f"{where}: api_error pattern {x!r} does not compile: {e}") from None
                out[k] += v
                continue
            out[k] += [x.lower() if isinstance(x, str) else x for x in v]
    return out


def boundary_kinds() -> list[str]:
    """The edge kinds this kit can build (folders of boundaries/)."""
    return folder.names("boundaries", "boundary.toml")


def load_boundary(kind: str, target: str = "") -> Boundary:
    """One edge kind (a card of profiles/boundaries/: the callers' half). With a target language, the target's out
    face of the same way fills the target's half (the library's types and path, its build command, unsafe paths,
    packages, rules files, ...; FACE_KEYS); without a target, or a target with no such face, those fields are the
    card's own (empty for the kit's cards: a caller that only lists kinds or reads the callers' half needs no target)."""
    f = folder.profiles_dir() / "boundaries" / kind / "boundary.toml"
    if not f.exists():
        raise TakError(f"unknown boundary kind '{kind}'. available: {', '.join(boundary_kinds()) or 'none'}")
    try:
        b = Boundary(kind=kind, dir=f.parent, **folder.read_toml(f).get("boundary", {}))
    except TypeError as e:
        raise TakError(f"invalid boundary profile {f}: {e}") from e
    if b.probe and ("/" in b.probe or not (b.dir / b.probe).is_file()):
        raise TakError(f"invalid boundary profile {f}: probe '{b.probe}' is no file of {b.dir}")
    if b.link_defined and not b.object_globs:
        raise TakError(f"invalid boundary profile {f}: link_defined reads object files, and object_globs names none")
    for cmd, rd in (("layout_dump", "layout_reader"), ("probe", "probe_reader"), ("object_info", "object_info_reader")):
        if getattr(b, cmd) and not str(getattr(b, rd)).startswith("cmd:"):
            raise TakError(f"invalid boundary profile {f}: {cmd} needs {rd}, cmd:<a script that reads its text>")
        setattr(b, rd, folder.filled(getattr(b, rd), {"dir": shlex.quote(str(b.dir))}))
    if not target:
        return b
    face = target_face(target, kind)
    b.target_dir = folder.profiles_dir() / "targets" / target
    b.exports = bool(face) or bool(b.artifact)      # a card that carries its target half itself (the tests' fake)
    for key, attr in FACE_ATTRS.items():
        if key in face:
            setattr(b, attr, face[key])
    return b


FACE_ATTRS = {"build_types": "build_types", "unsafe_allowed_in": "unsafe_allowed_in", "artifact": "artifact",
              "crates": "crates", "std_only": "std_only", "drop_hint": "drop_hint", "link_libs": "link_libs",
              "build_cmd": "build_cmd", "library_fix": "library_fix", "library_hide": "library_hide",
              "facade_dir": "facade_dir",
              "library_imports_runtime": "library_imports_runtime",
              "library_imports_groups": "library_imports_groups", "rules": "export_rules", "hybrid": "export_hybrid",
              "summary": "face_summary"}     # an out face's key -> the Boundary field it fills


def serves(b: Boundary, target: str) -> bool:
    """Can this edge kind be built for this target? When the target has an out face of this way. (A card that
    carries its target half itself serves any: the tests' fake card.)"""
    return load_boundary(b.kind, target).exports


@dataclass
class BuildCheck:
    name: str
    command: str                     # run on one build folder ({folder}; {dir}: the profile's folder): one finding a
                                     # line, exit 0; the delivered build may have no finding the source's does not
    what: str = ""                   # what a finding means (the deliverer's brief and the check's message)
    fix: str = ""                    # how the build glue avoids it


@dataclass
class BuildSystem:
    name: str
    dir: Path
    summary: str = ""
    detect: list[str] = field(default_factory=list)   # file names or paths below a folder: a folder holding one,
                                     # inside a build's copy once its commands ran, is a build folder of this system
                                     # (what the build really used, not a guess from the commands' words)
    checks: list[BuildCheck] = field(default_factory=list)   # none: the profile only gives the brief its RULES.md
    in_repo: list[str] = field(default_factory=list)   # file names of the repo itself (not of a built copy) that say
                                     # the repo is built this way: the mixed build's brief finds the systems by them
    mixed: str = ""                  # a file of this folder: how the build links a ready-made static library

    @property
    def rules(self) -> Path:
        return self.dir / "RULES.md"

    def notes(self, holes: dict[str, str], mixed: bool = False) -> str:
        """The profile's RULES.md (and, for the mixed build, its `mixed` file) with the target's words in the
        placeholders (BUILD_HOLES)."""
        files = [self.rules] + ([self.dir / self.mixed] if mixed and self.mixed else [])
        return "\n".join(fill_holes(f.read_text().strip(), holes) + "\n" for f in files if f.is_file())


BUILD_HOLES = ("build_cmd", "artifact", "link_flags")   # what a build system's notes leave to the target


_HOLE = re.compile(r"(?<![$\w])\{([a-z_]+)\}")


def fill_holes(text: str, holes: dict[str, str]) -> str:
    """Put the target's words in a build system's notes ({build_cmd}: the command that builds the target's library;
    {artifact}: the library it makes; {link_flags}: what the link line needs besides it). Plain replace: the notes hold
    other braces (`${VAR}`, make and meson syntax)."""
    for k, v in holes.items():
        text = text.replace("{" + k + "}", v)
    return text


def build_system_names() -> list[str]:
    """The build systems the kit knows (folders of builds/)."""
    return folder.names("builds", "build.toml")


def load_build_system(name: str) -> BuildSystem:
    f = folder.profiles_dir() / "builds" / name / "build.toml"
    if not f.exists():
        raise TakError(f"unknown build system '{name}'. available: {', '.join(build_system_names()) or 'none'}")
    raw = dict(folder.read_toml(f).get("build", {}))
    if isinstance(raw.get("detect"), str):
        raw["detect"] = [raw["detect"]]
    try:
        checks = [BuildCheck(**c) for c in raw.pop("check", [])]
        b = BuildSystem(name=name, dir=f.parent, checks=checks, **raw)
    except TypeError as e:
        raise TakError(f"invalid build system profile {f}: {e}") from e
    if not (isinstance(b.in_repo, list) and all(isinstance(x, str) and x and "/" not in x for x in b.in_repo)):
        raise TakError(f"invalid build system profile {f}: `in_repo` lists file names (no folder)")
    if b.mixed and ("/" in b.mixed or not (b.dir / b.mixed).is_file()):
        raise TakError(f"invalid build system profile {f}: mixed '{b.mixed}' is no file of {b.dir}")
    for n in (b.rules.name, b.mixed):
        if n and (b.dir / n).is_file():
            odd = sorted({h for h in _HOLE.findall((b.dir / n).read_text()) if h not in BUILD_HOLES})
            if odd:
                raise TakError(f"invalid build system profile {f}: {n} has a placeholder that is not one of "
                               f"{', '.join(BUILD_HOLES)}: {', '.join(odd)}")
    bad = [d for d in b.detect if not isinstance(d, str) or not d or d.startswith("/") or ".." in Path(d).parts]
    if not b.detect or bad:
        raise TakError(f"invalid build system profile {f}: `detect` lists file names or paths below a build folder"
                       + (f", not {bad}" if bad else ""))
    return b
