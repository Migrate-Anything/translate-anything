"""Run migration flows across a ring of language pairs using real profiles, fake agents, and fake tools.
Exercise every source fixture and target profile with hints enabled and disabled."""
from __future__ import annotations

import functools
import os
import re
import stat
from pathlib import Path

import pytest
import tomllib
from conftest import FIX, ROOT, make_ws
from helpers.briefs import assert_no_mold
from helpers.docs import write_docs
from helpers.fake_agent import RUN_SETS, Break, Run, drive
from helpers.fake_answers import AFTER, ANSWERS, Repo, repo_of, sh_source
from helpers.fixtures import FIXTURES
from helpers.flow import write

from tak.core.util import read_json, slug, write_json
from tak.source import deps

# ------------------------------------------------------------------ the table

# (the small repo of the old code, the target): each repo once, each target profile once (ts twice: Vue has no target)
PAIRS = [("tiny-py", "kotlin"), ("tiny-kotlin", "ruby"), ("tiny-ruby", "go"), ("tiny-go", "php"), ("tiny-php", "rust"),
         ("tiny-rust", "dart"), ("tiny-dart", "java"), ("tiny-java", "zig"), ("tiny-zig", "ts"), ("tiny-ts", "scala"),
         ("tiny-scala", "c"), ("tiny-c", "csharp"), ("tiny-cs", "js"), ("tiny-js", "cpp"), ("tiny-cpp", "python"),
         ("tiny-vue", "ts")]
MODES = ("on", "off")

# each repo's code files, as an analyst reads them: one module of the docs and one unit each
CODE = {
    "tiny-py": ["tinypy/config.py", "tinypy/util.py", "tinypy/cli.py"],
    "tiny-kotlin": ["src/main/kotlin/com/example/calc/Calc.kt", "src/main/kotlin/com/example/calc/Main.kt",
                    "src/main/kotlin/com/example/calc/text/Fmt.kt"],
    "tiny-ruby": ["lib/tiny_calc.rb", "lib/tiny_calc/fmt.rb"],
    "tiny-go": ["calc/calc.go", "main.go"],
    "tiny-php": ["src/Calc.php", "src/Fmt.php"],
    "tiny-rust": ["src/lib.rs", "src/fmt.rs", "src/main.rs"],
    "tiny-dart": ["lib/calc.dart", "lib/src/fmt.dart", "bin/tinycalc.dart"],
    "tiny-java": ["src/main/java/com/example/calc/Calc.java", "src/main/kotlin/com/example/calc/text/Fmt.kt"],
    "tiny-zig": ["src/calc.zig", "src/fmt.zig", "src/main.zig"],
    "tiny-ts": ["src/index.ts", "src/parse.ts", "bin/cli.ts"],
    "tiny-scala": ["src/main/scala/tiny/calc/Calc.scala", "src/main/scala/tiny/calc/Main.scala",
                   "src/main/scala/tiny/calc/text/Fmt.scala"],
    "tiny-c": ["src/lexer.c", "src/lexer.h", "src/parser.c", "src/parser.h", "src/eval.c", "src/eval.h", "src/main.c"],
    "tiny-cs": ["Calc.cs", "Fmt.cs"],
    "tiny-js": ["src/index.js", "src/parse.ts", "bin/cli.js"],
    "tiny-cpp": ["src/calc.cpp", "src/calc.h", "src/main.cpp"],
    "tiny-vue": ["src/calc.js", "src/components/SumBox.vue", "src/index.js"],
}
MANIFEST = "build.fake"          # the fake agent's own build file: never the one a profile names
OWN_TOOL = "fakebuild"           # a program of the agent's own recipe (its `tools`, run by its build): no profile's
OWN_FETCH = "fakefetch"          # the agent's own `fetch` command: no profile's
# tools every machine that runs these tests has: not stubbed
BASE_TOOLS = {"python3", "sh", "cc", "c++", "nm", "make", "mkdir", "rm"}
TESTS = ["test_one", "test_two"]
WRONG, RIGHT = "not a number!", "not a number"


def target_facts(target: str) -> dict:
    return tomllib.loads((ROOT / "profiles" / "targets" / target / "target.toml").read_text())["target"]


def lang_facts(lang: str) -> dict:
    return tomllib.loads((ROOT / "profiles" / "langs" / lang / "lang.toml").read_text())["source"]


