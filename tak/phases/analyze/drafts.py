"""Drafted language profiles: the run's source language has no hand-written profile (or config rules.draft=force).

During analyze, after the roles: a `lang-profiler` unit (`profile.<lang>`) writes .tak/rules/langs/<lang>/lang.toml
and a `bridge-writer` unit (`bridge.<lang>`) writes .tak/rules/bridges/<lang>-<target>/RULES.md (the headings of
profiles/bridges/_template); the profile then loads from there (tak/profiles/pairs.py). Both are hints: tak checks only that the next step can read them (`profile.reads`,
`bridge.file`); what it checks of each field on the repo itself is advice (`profile.field`, `bridge.form`), and a
draft that never passes is dropped: the run goes on with no hints for the language. Only the run's own source
language is drafted; another language with no profile is read with none.
Trust: hand-written > promoted (`tak rules promote`: the drafts copied into the kit, for review) > drafted in this run.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import tomllib

from tak.core import checks, syntax
from tak.core.paths import glob_path
from tak.core.util import TakError, now, one_line
from tak.phases.analyze import examples
from tak.profiles import folder, pairs, profilecheck
from tak.profiles.folder import read_toml
from tak.profiles.pairs import (
    Side,
    bridge_headings,
    has_bridge,
    has_profile,
    lang_folders,
    scanner_of,
)
from tak.run import env, hints
from tak.run.ws import Workspace
from tak.source import analyze, depscan
from tak.source.analyze.langs import file_langs
from tak.testing.translated import sourcelist
from tak.units.decisions import COMMON

PHASE = "analyze"
SCANNERS = ("python_ast", "c_include", "syntax")
FORMS = ("dotted", "basename", "path", "dir")


def lang(ws: Workspace) -> str:
    return ws.langs[0]


def profile_needed(ws: Workspace) -> bool:
    """The run's source language is drafted: the kit has no profile for it, or the config asks for a draft."""
    force = (ws.config.get("rules") or {}).get("draft") == "force"
    return force or not has_profile(lang(ws))


def bridge_needed(ws: Workspace) -> bool:
    """The run writes the bridge rules: the language is drafted, or the kit has no hand-written bridge for this pair
    (the run composes it from the language's and the target's [semantics] cards)."""
    return profile_needed(ws) or not has_bridge(lang(ws), ws.langs[1])


def needed(ws: Workspace) -> bool:
    """A draft is asked for; never with hints off (a draft is a hint: the run goes on with none, tak/run/hints.py)."""
    return not hints.off(ws) and (profile_needed(ws) or bridge_needed(ws))


PROFILE = "profile."      # + the source language: the unit that drafts its profile
BRIDGE = "bridge."        # + the source language: the unit that drafts its bridge to the target


def profile_uid(ws: Workspace) -> str:
    return f"{PROFILE}{lang(ws)}"


def bridge_uid(ws: Workspace) -> str:
    return f"{BRIDGE}{lang(ws)}"


def unit_ids(ws: Workspace) -> list[str]:
    return ([profile_uid(ws)] if profile_needed(ws) else []) + ([bridge_uid(ws)] if bridge_needed(ws) else [])


def lang_path(ws: Workspace) -> Path:
    return folder.lang_toml(lang(ws), ws.drafts)


def bridge_dir(ws: Workspace) -> Path:
    return ws.drafts / "bridges" / f"{lang(ws)}-{ws.langs[1]}"


def template_headings() -> list[str]:
    return bridge_headings()


def code_files(ws: Workspace) -> list[str]:
    """The code to migrate that is this language's: the `migrate` files the analysis gives this language
    (tak/source/analyze/langs.py), and, for a language the kit has no profile for, the ones it gives none yet."""
    fl, fs = file_langs(ws.top), analyze.base.files_with(ws.top, "migrate")
    me = next((x for x, d in lang_folders(ws.drafts).items() if d == lang(ws)), lang(ws))   # its [source] lang
    if has_profile(lang(ws)):
        return [f for f in fs if fl.get(f) == me]
    return [f for f in fs if fl.get(f, me) == me]


def verify_profile(ws: Workspace) -> dict:
    """The drafted lang.toml: the loader can read it (`profile.reads`, protocol); each field checked on the repo
    (lang_problems) is advice (`profile.field`, lint: a field that fails is read as empty)."""
    p = lang_path(ws)
    errs = [checks.fail(ws, "profile.reads", "lang.toml", e) for e in reads_problems(p, lang(ws))]
    extra: dict = {}
    if not errs:
        probs, extra = lang_problems(ws, p, lang(ws))
        for e in probs:
            checks.fail(ws, "profile.field", e.split(" ", 1)[0][:60], e, unit=profile_uid(ws))
    return ws.top.write_receipt(PHASE, profile_uid(ws), not errs, {"errors": errs, **extra})


