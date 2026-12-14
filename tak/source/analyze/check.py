"""The analyst's receipt (verify) and its checks. What the kit has no hints for in the repo and the tools the old
build needs are tak/phases/analyze/gaps.py."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from tak.core import checks, evidence, itemcheck
from tak.core.paths import covers, inside, lookup, under_any
from tak.core.util import TakError, answer_list, read_json, write_json
from tak.run.modulesjson import NO_EXT
from tak.run.ws import Workspace
from tak.source.analyze import langs
from tak.source.analyze.base import (
    ACTIONS,
    CONFIDENCE,
    FOUND_KINDS,
    GENERATED,
    KEPT_STRATEGIES,
    MODULE_ID,
    PHASE,
    ROLES,
    STRATEGIES,
    UID,
    _covers,
    _patterns,
    _suite_finder,
    embedded_inputs,
    found,
    generator_inputs,
    in_code_paths,
    in_repo,
    join_kept_suites,
    libraries_path,
    roles_path,
    tests_path,
)
from tak.source.analyze.facts import must_look
from tak.source.analyze.oldbuild import (
    not_built_code,
    remade_problems,
    unbuilt_problems,
)
from tak.source.repo import repo_files, submodules, under_submodule


def _join_problem(ws: Workspace, drafted: list[dict], joined: dict[str, int]) -> None:
    """Kept suites that run the same way on one build, as tak's draft would join them: a hint (each kept suite costs a
    build and a harness); left apart, one line of the warnings book."""
    paths = {str(s.get("path", "")): s.get("paths") or [] for s in drafted}
    show = "; ".join(f"`{p}` <- {', '.join(f'`{x}`' for x in paths.get(p, [])[:8])}"
                     + (f" ... ({n} suites)" if len(paths.get(p, [])) > 8 else f" ({n} suites)")
                     for p, n in list(joined.items())[:10])
    checks.fail(ws, "analyze.kept_join", ",".join(sorted(joined)),
                f"{sum(joined.values())} kept suites run the same way on one build (the same strategy, "
                "lang, drives and runner, and no `build` of their own); tak's draft joins them as "
                f"{len(joined)}: {show}", unit=UID)


def join_kept(ws: Workspace) -> dict:
    """`tak analyze join-kept`: write tak's draft of joined kept suites into tests.json (the analyst runs it)."""
    tj = read_json(tests_path(ws))
    ss, joined = join_kept_suites(tj.get("suites") or [])
    if joined:
        write_json(tests_path(ws), {**tj, "suites": ss})
    return {"ok": True, "joined": joined, "suites": len(ss), "next": f"tak verify analyze --ws {ws.top.root}"}


def _must_look_problems(ws: Workspace, res: dict) -> list[str]:
    """A path in must_look whose files take role `migrate` only from an entry above it (a folder's role); a
    generator's input with code in its rules that takes any role from a folder (php run 1: the grammar files went
    to `build` with their folder, so PHP's parser would never have been translated). must_look is a draft of the
    facts' rules (a hint, which the brief gives): only its generator inputs come back as advice
    (`analyze.must_look`), never an error; in 81 runs a vendored or generated path of the draft taking a folder's
    role was never seen, so that advice is gone. The paths the analyst listed in `found` itself
    are its own word, not a draft: each needs its entry (an error)."""
    look = must_look(ws)
    own = {x["path"] for x in found(ws)}
    for t in _must_look_text(ws, res, {p: w for p, w in look.items() if p not in own}, hint=True):
        checks.fail(ws, "analyze.must_look", t.split(":", 1)[0][:80], t, unit=UID)
    return _must_look_text(ws, res, {p: w for p, w in look.items() if p in own})