def place_for_tests(glob: str) -> str:
    """A place for a test file that a target's first `test_globs` entry matches: `src/test/kotlin/**/*.kt` ->
    `src/test/kotlin/calc.kt`."""
    return glob.replace("**/", "").replace("*", "calc")


def modules(fixture: str) -> dict[str, list[str]]:
    """A module for each code file, named after it (`Calc`, `Lexer_h` where two files share a name)."""
    out: dict[str, list[str]] = {}
    stems = [Path(f).name.split(".")[0] for f in CODE[fixture]]
    for f, stem in zip(CODE[fixture], stems, strict=True):
        name = re.sub(r"\W", "_", stem).capitalize()
        if stems.count(stem) > 1:
            name += "_" + Path(f).suffix.lstrip(".")
        out[name] = [f]
    return out


# ------------------------------------------------------------------ what a good agent says of a repo and a target

def _cite(src: Path, name: str) -> list[str]:
    """A line of the repo that holds a package's name (`<file>:<line>`), as the lister cites it; none when the code
    writes it another way."""
    for p in sorted(f for f in src.rglob("*") if f.is_file() and "__pycache__" not in f.parts):
        try:
            lines = p.read_text().splitlines()
        except UnicodeDecodeError:
            continue
        for i, ln in enumerate(lines, 1):
            if name in ln:
                return [f"{p.relative_to(src).as_posix()}:{i}"]
    return []


def _packages(fixture: str) -> list[dict]:
    """The lister's answer: the first package the code (not its tests) uses is resolved, so the package steps run on
    every target; the others are dropped, each with its reason."""
    fx, src = FIXTURES[fixture], FIX / fixture
    used = sorted(fx["packages"] - fx["test_only"])
    out = []
    for name in sorted(fx["packages"]):
        row = {"name": name, "imports": [name], "at": _cite(src, name)}
        if used and name == used[0]:
            row.update(action="resolve", why="the code calls it: a package of the target takes its place")
        elif name in fx["test_only"]:
            row.update(action="drop", why="only the tests use it: they are translated to the target's own")
        else:
            row.update(action="drop", why="the fake agent writes the little the code takes from it by hand")
        out.append(row)
    return out


def _resolve(run: Run, name: str):
    """A package of the target in place of the old one, and its spike: a whole small project with the agent's own
    build file (on every target: tak fills no template)."""
    w, r = run.ws.current(), repo_of(run)
    entry = deps.packages(w)[name]
    write_json(deps.decision_path(w, name), {
        "dep": name, "category": "library", "strategy": "swap", "packages": [{"name": "fakepkg", "version": "1.0.0"}],
        "facade": False, "surface": [{"symbol": s["symbol"], "target": "x", "notes": ""} for s in entry["surface"]],
        "gaps": [], "io": "none", "env": [], "slice": None, "conventions": "",
        "rationale": "the fake resolver: the usual package for it"})
    sd = deps.spike_dir(w, name)
    main = sd / f"src/main{r.ext}"
    main.parent.mkdir(parents=True, exist_ok=True)
    main.write_text("fn main() {}\n")
    (sd / MANIFEST).write_text("fakepkg 1.0.0\n")


OLD_PROGRAM = ("cat > old-program <<'EOF'\n#!/bin/sh\ncase \"$1\" in *bad*) echo 'error: " + RIGHT + "'; exit 1;; esac\n"
               "echo 6\nEOF\nchmod +x old-program")


def _harness(run: Run):
    """The old program and the new one on the same cases. No tool of the old language is on the machine: a shell
    script stands for the old program; the new one prints a wrong message at first (planted)."""
    dt = run.ws.tak / "difftest"
    write_json(dt / "config.json", {"corpus_none_reason": "the small repo has only hand-written cases",
                                    "source_build": OLD_PROGRAM, "target_build": "",
                                    "programs": {"calc": {"source": "old-program", "target": "bin/program"}}})
    write(run.ws, "bin/program", f"#!/bin/sh\ncase \"$1\" in *bad*) echo 'error: {WRONG}'; exit 1;; esac\necho 6\n")
    os.chmod(run.ws.target / "bin/program", stat.S_IRWXU)
    for i, arg in enumerate(["1,2,3", "6", "2,4", "5,1", "bad"]):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "args": [arg]})
    run.tak("verify", "harness")