def reads_problems(p: Path, lg: str) -> list[str]:
    """What keeps the profile loader from reading a drafted lang.toml: no file, no TOML, no [source] with this lang."""
    if not p.is_file():
        return [f"missing {p}"]
    try:
        raw = tomllib.loads(p.read_text())
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        return [f"{p} is not TOML: {e}"]
    src = raw.get("source")
    if not isinstance(src, dict):
        return [f"{p} has no [source] table"]
    if src.get("lang") != lg:
        return [f'{p}: [source] lang must be "{lg}" (the run\'s source language), not {src.get("lang")!r}']
    return []


def lang_problems(ws: Workspace, p: Path, lg: str) -> tuple[list[str], dict]:
    """A drafted lang.toml, checked on the repo: it loads, its extensions cover the code, its test globs find the
    analysis's test files (and no code), its regexes compile, its parser ([syntax] and syntax.scm) reads imports and
    names in the code, the dependency scan runs, its command templates fill, its tools are on this machine. Returns (problems, facts for the
    receipt). Advice only (`profile.field`): each problem leads with its field's name where it has one."""
    if not p.exists():
        return [f"missing {p}"], {}
    probs: list[str] = []
    try:
        s = Side(**read_toml(p).get("source", {}))
    except (TypeError, TakError) as e:
        return [f"{p} does not load as [source] (fields: tak/profiles/pairs.py Side): {e}"], {}
    if s.lang != lg:
        probs.append(f'lang must be "{lg}" (the run\'s source language), not "{s.lang}"')
    probs += profilecheck.dep_table_problems(s)
    if s.manifest_deps and not s.skip_dirs:
        probs.append("skip_dirs is empty: name the folders of this language that hold installed packages or build "
                     "output (a dependency scan reads them as the repo's code), e.g. node_modules, venv, build")
    if s.import_scanner and s.import_scanner not in SCANNERS:
        probs.append(f"import_scanner must be one of {', '.join(SCANNERS)}")
    if s.import_form and s.import_form not in FORMS:
        probs.append(f"import_form must be one of {', '.join(FORMS)}")
    # One check and one sentence for a regex field, the loader's (profilecheck). This check had words of its own
    # ("<field> does not compile: ..."), missed two fields the loader checks (write_call, manifest_deps[].block),
    # and raised TypeError on a field that was a list. Not measured: the sentence is printed only for a drafted
    # field that is no regex, which a trial of the step cannot be made to write
    probs += profilecheck.regex_problems(s)
    if s.test_list:
        tl = s.test_list
        if not isinstance(tl, dict) or not tl.get("cmd") or not (
                tl.get("parser") in sourcelist.PARSERS or str(tl.get("parser")).startswith("cmd:")):
            probs.append(f"test_list is {{cmd, parser, setup?, targets?, only?}} with parser one of "
                         f"{', '.join(sourcelist.PARSERS)} or cmd:<a reader printing the common form> (or leave it "
                         "out: the translators map the cases, the parser's @test.name is their hint)")
        elif "{files}" not in tl["cmd"]:
            probs.append("test_list.cmd lists the files tak gives it: put {files} where they go")
    if s.probe_run and not s.setup_error:
        probs.append("probe_run is set but setup_error is empty: give the regex that a failed snippet's output "
                     "matches when it never reached its own code (a module or package not found or not loaded, a "
                     "snippet that did not compile; JS: MODULE_NOT_FOUND), so such a run is never recorded as the "
                     "expected output of an acceptance case")
    probs += profilecheck.names_root_problems(s.local_names_from)
    try:
        s.env_setup.format(env="E", src="S", kit="K")
        s.env_refresh.format(env="E", src="S", kit="K")
        s.probe_run.format(env="E", file="F", tmp="T", flags="")
        s.dependents.format(pkg="P", kit="K")
        s.system_decls.format(headers="H")
    except (KeyError, IndexError, ValueError) as e:
        probs.append(f"a command template does not fill (tak fills env_setup and env_refresh {{env}} {{src}} {{kit}}, probe_run {{env}} {{file}} "
                     f"{{tmp}} {{flags}}, dependents {{pkg}} {{kit}}, system_decls {{headers}}; double any other "
                     f"brace): {e}")
    code = code_files(ws)
    if not s.keywords:
        probs.append("keywords must list the language's reserved words (if, for, class...): a word that never names a "
                     "free function or a type of the code, so never a name its tests call (tak/units/testuse.py)")
    if pairs.scanner_of(s) in ("c_include", "syntax") and not s.stdlib and not s.stdlib_regex:
        probs.append("stdlib (or stdlib_regex) must list the language's standard library: the headers or modules "
                     "the platform gives (C: stdio.h, sys/types.h...). An import of one is never a file of the repo, "
                     "never a package, and links no two modules; system_decls reads the platform's names from them")
    if not s.exts:
        probs.append("exts must list the language's file extensions")
    elif left := [f for f in code if not f.endswith(tuple(s.exts) + tuple(x for e in s.embedded or [] for x in e.get("exts", [])))]:
        probs.append(f"exts {s.exts} miss {len(left)} files of the code to migrate: {left[:10]}")
    tests = analyze.base.files_with(ws.top, "test")
    own_tests = tests
    hit = [f for f in own_tests if any(glob_path(f, g) for g in s.tests)]
    if not s.tests:
        probs.append("tests must list globs of the language's test files")
    elif own_tests and not hit:
        probs.append(f"the tests globs {s.tests} match none of the analysis's test files ({tests[:5]})")
    if (wrong := [f for f in code if any(glob_path(f, g) for g in s.tests)]):
        probs.append(f"the tests globs also match code to migrate: {wrong[:10]}")
    s.syntax = pairs.syntax_table(read_toml(p), p)
    probs += _syntax_problems(ws, s, code)
    probs += decision_problems(read_toml(p).get("decisions"))
    probs += [f"`{k}` is empty: {why}" for k, why in (
        ("coverage", ("how a program of this language is built with its coverage tool and how the lines or functions "
                      "that ran are printed (the difftest's \"reach\", tak/testing/diff/reach.py)")),
        ("error_kind", "how a program prints an error's kind (class, type, code), not only its message"),
        ("idiom", ("how code of this language is usually written (its own types, errors, collections, ownership): "
                   "the hint that keeps code written in it from copying another language's shape")))
        if not str(getattr(s, k, "") or "").strip()]
    if not probs:
        try:
            inv = depscan.build_inventory(ws.source, s, now(), lambda f: f in tests, only={*code, *tests} or None)
            probs += [f"dependency scan: {e}" for e in inv.get("errors", [])[:5]]
        except Exception as e:                    # noqa: BLE001 - the draft's facts broke the scanner
            probs.append(f"the dependency scan fails with this profile: {e}")
    if missing := env.absent(ws, s.tools):
        probs.append(f"tools {missing} are not on this machine's PATH (install them, or the run cannot build or run "
                     "the source side)")
    if not s.tools:
        probs.append("tools must list the commands the source side needs (the interpreter or compiler)")
    return probs, {"exts": s.exts, "tests_found": len(hit)}