def _must_look_text(ws: Workspace, res: dict, look: dict[str, str], hint: bool = False) -> list[str]:
    """hint: paths of tak's regexes (worth a look: advice, generator inputs only); else the paths the analyst listed
    in `found` (its own word: each needs its entry)."""
    ask = "each may be worth an entry of its own" if hint else "give each its own entry"
    bad, strict = [], []
    files = sorted(res)
    emb = embedded_inputs(ws)
    for h, why in sorted(look.items()):
        under = [x for x in files if covers(h, x)]
        if any(len(str(res[x].get("path", ""))) < len(h) for x in under if x in emb):
            strict.append(f"`{h}`")
        elif not hint and any(res[x].get("role") == "migrate" and len(str(res[x].get("path", ""))) < len(h)
                              for x in under):
            bad.append(f"`{h}` ({why})")
    out = []
    if bad:
        out.append(f"{len(bad)} paths the repo marks as generated or vendored, files with a generated-code marker, "
                   "very big code files, code files a script of the repo writes, folders with a licence of their own "
                   "or paths a licence or third-party file names, are `migrate` only because a folder above them is: "
                   f"{ask} "
                   "(role `generated` with its \"generator\", `vendored`, ..., or `migrate` with the reason you "
                   f"checked): {', '.join(bad[:25])}{' ...' if len(bad) > 25 else ''}")
    if strict:
        out.append(f"{len(strict)} input files of a code generator with code in their rules (grammar files) take "
                   f"their role from a folder: {ask} with the reason (`migrate` with \"generator\" "
                   "when the build makes code from it; `unbuilt`, `material`, ... when it is not): "
                   f"{', '.join(strict[:25])}{' ...' if len(strict) > 25 else ''}")
    return out


FOUND_FORM = ('roles.json "found" lists the generated and copied code you found yourself (`[]` when none): '
              '[{"path": "src/gen.c", "kind": "generated" | "copied", "by"?: "tools/gen.py" (the generator: a file of '
              'the repo or a tool\'s name; generated only), "evidence": ["<file>:<line>", ...], "why": "..."}]')


def _found_problems(ws: Workspace) -> list[str]:
    """roles.json "found": the generated and copied code the analyst found itself, each with citations tak checks
    (they are there, one ties to the path, one is a line of an in-repo generator). Not whether it is generated or
    copied: that is the analyst's word, and its role is in "entries"."""
    raw = read_json(roles_path(ws), default={}).get("found")
    if not isinstance(raw, list):
        return [checks.fail(ws, "analyze.found_shape", "found", FOUND_FORM)]
    probs: list[str] = []
    seen: set[str] = set()
    src = ws.source
    item = itemcheck.ItemCheck(ws, "analyze.found_shape", "analyze.found_form", unit=UID)
    for i, x in enumerate(raw):
        p = str(x.get("path", "")) if isinstance(x, dict) else ""
        where = f"found[{i}] ({p or 'no path'})"
        shape, form = [], []
        if not isinstance(x, dict) or not inside(p) or p in ("./", ".") \
                or not ((src / p).is_dir() if p.endswith("/") else (src / p).is_file()):
            shape.append('"path" is a file or a folder (ending with /) of the source, not the root')
        elif p in seen:
            form.append("the same path again; one item per path")
        x = x if isinstance(x, dict) else {}
        if x.get("kind") not in FOUND_KINDS:
            shape.append('"kind" is ' + " or ".join(f"`{k}` ({m})" for k, m in FOUND_KINDS.items()))
        by = x.get("by")
        if by is not None and not (isinstance(by, str) and by.strip() and x.get("kind") == GENERATED):
            form.append('"by" (optional) names the generator of generated code: a file of the repo or a tool\'s name')
            by = None
        ev = x.get("evidence")
        if not (ev and itemcheck.strs(ev)):
            shape.append('"evidence" lists <file>:<line> citations of the source (at least one)')
        if not str(x.get("why", "")).strip():
            form.append('give the "why" (what the citations show)')
        if not item.report(probs, p or f"found[{i}]", where, shape, form, form_case=p):
            continue
        seen.add(p)
        if not item.cited(probs, "analyze.found", p, where,
                          [e for c in ev if (e := evidence.problem(ws, c, where=("source",)))]):
            continue
        name = p.rstrip("/").rsplit("/", 1)[-1]
        files = [evidence.source_file(ws, c) or "" for c in ev]
        if not any(_covers(p, f) or not evidence.problem(ws, c, where=("source",), contains=name)
                   for c, f in zip(ev, files, strict=True)):
            probs.append(checks.fail(ws, "analyze.found", p,
                                     f"{where}: no citation is a line of {'a file under ' if p.endswith('/') else ''}"
                                     f"`{p}` or a line holding its name `{name}` as a whole word: cite where it comes "
                                     "from (the line of the script that writes it, the build rule, the credits or "
                                     "licence line naming it) or the line of it that shows it"))
        elif isinstance(by, str) and in_repo(ws, by) and not (src / by).is_file():
            probs.append(checks.fail(ws, "analyze.found_shape", p, f"{where}: generator {by}: no such file in the "
                                     "source (a tool outside the repo is named without a /: bison)"))
        elif isinstance(by, str) and in_repo(ws, by) and by not in files:
            probs.append(checks.fail(ws, "analyze.found", p,
                                     f"{where}: its generator `{by}` is a file of the repo: cite the line of it that "
                                     "writes or makes this code"))
    return probs