def repo_for(fixture: str, target: str) -> Repo:
    fx, t = FIXTURES[fixture], target_facts(target)
    ext, mods = t["exts"][0], modules(fixture)
    files = {m: [f"src/{m.lower()}{ext}"] for m in mods}
    wiring = {"ROOT": [MANIFEST, f"src/root{ext}"]}
    code = set(CODE[fixture])
    every = sorted(p.relative_to(FIX / fixture).as_posix() for p in (FIX / fixture).rglob("*")
                   if p.is_file() and "__pycache__" not in p.parts)
    exts = tuple(e for lg in (fx["lang"], *fx.get("also", ())) for e in lang_facts(lg)["exts"])

    def role(f: str) -> tuple[str, str]:
        if f == fx["test_file"]:
            return "test", "its tests"
        if f in code or f.endswith(exts) and not (FIX / fixture / f).read_text().strip():
            return "migrate", "the calculator's code"
        return "build", "builds, runs or describes the old program"

    units = list(files)
    return Repo(
        fixture, f"{fx['lang']}-{target}",
        roles={"entries": [{"path": f, "role": role(f)[0], "reason": role(f)[1], "confidence": "high"} for f in every]},
        suites={"suites": [{"path": fx["test_file"], "lang": fx["lang"], "drives": "api", "strategy": "translate",
                            "reason": "unit tests of the calculator's functions", "confidence": "high"}]},
        packages=_packages(fixture), files=files, wiring=wiring,
        plans={"ROOT": {"target_module": "", "integration_files": wiring["ROOT"]},
               **{m: {"target_module": fs[0], "owned_files": fs} for m, fs in files.items()}},
        bad_unit=units[0], tests={f"t.{slug(fx['test_file'])}": (place_for_tests(t["test_globs"][0]), TESTS)},
        failing=TESTS[1], owner=lambda key: units[-1] if key.startswith("diff:") else units[0],
        harness=_harness, wrong=WRONG, right=RIGHT, resolve=_resolve, ext=ext, manifest=MANIFEST, source=sh_source,
        own_tool=OWN_TOOL, fetch=OWN_FETCH)


# ------------------------------------------------------------------ the answers only a run of a real pair asks for

def bridge_writer(run: Run, a, u):
    """The pair's rules, composed from the two languages' cards: the template's headings, no runnable example."""
    from tak.phases.analyze import drafts
    d = drafts.bridge_dir(run.ws)
    d.mkdir(parents=True, exist_ok=True)
    (d / "RULES.md").write_text("# Bridge rules\n\n" + "".join(
        f"## {h}\n- the fake bridge-writer: as the two languages' cards say\n\n" for h in drafts.template_headings()))
    run.tak("verify", "bridge")


def tool_name(name: str) -> bool:
    """A word that can be a program's name: two letters or more, none of the shell's signs (`f` and
    `$(readlink -f $(command` are pieces of a shell command, not programs)."""
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9+._-]+", name))


def env_installer(run: Run, a, u):
    """Installs a tool as a wrapper of the fake toolchain; of a name that can be no program's it says so, as a good
    agent would (its check then fails: the name is not on PATH)."""
    import sys

    from conftest import FAKE

    from tak.run import env
    w, uid = run.ws.current(), u["id"]
    bin_ = env.prefix(w) / uid.split(".")[1] / "bin"
    bin_.mkdir(parents=True, exist_ok=True)
    out = []
    for t in env.unit(w, uid)["tools"]:
        if not tool_name(t["tool"]):
            out.append({"tool": t["tool"], "commands": [], "why": "no tool has this name: it is a piece of a shell "
                                                                 "command, not a program to install"})
            continue
        p = bin_ / t["tool"]
        p.write_text(f"#!/bin/sh\nexec {sys.executable} {FAKE}/faketest.py \"$@\"\n")
        p.chmod(0o755)
        out.append({"tool": t["tool"], "commands": [f"write {p}"], "source": "tests/fake_pair", "version": "0.1",
                    "path": [str(bin_)], "check": f"command -v {t['tool']}"})
    write_json(env.answer_path(w, uid), {"tools": out})
    run.tak("verify", "env", uid.split(".", 1)[1], ok=all(x.get("check") for x in out))