def decision_problems(ds) -> list[str]:
    """The program-wide questions: every common id, each with the language's own fact on it."""
    if not isinstance(ds, list) or not all(isinstance(d, dict) for d in ds):
        return [(f"[[decisions]] must be tables with id, ask, fact, look (the template's), one for each of "
                f"{', '.join(COMMON)}")]
    have = {d.get("id"): d for d in ds}
    probs = [f"[[decisions]]: no `{i}` (copy it from the template and fill fact and look)" for i in COMMON if i not in have]
    probs += [f"[[decisions]] `{i}`: `{k}` is empty" for i, d in have.items() for k in ("ask", "fact", "look")
              if not str(d.get(k) or "").strip()]
    return probs


def _syntax_problems(ws: Workspace, s, code: list[str]) -> list[str]:
    """The parser ([syntax] grammar and syntax.scm, tak/core/syntax.py) must load, find imports in the code (not
    for Python: its own ast reads them) and names in its interface files (with none, every word of them would
    count: the cost of a link between modules far too high)."""
    lang = syntax.of(s.lang, s.syntax)
    if not lang.ok:
        return [f"[syntax]: {n}" for n in lang.notes] or ["[syntax] grammar and syntax.scm: the parser reads nothing"]
    sample = code[:200]
    if scanner_of(s) != "python_ast" and sample and not any(
            syntax.read_file(lang, ws.source / f, f).imports for f in sample):
        return [f"{syntax.FILE} finds no import in the code to migrate (@import.name)"]
    ifx = tuple(s.import_exts or s.exts)
    files = [f for f in code if f.endswith(ifx)][:200]
    if files and not any(syntax.read_file(lang, ws.source / f, f).decls for f in files):
        return [f"{syntax.FILE} finds no name in the code's interface files ({files[:5]}): @decl.symbol, @decl.type"]
    return []