def _option_problems(ws: Workspace, res: dict) -> list[str]:
    raw = read_json(tests_path(ws), default={}).get("options", [])
    if not isinstance(raw, list):
        return ['tests.json "options" must be a list (empty when no test builds the code with other settings)']
    probs = []
    for i, o in enumerate(raw):
        where = f"options[{i}] ({o.get('name') if isinstance(o, dict) else o})"
        if not isinstance(o, dict) or not all(isinstance(o.get(k), str) and o[k].strip()
                                              for k in ("name", "file", "default", "reason")):
            probs.append(f'{where}: needs "name", "file", "default", "varied_by" and "reason"')
            continue
        f = o["file"]
        if (res.get(f) or {}).get("role") != "migrate":
            probs.append(f'{where}: "file" must be a `migrate` file that reads or defines the option')
        elif not evidence.word(o["name"]).search((ws.source / f).read_text(errors="replace")):
            probs.append(f"{where}: {o['name']} does not appear in {f}")
        vb = o.get("varied_by")
        if not isinstance(vb, list) or not vb:
            probs.append(f'{where}: "varied_by" lists the test or build files that set it to another value')
            continue
        for v in vb:
            p = ws.source / str(v)
            if not p.is_file() or o["name"] not in p.read_text(errors="replace"):     # -DNAME=1: no word edge
                probs.append(f"{where}: varied_by {v}: no such file, or it does not name {o['name']}")
    return probs


TRANSLATED = ("translate", "both")


def _in_code_problems(where: str, s: dict, res: dict) -> list[str]:
    """A suite's "in_code" (optional): the code files and folders whose tests are in the code file itself (a Zig
    `test` block, a Rust `#[cfg(test)]` module, a doctest). Each path holds `migrate` files. Such tests cannot be
    kept: they live in the old code the run replaces, so the suite translates them (each file's tests become a test
    unit) or drops them with its reason."""
    if "in_code" not in s:
        return []
    raw = s["in_code"]
    form = (f'{where}: "in_code" (optional) lists the code files and folders (role `migrate`) whose tests are written '
            f'in the code file itself, e.g. ["src/"]: {str(raw)[:200]}')
    if not isinstance(raw, list) or not raw or len(in_code_paths(s)) != len(raw):
        return [form]
    probs = []
    for p in in_code_paths(s):
        if not any(_covers(p, f) and e.get("role") == "migrate" for f, e in res.items()):
            probs.append(f"{where}: in_code {p}: holds no file with role `migrate`")
    if s.get("strategy") not in ("translate", "drop"):
        probs.append(f'{where}: tests in the code files ("in_code") cannot be kept: they live in the old code the run '
                     'replaces; "strategy" is "translate" (a suite of its own when the repo also has a kept suite) '
                     'or "drop"')
    return probs