def materials_writer(run: Run, a, u):
    """The package's description in the target's build file (unit `manifest`: only where the profile says the build
    file holds it, and the file is there): the small repo has none to copy, and the target must still build."""
    assert u["id"] == "manifest", u
    run.tak("verify", "materials", "manifest")


PAIR_ANSWERS = {**ANSWERS, ("analyze", "bridge-writer"): bridge_writer, ("env", "env-installer"): env_installer,
                ("materials", "materials-writer"): materials_writer}


# ------------------------------------------------------------------ the known breaks and their bypasses

# every fake tool writes its name in the run's book of calls (TAK_STUB_LOG): a profile's tool must never be called
STUB = ('#!/bin/sh\n[ -n "$TAK_STUB_LOG" ] && echo "$(basename "$0") $*" >> "$TAK_STUB_LOG"\n'
        'echo "fake tool: $0 is a stub of the pair smoke" >&2\nexit 1\n')
OWN = '#!/bin/sh\n[ -n "$TAK_STUB_LOG" ] && echo "$(basename "$0") $*" >> "$TAK_STUB_LOG"\nexit 0\n'
# Expected failures for language-pair smoke tests; none currently listed.
KNOWN: list[Break] = []


# ------------------------------------------------------------------ the runs

def _commands(t: dict) -> list[str]:
    """A target's commands whose first word the kit (or a reader) takes for a tool."""
    return [c for c in (t.get("check"), t.get("test"), t.get("fmt_fix"), (t.get("symbols") or {}).get("cmd")) if c]


def _first_word(cmd: str) -> str:
    """The test's own guess at the program a command starts with (`rustfmt`, `prettier`): only to choose the stubs
    of this test. The kit reads no command's words for a program: its tools are named by a recipe."""
    import shlex
    try:
        words = shlex.split(cmd)
    except ValueError:
        words = cmd.split()
    return next((w for w in words if "=" not in w and tool_name(w)), "")


@functools.cache
def kit_tools() -> frozenset[str]:
    """Every program the kit's profiles name: each `tools` list, and the first word of each target's build, test,
    format and symbols command (`rustfmt`, `prettier`: not every profile lists them)."""
    out: set[str] = set()
    for f in sorted((ROOT / "profiles").glob("*/*/*.toml")):
        d = tomllib.loads(f.read_text())
        for table in (d.get("source"), d.get("target")):
            if isinstance(table, dict):
                out |= set(table.get("tools") or []) | {_first_word(c) for c in _commands(table)}
    return frozenset(n for n in out if tool_name(n))


def stub_names(fixture: str, target: str) -> list[str]:
    """The tools this pair's profiles name that a machine may or may not have: the `tools` of both sides, and every
    program of the kit's profiles that a command of the target calls (also the profile's install step of a spike,
    a draft the recipe replaces: if tak ran it, the book of calls shows it)."""
    fx, t = FIXTURES[fixture], target_facts(target)
    names = set(t.get("tools") or [])
    for lg in (fx["lang"], *fx.get("also", ())):
        names |= set(lang_facts(lg).get("tools") or [])
    for cmd in (*_commands(t), t.get("spike_install") or ""):
        names |= set(re.findall(r"[A-Za-z0-9][A-Za-z0-9+._-]+", cmd)) & kit_tools()
    return sorted(n for n in names if n not in BASE_TOOLS and tool_name(n))


def _init(tmp_path, monkeypatch, repo: Repo, target: str, mode: str):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for n in stub_names(repo.name, target):
        (stubs / n).write_text(STUB)
        (stubs / n).chmod(0o755)
    for n in (OWN_TOOL, OWN_FETCH):
        (stubs / n).write_text(OWN)
        (stubs / n).chmod(0o755)
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("TAK_STUB_LOG", str(tmp_path / "calls.log"))
    monkeypatch.setenv("TAK_PROFILES_DIR", str(ROOT / "profiles"))        # the kit's own profiles, for a child too
    w = make_ws(tmp_path, repo.name, repo.pair, sets=(f"hints={mode}", *RUN_SETS), docs=None, kit_profiles=True,
                analyzed=False, config={"acceptance": {"kind": "off"}})  # acceptance cases: their own tests
    write_docs(w.source_docs, modules(repo.name), repo.name)             # CodeWiki: a tool, not a hint
    return w