PHASE_NOTES = ("deps", "fix", "implement", "plan", "test_translate")     # the phases that read prompts/<phase>.md


def card_copy_problems(ws: Workspace, text: str) -> list[str]:
    """A bridge says how to translate; a card says what a language does. A section that is a card's own text, word for
    word, translates nothing."""
    cards = [pairs._card(f) for f in (folder.lang_toml(lang(ws)), folder.lang_toml(ws.langs[1])) if f.exists()]
    secs = {t: b.strip() for t, b in re.findall(r"(?ms)^## (.+?)$\n(.*?)(?=^## |\Z)", text)}
    out = []
    for h, k in zip(template_headings(), pairs.semantic_keys()):
        body = one_line(secs.get(h, ""))
        if body and any(body == one_line(str(c.get(k, ""))) for c in cards):
            out.append(f"## {h}: is a card's text copied as it is; say how to map {lang(ws)} code to {ws.langs[1]} "
                       "(what to write, the traps), not what each language does")
    return out


def prompt_problems(d: Path) -> list[str]:
    """prompts/ holds only <phase>.md files for the phases that read them (Profile.prompt), each with some text."""
    pd = d / "prompts"
    if not pd.is_dir():
        return []
    out = [f"prompts/{f.name} is not a phase note (one of {', '.join(p + '.md' for p in PHASE_NOTES)})"
           for f in sorted(pd.iterdir()) if f.name not in {p + ".md" for p in PHASE_NOTES}]
    return out + [f"prompts/{f.name} is empty (write the note or delete the file)"
                  for f in sorted(pd.glob("*.md")) if f.stem in PHASE_NOTES and not f.read_text().strip()]


def verify_bridge(ws: Workspace) -> dict:
    """The drafted RULES.md is there (`bridge.file`, protocol: the briefs read it); its form (the template's headings
    in order, none empty, no card copied, its phase notes) is advice (`bridge.form`); its runnable examples are
    measured (`bridge.example`, outcome)."""
    p = bridge_dir(ws) / "RULES.md"
    if not p.exists():
        return ws.top.write_receipt(PHASE, bridge_uid(ws), False,
                                    {"errors": [checks.fail(ws, "bridge.file", "RULES.md", f"missing {p}")]})
    text = p.read_text()
    want = template_headings()
    got = re.findall(r"(?m)^## (.+)$", text)
    form = []
    if want and got != want:
        form.append(f"the ## headings are, in order: {want} (got {got})")
    for title, body in re.findall(r"(?ms)^## (.+?)$\n(.*?)(?=^## |\Z)", text):
        if not body.strip():
            form.append(f"## {title}: empty (write the rules, or \"Not used in this repo.\")")
    form += card_copy_problems(ws, text)
    form += prompt_problems(bridge_dir(ws))
    for e in form:
        checks.fail(ws, "bridge.form", e[:60], e, unit=bridge_uid(ws))
    probs = examples.problems(ws, bridge_dir(ws))
    return ws.top.write_receipt(PHASE, bridge_uid(ws), not probs, {"errors": probs})


def promote(ws: Workspace, force: bool = False) -> dict:
    """Copy the run's drafts into the kit (profiles/langs/, profiles/bridges/), to review and commit like any profile."""
    kit = folder.kit_profiles_dir()      # the kit's folder, not the run's copy
    if not all(ws.top.is_done(PHASE, u) for u in unit_ids(ws)):
        raise TakError("the drafts do not pass their checks (tak verify profile / bridge)")
    out = []
    parts = [(bridge_dir(ws), kit / "bridges" / bridge_dir(ws).name)]
    if profile_needed(ws):                       # a hand-written profile of the kit is never replaced by its run copy
        parts.insert(0, (lang_path(ws).parent, kit / "langs" / lang(ws)))
    for src, dst in parts:
        if dst.exists() and not force:
            raise TakError(f"{dst} exists (a hand-written or promoted profile); --force replaces it")
        shutil.copytree(src, dst, dirs_exist_ok=True)
        out.append(str(dst))
    return {"ok": True, "copied": out, "note": "review them, then commit (the kit's own profile now wins)"}