def _support_problems(ws: Workspace, tests: list[str], ss: list[dict], find_suites) -> list[str]:
    """tests.json "support" (optional): files and folders of `test` files that hold no test of their own (data,
    helpers, setup), each a path in the source that holds `test` files of a translated suite, with a reason. Not
    every translated test file: then nothing would be tested."""
    raw = read_json(tests_path(ws), default={}).get("support", [])
    if raw in (None, []):
        return []
    form = ('"support" (optional) lists the files and folders of tests that hold no test of their own (data the '
            'tests read, helpers, setup files): [{"path": "test/fixtures/", "reason": "..."}]')
    if not isinstance(raw, list):
        return [form]
    probs = []
    src = ws.source
    translated = [f for f in tests if (h := find_suites(f)) and len(h) == 1 and ss[h[0]].get("strategy") in TRANSLATED]
    covered: set[str] = set()
    for i, e in enumerate(raw):
        p = str(e.get("path", "")) if isinstance(e, dict) else ""
        where = f"support[{i}] ({p or 'no path'})"
        if not isinstance(e, dict) or not inside(p) or p in ("./", ".") \
                or not (src / p).exists():
            probs.append(f"{where}: {form}; the path is a file or a folder (ending with /) of the source, not the root")
            continue
        mine = [f for f in translated if _covers(p, f)]
        if not mine:
            probs.append(f"{where}: holds no `test` file of a {' or '.join(TRANSLATED)} suite (only those are "
                         "translated)")
        if not str(e.get("reason", "")).strip():
            probs.append(f'{where}: give the "reason" (what the files are and which tests use them)')
        covered.update(mine)
    if translated and covered >= set(translated):
        probs.append('"support" covers every test file to translate: a support file holds no test of its own, so '
                     "nothing would be tested; list only the data, helper and setup files")
    return probs


def _library_problems(ws: Workspace, ls: list[dict], res: dict[str, dict]) -> list[str]:
    probs = []
    claimed: dict[str, str] = {}
    subs = [s for s in submodules(ws.source) if s["checked_out"]]     # a dependency's checkout: on the disk, not listed
    for i, x in enumerate(ls):
        name, ev = str(x.get("name") or "").strip(), str(x.get("evidence") or "").strip()
        where = f"libraries[{i}] ({name or 'no name'})"
        if not name or not ev:
            probs.append(f'{where}: needs "name" and "evidence" (a source file, ":", the line that uses it)')
            continue
        if ":" not in ev:
            probs.append(f'{where}: the evidence must start with a file of the source and ":" '
                         f'(e.g. "Makefile: -lz"), not "{ev[:80]}"')
        elif e := evidence.text_problem(ws, ev):
            probs.append(f'{where}: the evidence is a file of the source, ":" and the words of the line that uses the '
                         f'library (e.g. "Makefile: -lz", or "Makefile:12: -lz"): {e}')
        if "vendored" not in x:
            continue
        v = str(x.get("vendored") or "").strip().rstrip("/")
        held = inside(v)
        under = [g for g in res if under_any(g, [v])] if held else []
        if not under and held and under_submodule(v, subs) and (ws.source / v).exists():
            pass                             # the copy is a git submodule: none of its files has a role
        elif not under:
            probs.append(f'{where}: "vendored" is the path of the copy in the repo that the package replaces '
                         f'(a file or folder of the source), not "{x.get("vendored")}"')
        elif other := sorted(g for g in under if res[g].get("role") != "vendored"):
            probs.append(f'{where}: "vendored" {v}: {len(other)} files under it are not `vendored` (a package '
                         f"replaces a copied library only): {other[:5]}")
        elif v in claimed:
            probs.append(f'{where}: "vendored" {v} is also {claimed[v]}\'s; one library per copy')
        claimed.setdefault(v, name)
    return probs