def test_the_table_has_every_language_and_every_target():
    """A new profile with no row here is a language no whole run walks through."""
    langs = {d.name for d in (ROOT / "profiles" / "langs").iterdir() if (d / "lang.toml").is_file()}
    with_repo = {x["lang"] for x in FIXTURES.values()} | {lg for x in FIXTURES.values() for lg in x.get("also", ())}
    assert langs - with_repo == {"asm", "_template"}                    # asm is never translated: it stays
    assert {f for f, _ in PAIRS} == set(FIXTURES) == set(CODE)
    targets = {d.name for d in (ROOT / "profiles" / "targets").iterdir() if (d / "target.toml").is_file()}
    assert {t for _, t in PAIRS} == targets
    for f, files in CODE.items():
        assert all((FIX / f / x).is_file() for x in files), f


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("fixture,target", PAIRS, ids=[f"{FIXTURES[f]['lang']}-{t}:{f}" for f, t in PAIRS])
def test_a_run_of_a_pair_goes_to_the_end(fixture, target, mode, tmp_path, monkeypatch):
    repo = repo_for(fixture, target)
    name = f"{repo.pair}:{mode}"
    ws = _init(tmp_path, monkeypatch, repo, target, mode)
    run = Run(ws, name, KNOWN, PAIR_ANSWERS, AFTER, briefs={}, info=repo)
    drive(run)
    from tak.run import trust
    # a unit taken with its check failing is a measure that never ran: the fake agent's answers are right, and each
    # error it plants is mended on the next try
    for x in trust.lines(ws):
        if x["action"] == "accepted":
            run.hit(x["phase"], f"silent mismeasure: {x['unit']} was taken with its check failing: "
                                f"{x.get('why') or x.get('errors')}")
    assert run.briefs
    for k, b in run.briefs.items():
        assert_no_mold(b, k)
        assert "`tak " in b, f"{k}: the brief names no command to hand in the answer"
        if mode == "off":
            assert "## Hints" not in b, k
    rep = (ws.root / "REPORT.md").read_text()
    assert ("Hints: off" in rep) == (mode == "off")
    if mode == "on":                         # the kit's own notes reached the agents: the target's rulebook
        assert any("## Hints" in b and "rules.files" in b for k, b in run.briefs.items() if k.startswith("plan:")), \
            sorted(run.briefs)
    steps = " ".join(run.steps)
    assert "['gate']" in steps, f"the planted build error of the wiring was never sent back: {run.steps}"
    first = next(i for i, s in enumerate(run.steps) if s.startswith("implement:workflow:implement:"))
    assert any(repo.bad_unit in s for s in run.steps[first + 1:] if s.startswith(("implement:workflow:implement:",
                                                                                     "implement:workflow:buildfix:"))), \
        "the unit's planted build error was never sent back"
    assert any(x["phase"] == "review" and x["unit"] == "unreviewed" for x in trust.lines(ws)), "review skipped"
    unm = {x["unit"] for x in trust.lines(ws) if x["action"] == "not_measured"}
    if mode == "off":                        # no profile: the measures that read one say they cannot run; the
        assert {"stub", "forbidden"} <= unm and "definitions" not in unm, unm   # parser is kept: items are read
        assert "Measures that cannot run on this target" in rep
    res = read_json(ws.tak / "tests" / f"results_{ws.state['testfix']['round']}.json")
    assert res["total"] == len(TESTS) and res["failed"] == 0, res
    missing = {b.id for b in KNOWN if not b.repos or name in b.repos} - set(run.seen)
    assert not missing, f"known breaks that did not happen on {name} (fixed? delete their lines from KNOWN): {missing}"
    # Use recipe commands exclusively, including commands whose errors would otherwise be swallowed.
    calls = (tmp_path / "calls.log").read_text().splitlines() if (tmp_path / "calls.log").exists() else []
    called = {c.split()[0] for c in calls}
    assert called <= {OWN_TOOL, OWN_FETCH}, f"{name}: tak ran a profile's tool: {sorted(called - {OWN_TOOL, OWN_FETCH})}"
    assert OWN_TOOL in called, f"{name}: the recipe's own build never ran: {called}"
    if (ws.tak / "deps" / "build").is_dir():                         # a spike was built: with the recipe's fetch
        assert OWN_FETCH in called, f"{name}: the recipe's own fetch never ran before a spike's build: {called}"