def _generator_problems(ws: Workspace, es: list[dict], res: dict[str, dict]) -> tuple[list[str], list[str]]:
    """The generator fields as the steps after the analysis read them (protocol): a "generator" is a name or a path
    that is there, `interface` and `generated` name theirs, an "output" can be read (a path, a pattern of {dir},
    {stem}, {name}, or a list of them), a file an input makes is `generated` (one file, one owner: the gen unit
    makes it, no module translates it), and a `generated` file of an in-repo generator is the output of an input
    entry (else nothing makes it again); an entry's "evidence" (the build lines that run its generator) is there.
    The rest is advice: an "output" on an entry that is no input, an `interface` with no
    "output" (analyze.gen_form), and the tool the profile's `source.embedded` rules find on the build lines next to a
    grammar file (analyze.gen_tool): a rule's reading of the build, shown as a fact, never an answer to match.
    Also: the inputs none of whose outputs is in git (checked on the old build)."""
    probs = []
    for i, e in enumerate(es):
        where = f"entries[{i}] ({e.get('path')})"
        role, g, o = e.get("role"), e.get("generator"), e.get("output")
        if g is not None and not (isinstance(g, str) and g.strip()):
            probs.append(f'{where}: "generator" is a path of the repo (tools/gen_tables.py) or a tool\'s name (bison)')
            continue
        if role in ("interface", "generated") and not g:
            probs.append(f'{where}: role `{role}` needs "generator": the generator file in the repo '
                         "(tools/gen_tables.py) or the tool's name (bison, protoc; \"unknown\" when you cannot tell)")
        elif g and role not in ("interface", "generated", "migrate"):
            checks.fail(ws, "analyze.gen_form", str(e.get("path")),
                        f'{where}: "generator" is read for roles interface, generated and migrate (an input file '
                        f"with code in it); on `{role}` nothing reads it", unit=UID)
        elif g and in_repo(ws, g) and not (ws.source / g).is_file():
            probs.append(f"{where}: generator {g}: no such file in the source")
        if (ev := e.get("evidence")) is not None and g:
            if not (isinstance(ev, list) and ev and all(isinstance(c, str) for c in ev)):
                probs.append(checks.fail(ws, "analyze.gen_evidence", str(e.get("path")),
                                         f'{where}: "evidence" (optional) lists <file>:<line> citations of the build '
                                         "lines that run its generator"))
            elif bad := [x for c in ev if (x := evidence.problem(ws, c, where=("source",)))]:
                probs.append(checks.fail(ws, "analyze.gen_evidence", str(e.get("path")),
                                         f"{where}: " + "; ".join(bad[:3])))
        if role == "interface" and o is None:
            checks.fail(ws, "analyze.gen_form", str(e.get("path")),
                        f'{where}: role `interface` with no "output": the files its generator makes from it are '
                        "not known, so nothing checks a rewritten generator makes them (list them: "
                        '"output": ["src/ops_table.h"], or a pattern of {dir}, {stem}, {name})', unit=UID)
        if o is None:
            continue
        pats = _patterns(o)
        if role not in ("interface", "migrate") or not g:
            checks.fail(ws, "analyze.gen_form", str(e.get("path")),
                        f'{where}: "output" is read on an input entry (interface, or migrate with "generator")',
                        unit=UID)
        if not pats or len(pats) != (1 if isinstance(o, str) else len(o)):
            probs.append(f'{where}: "output" is a path or a list of paths (a pattern of {{dir}}, {{stem}}, {{name}} '
                         "is a short way to write them)")
        else:
            try:
                [p.format(dir="d", stem="s", name="n") for p in pats]
            except (KeyError, IndexError, ValueError):
                probs.append(f'{where}: "output" {pats}: the only placeholders are {{dir}}, {{stem}} and {{name}} '
                             "(or write the paths out)")
    made: dict[str, str] = {}
    wrong, missing = [], []
    for g, ins in generator_inputs(ws, res).items():
        for f, outs in ins.items():
            missing += [] if outs else [f]
            for x in outs:
                made[x] = f
                if res[x].get("role") != "generated":
                    wrong.append(f"`{x}` ({res[x].get('role')}; {g} makes it from {f})")
    if wrong:
        probs.append(f"{len(wrong)} files an input entry's \"output\" names are not `generated`: give them role "
                     f"`generated` (with the same \"generator\"), or fix the output: {', '.join(wrong[:15])}")
    orphans = defaultdict(list)
    for f, e in res.items():
        g = e.get("generator")
        if e.get("role") == "generated" and isinstance(g, str) and g and in_repo(ws, g) and f not in made:
            orphans[g].append(f)
    for g, fs in sorted(orphans.items()):
        probs.append(f"{len(fs)} `generated` files are made by {g}, but no input entry makes them, so nothing makes "
                     f"them again: give the files {g} reads their own entries with \"generator\" and \"output\" (the "
                     "paths it makes; role `interface`: no code inside, or `migrate`: code inside, like a grammar "
                     f"file): {fs[:10]}")
    for f, x in embedded_inputs(ws).items():
        e = res.get(f)
        if not e or e.get("role") != "migrate":
            continue
        seen = f" ({x['evidence'][0]})" if x.get("evidence") else ""
        if not e.get("generator"):
            checks.fail(ws, "analyze.gen_tool", f,
                        f"`{f}` (`migrate`) holds code a generator reads ({' or '.join(x['tools'])} by its ending"
                        f"{'; the build lines name ' + x['tool'] + seen if x.get('tool') else ''}), and its entry "
                        'names no "generator": when the build runs one on it, say which', unit=UID)
        elif x.get("tool") and e["generator"] != x["tool"]:
            checks.fail(ws, "analyze.gen_tool", f,
                        f"`{f}`: the build lines name {x['tool']}{seen}; the answer says {e['generator']}", unit=UID)
    return probs, sorted(missing)


# ---------------------------------------------------------------- checks
def _entry_problems(src: Path, es: list[dict]) -> list[str]:
    """roles.json's entries, each: a path of the source, once; a role (and an action for `target`), a reason, a
    native group's name, a confidence."""
    probs: list[str] = []
    seen: dict[str, int] = {}
    for i, e in enumerate(es):
        p = str(e.get("path", ""))
        where = f"entries[{i}] ({p or 'no path'})"
        if not inside(p):
            probs.append(f'{where}: "path" must be a file or a directory (ending with /) relative to the source root')
        elif p.endswith("/") and not (src / p).is_dir():
            probs.append(f"{where}: no such directory in the source")
        elif not p.endswith("/") and not (src / p).is_file():
            probs.append(f"{where}: no such file in the source (a directory path ends with /)")
        if p in seen:
            probs.append(f"{where}: the same path as entries[{seen[p]}]; one entry per path")
        seen[p] = i
        if e.get("role") not in ROLES:
            probs.append(f'{where}: "role" must be one of {", ".join(ROLES)}')
        if e.get("role") == "target" and e.get("action") not in ACTIONS:
            probs.append(f'{where}: role "target" needs "action": "keep" or "rewrite" (your call, with the reason)')
        if not str(e.get("reason", "")).strip():
            probs.append(f'{where}: give the "reason"')
        if "group" in e and not (e.get("role") in ("boundary", "vendored") and isinstance(e["group"], str)
                                 and MODULE_ID.match(e["group"])):
            probs.append(f'{where}: "group" names the native group of `boundary` or `vendored` code (lowercase, '
                         "digits and _, a letter first); without it, a folder's boundary files are one group, and "
                         "each vendored entry is one")
        if e.get("confidence") not in CONFIDENCE:
            probs.append(f'{where}: "confidence" must be one of {", ".join(CONFIDENCE)}')
    return probs


def _suite_problems(src: Path, ss: list[dict], res: dict[str, dict], holds: set[int]) -> list[str]:
    """tests.json's suites, each: a path of the source (and its "paths" under it), a build, a strategy, how it
    drives the code and why, a confidence, its runner, its tests written in the code, and a `test` file it holds
    (`holds`: the suites some `test` file is in)."""
    probs: list[str] = []
    for i, s in enumerate(ss):
        p = str(s.get("path", ""))
        where = f"suites[{i}] ({p or 'no path'})"
        if not p or not (src / p).exists():
            probs.append(f'{where}: "path" must be a file or directory of the source')
        if "paths" in s and not (isinstance(s["paths"], list) and s["paths"] and all(
                isinstance(x, str) and x and (src / x).exists() and _covers(p, x) for x in s["paths"])):
            probs.append(f'{where}: "paths" (optional) lists the files and folders of the suite\'s tests, each in the '
                         f'source and under its "path": {str(s["paths"])[:200]}')
        if "build" in s and not (isinstance(s["build"], str) and s["build"].strip()):
            probs.append(f'{where}: "build" (optional) names the build the suite needs of its own (other build '
                         "settings); leave it out for the default build")
        if s.get("strategy") not in STRATEGIES:
            probs.append(f'{where}: "strategy" must be one of {", ".join(STRATEGIES)}')
        if not str(s.get("reason", "")).strip() or not str(s.get("drives", "")).strip():
            probs.append(f'{where}: give "drives" (how the suite reaches the code) and the "reason"')
        if s.get("confidence") not in CONFIDENCE:
            probs.append(f'{where}: "confidence" must be one of {", ".join(CONFIDENCE)}')
        run = s.get("runner")
        if s.get("strategy") in KEPT_STRATEGIES and not (isinstance(run, list) and run
                                                         and all(isinstance(c, str) and c for c in run)):
            probs.append(f'{where}: a {s.get("strategy")} suite needs "runner": the commands that run it as it is '
                         '(e.g. ["sh", "cc"], ["tclsh"], ["node"])')
        elif isinstance(run, list) and (bad := [c for c in run if isinstance(c, str) and (c.startswith("-") or
                                                                                      re.search(r"\s", c))]):
            probs.append(f'{where}: "runner" lists the programs the suite needs, one name each (["sh", "cc"]), not a '
                         f"command line: {bad[:3]} are not program names (tak checks each one is on the PATH)")
        probs += _in_code_problems(where, s, res)
        if p and i not in holds and not in_code_paths(s):
            probs.append(f"{where}: holds no file with role `test` (tests written in the code files themselves: list "
                         'those files in "in_code")')
    return probs


def verify(ws: Workspace) -> dict:
    """The check of the analyst's answer, and its receipt. It writes nothing else: modules.json and ANALYSIS.md of
    an answer that passes are written by the caller (tak/phases/analyze/analysismd.py `verify_and_write`)."""
    ws = ws.top                         # the analysis is the whole repo's, also when a module is the current one
    probs: list[str] = []
    es = answer_list(roles_path(ws), "entries")
    ss = answer_list(tests_path(ws), "suites")
    if es is None:
        probs.append(f'{roles_path(ws)} must hold {{"entries": [...]}}')
    if ss is None:
        probs.append(f'{tests_path(ws)} must hold {{"suites": [...]}} (an empty list when the repo has no tests)')
    ls = answer_list(libraries_path(ws), "libraries")
    if ls is None:
        probs.append(f'{libraries_path(ws)} must hold {{"libraries": [...]}} (an empty list when the code uses none)')
    if probs:
        return ws.top.write_receipt(PHASE, UID, False, {"errors": probs})
    src = ws.source
    probs += _entry_problems(src, es)
    inc = read_json(roles_path(ws), default={}).get("include_dirs", [])
    if not isinstance(inc, list) or not all(isinstance(d, str) and (src / d).is_dir() for d in inc):
        probs.append('"include_dirs" (optional) lists folders of the source the build searches for included files '
                     f'(C: the -I folders, e.g. ["include/", "main/"]): {inc}')
    tracked = repo_files(ws)
    find = lookup(es)
    res = {f: m for f in tracked if (m := find(f))}
    left = [f for f in tracked if f not in res]
    if left:
        probs.append(f"{len(left)} tracked files have no role (add entries for them or their directories): {left[:30]}")
    probs += _lang_problems(ws, es, res)
    tests = [f for f, e in res.items() if e.get("role") == "test"]
    find_suites = _suite_finder(ss)
    count = {f: find_suites(f) for f in tests}
    holds = {i for hits in count.values() for i in hits}
    probs += _suite_problems(src, ss, res, holds)
    probs += _support_problems(ws, tests, ss, find_suites)
    none = [f for f, hits in count.items() if not hits]
    many = [f for f, hits in count.items() if len(hits) > 1]
    if none:
        probs.append(f"{len(none)} `test` files are in no suite: {none[:20]}")
    if many:
        probs.append(f"{len(many)} `test` files are in more than one suite: {many[:20]}")
    probs += _library_problems(ws, ls, res)
    probs += _option_problems(ws, res)
    probs += _found_problems(ws)
    probs += _must_look_problems(ws, res)
    gp, no_output = _generator_problems(ws, es, res)
    probs += gp
    old_build_advice(ws, res)
    nb = not_built_code(ws, res)
    roles = defaultdict(int)
    for e in res.values():
        roles[e.get("role")] += 1
    joined: dict[str, int] = {}
    if not probs:
        drafted, joined = join_kept_suites(ss)
        if joined:                          # a draft: advice (lint), never an error
            _join_problem(ws, drafted, joined)
    r = ws.top.write_receipt(PHASE, UID, not probs, {"errors": probs, "roles": dict(roles), "suites": len(ss),
                                                     "libraries": len(ls), **({"to_join": joined} if joined else {}),
                                                     **({"outputs_not_in_git": no_output} if no_output else {}),
                                                     **({"migrate_not_built": {"count": len(nb), "items": nb[:50]}}
                                                        if nb else {})})
    return r


def old_build_advice(ws: Workspace, res: dict[str, dict] | None = None) -> list[str]:
    """What the old build shows against the roles (unbuilt_problems, remade_problems), as advice of the analysis'
    check (analyze.old_build, analyze.remade): facts the analyst is shown, never an answer to match. -> the texts."""
    out = []
    for cid, texts in (("analyze.old_build", unbuilt_problems(ws, res)), ("analyze.remade", remade_problems(ws, res))):
        for t in texts:
            checks.fail(ws, cid, t[:80], t, unit=UID)
            out.append(t)
    return out


def _lang_problems(ws: Workspace, es: list[dict], res: dict[str, dict]) -> list[str]:
    """The languages of the answer can be read, and every `migrate` file has one (tak/source/analyze/langs.py)."""
    out = [checks.fail(ws, "analyze.lang_shape", "langs", p) for p in langs.shape_problems(ws, es)]
    if out:
        return out
    named = langs.of(ws, res)
    if miss := sorted(f for f, e in res.items() if e.get("role") == "migrate" and f not in named):
        kinds = sorted({Path(f).suffix or NO_EXT for f in miss})
        out.append(checks.fail(
            ws, "analyze.lang_missing", ",".join(kinds[:8]),
            f"{len(miss)} `migrate` files have no language ({', '.join(kinds[:8])}): no profile claims their ending "
            f"and roles.json names none: {miss[:10]}. Code: give its language (an entry's \"lang\", or "
            '"langs": {"<.ending>": "<language>"}); no code (a licence, a marker file, data): give it its real role'))
    return out


def read_answer(ws: Workspace) -> tuple[list[dict], list[dict]]:
    """The analysis as the steps after it read it: roles.json's entries with the fields
    they index (`path`, `role`: files_with, kept_target_code), tests.json's suites with their `path` (the kept
    suites' baselines, the layouts). Raises when they could not read it; its other checks are no reader's."""
    ws = ws.top
    es, ss = answer_list(roles_path(ws), "entries"), answer_list(tests_path(ws), "suites")
    if es is None or ss is None:
        raise TakError(f'{roles_path(ws)} needs {{"entries": [...]}} and {tests_path(ws)} {{"suites": [...]}}')
    for e in es:
        if not isinstance(e.get("path"), str) or "role" not in e:
            raise TakError(f"a role entry with no path or no role: {str(e)[:200]}")
    for s in ss:
        if not isinstance(s.get("path"), str):
            raise TakError(f"a suite with no path: {str(s)[:200]}")
    lookup(es)
    return es, ss
