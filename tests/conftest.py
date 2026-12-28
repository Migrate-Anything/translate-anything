import atexit
import contextlib
import json
import keyword
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

import pytest
import tomllib

pytest.register_assert_rewrite("helpers")   # the helpers in tests/helpers/ assert too: show their values

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tak.core import syntax as _syntax

if not (_ts := _syntax.available())[0]:      # tak reads code with it; the suite tests that reading
    pytest.exit(f"the suite needs a working tree-sitter: {_ts[1]} "
                "(or uv run --with 'tree-sitter<0.26' --with 'tree-sitter-language-pack<0.9' pytest ...)", returncode=4)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FIX = HERE / "fixtures"
FAKE = HERE / "fake_pair"
collect_ignore = ["fixtures"]   # fixture repos have their own (source-language) tests
_C = tomllib.loads((ROOT / "profiles" / "langs" / "c" / "lang.toml").read_text())["source"]


def _inline(v) -> str:
    """A value as TOML (an inline table for a dict): the fake profiles copy a real profile's `lexical` table."""
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {_inline(x)}" for k, x in v.items()) + " }"
    if isinstance(v, list):
        return "[" + ", ".join(_inline(x) for x in v) + "]"
    if isinstance(v, bool):
        return "true" if v else "false"
    return json.dumps(v)



LANG_BASE = f"""
[source]
lang = "c"
exts = [".c", ".h"]
tests = ["tests/**/*.c"]
import_exts = [".h"]
keywords = {json.dumps(_C["keywords"])}
system_decls = {json.dumps(_C["system_decls"])}
stdlib = {json.dumps(_C["stdlib"])}
native_build = "cc"
import_scanner = "c_include"
lexical = {_inline(_C["lexical"])}

[syntax]
grammar = "c"
"""
LANG = LANG_BASE + "".join(f"[[source.embedded]]\nexts = {json.dumps(e['exts'])}\ntool = {json.dumps(e['tool'])}\n"
              f"detect = {json.dumps(e['detect'])}\n" for e in _C["embedded"])
_RT = tomllib.loads((ROOT / "profiles" / "targets" / "rust" / "target.toml").read_text())["target"]
_RL = tomllib.loads((ROOT / "profiles" / "langs" / "rust" / "lang.toml").read_text())["source"]   # what Rust is
TARGET = f"""
[target]
lang = "rust"
exts = [".rs"]
lexical = {_inline(_RL["lexical"])}
manifest = "Cargo.toml"
check = "{sys.executable} {FAKE}/fakecheck.py"
diagnostics = "cmd:{sys.executable} {ROOT}/profiles/targets/rust/runner/cargo.py build"
test_build = "true"
test = "{sys.executable} {FAKE}/faketest.py"
test_parser = "cmd:{sys.executable} {ROOT}/profiles/targets/rust/runner/nextest.py results"
test_list = {{ cmd = "{sys.executable} {FAKE}/faketest.py --list {{scope}}", parser = "junit_list" }}
stub_markers = ["todo!("]
forbidden = ['\\bunsafe\\b']
red_flags = {{ unsafe = '\\bunsafe\\b', unwrap = '\\.unwrap\\(\\)' }}
test_globs = ["**/tests/**/*.rs"]
gitignore = ["/target"]
tool_build = "if [ -f {{dir}}/build.sh ]; then sh {{dir}}/build.sh {{target_dir}}; else test -f {{dir}}/gen.py; fi"
tool_run = "{sys.executable} {{dir}}/gen.py"
gen_out_ext = "rs"
generator = {{ hook = "gets a build.rs that includes each `{{out}}` made by {{gen_pkg}}", hook_file = "build.rs" }}
manifest_names = {json.dumps(_RT["manifest_names"])}
manifest_name_fold = "-"
layout = {{ {", ".join(f"{k} = {json.dumps(v)}" for k, v in _RT["layout"].items())} }}
grammar_tools = ["re2c", "grmtools", "lalrpop"]
tool_archive = "{{target_dir}}/native/{{name}}/*.a"
pkg_word = "crate"
spike_template = '''
[package]
name = "{{name}}"
version = "0.0.0"
edition = "2021"

[dependencies]
{{deps}}
'''
crate_use_regex = '(?<![\\w:]){{crate}}::'
lockfile = "Cargo.lock"
std_only_rule = "fake: std only"
std_only_native = "fake: the build script runs the compiler itself"

[target.packages]
reader = "json"
files = ["Cargo.toml", "Cargo.lock"]
cmd = "{sys.executable} {ROOT}/profiles/targets/rust/packages/cargo.py --skip target"
"""
_PY = tomllib.loads((ROOT / "profiles" / "langs" / "python" / "lang.toml").read_text())["source"]
PY_SOURCE = f"""
[source]
lang = "python"
exts = [".py"]
keywords = {json.dumps(keyword.kwlist)}
tests = ["tests/**/*.py", "**/test_*.py"]
import_scanner = "python_ast"
lexical = {_inline(_PY["lexical"])}
import_form = "dotted"
import_roots = ["src/"]
import_exts = [".py", ".pyi"]
index_stem = "__init__"
probe_run = "{sys.executable} {{file}}"
run_env = {{ PYTHONHASHSEED = "0" }}
setup_error = '^(?:ModuleNotFoundError|ImportError): '
skip_dirs = ["venv", "build"]
dev_words = ["dev", "test", "lint", "doc"]
manifest_deps = {_inline(_PY["manifest_deps"])}

[source.import_aliases]
yaml = "PyYAML"
"""
CPP_SOURCE = f"""
[source]
lang = "cpp"
exts = [".cpp", ".hpp"]
keywords = ["class", "if", "for", "while", "return", "namespace", "template"]
tests = ["tests/**/*.cpp"]
tools = ["c++"]
import_scanner = "c_include"
lexical = {_inline(_C["lexical"])}
stdlib = ["string"]

[syntax]
grammar = "cpp"
"""
BOUNDARY = """
[boundary]
summary = "callers link C symbols"
build_types = ["rlib", "staticlib"]
unsafe_allowed_in = ["src/ffi/**"]
keep_globs = ["*.h"]
export_check = "nm -g -P --defined-only {artifact}"
artifact = "release/lib{package}.a"
missing_symbol_regex = "undefined reference to [`']([A-Za-z_]\\\\w*)'"
caller_langs = ["c"]
link_defined = "nm -g -P --defined-only {obj}"
link_undefined = "nm -g -P --undefined-only {obj}"
object_globs = ["*.o", "*.obj"]
object_side_dirs = [".libs"]
depfiles = ["{obj}.d", "{objdir}/{stem}.d", "{srcdir}/.deps/{stem}.Po", "{srcdir}/.deps/{stem}.Plo"]
compile_db = ["compile_commands.json", "*/compile_commands.json"]
debug_hint = "fake: build with -g"
debug_flags = "-g"
layout_dump = "llvm-dwarfdump --debug-info --show-children {obj}"
probe = "probe.c"
object_info = "llvm-dwarfdump --debug-info -r 0 --debug-line {obj}"
layout_reader = "cmd:python3 -I {dir}/dwarf.py layout"
probe_reader = "cmd:python3 -I {dir}/dwarf.py probe"
object_info_reader = "cmd:python3 -I {dir}/dwarf.py sources"
crates = ["libc"]
std_only = "fake: core::ffi, malloc declared by hand"
snippet_build = "cc -o {tmp}/probe {file} {flags}"
snippet_run = "{tmp}/probe"
snippet_compile = "cc -c {file} {flags}"
snippet_object = "{tmp}/{stem}.o"
snippet_sanitize = "-fsanitize=address -fno-omit-frame-pointer -g"
sanitize_report = "^==\\\\d+==ERROR: (?:AddressSanitizer|LeakSanitizer)"
thread_start = "\\\\bpthread_create\\\\s*\\\\("
library_globs = ["lib*.so", "lib*.so.*"]
library_exports = "nm -D -P --defined-only {artifact}"
library_needs = '''readelf -d {artifact} | sed -n 's/.*(NEEDED).*\\[\\(.*\\)\\]/\\1/p' '''
library_always = ["ld-linux*"]
library_load = "cc -o {tmp}/load {dir}/load.c -ldl && {tmp}/load {artifact}"
library_fix = "fake: link with cc -static-libgcc"
library_hide = "fake: a version script"
base_library = "the C library"
library_imports = "nm -D -P --undefined-only {artifact}"
library_imports_runtime = ["pthread_*", "malloc"]
library_imports_groups = { "runs other programs" = ["exec*", "fork", "posix_spawn*"], "looks up functions at run time" = ["dlopen", "dlsym"] }
"""
# `--pair fake-dec-rust`: the fake C source with program-wide questions (tak/units/decisions.py)
DECISIONS = '''
[[decisions]]
id = "text"
ask = "Bytes or checked text?"
fact = "A char* is bytes."
look = "UTF-8 checks"

[[decisions]]
id = "alloc"
ask = "Can a caller give its own allocator?"
fact = "A struct of malloc/free pointers."
look = "allocator structs"
'''
# A card of an agent program with nothing but a command line (tak/driver/programs/harness.py): no reader, so how its agent
# ended is its exit code. `fake` takes the task as an argument and has names of its own for the kit's tiers and two of
# its efforts; `fake-stdin` takes the task on stdin and has no names (its agents run on the program's default model).
# `fake-claude` has Claude Code's reader: what the agent prints ($AGENT_PLAN `out`) is read as `claude -p` output (a
# usage limit, its reset).
# `fake-codex` has Codex's reader and names a model per tier: what the agent prints is read as `codex exec --json`.
# `fake-mini` has mini-swe-agent's reader: what the agent writes beside its log is read as its trajectory.
_AGENT_CLI = json.dumps(str(ROOT / "tests" / "helpers" / "agent_cli.py"))
FAKE_HARNESS = {"fake": f"""[harness]
program = {json.dumps(sys.executable)}
args = [{_AGENT_CLI}, "{{prompt}}", ["--model", "{{model}}"], ["--effort={{effort}}"], ["--toolset", "{{toolset}}"],
        "--ws", "{{ws}}", "--empty", ""]
[harness.models]
strong = "fake-strong"
mid = "fake-mid"
cheap = "fake-cheap"
[harness.efforts]
low = "low"
medium = "medium"
high = "high"
xhigh = "high"
max = "high"
""", "fake-stdin": f"""[harness]
program = {json.dumps(sys.executable)}
prompt = "stdin"
args = [{_AGENT_CLI}, "--cwd", "{{cwd}}"]
probe = [{_AGENT_CLI}, "--probe"]
""", "fake-claude": f"""[harness]
program = {json.dumps(sys.executable)}
reader = "claude_code"
args = [{_AGENT_CLI}, "{{prompt}}"]
probe = [{_AGENT_CLI}, "--probe", "{{prompt}}"]
""", "fake-codex": f"""[harness]
program = {json.dumps(sys.executable)}
reader = "codex"
args = [{_AGENT_CLI}, "{{prompt}}", ["--model", "{{model}}"]]
probe = [{_AGENT_CLI}, "--probe", "{{prompt}}"]
[harness.models]
strong = "gpt-fake-strong"
mid = "gpt-fake-mid"
cheap = "gpt-fake-cheap"
""", "fake-mini": f"""[harness]
program = {json.dumps(sys.executable)}
reader = "mini"
args = [{_AGENT_CLI}, "{{prompt}}", ["-m", "{{model}}"], "-o", "{{log}}.traj.json"]
probe = [{_AGENT_CLI}, "--probe", "{{prompt}}"]
"""}
# fake profiles: `--pair fake-rust` (a C source) and `--pair fake-py-rust`, both to a fake Rust target
_profiles = Path(tempfile.mkdtemp(prefix="tak-profiles-"))
atexit.register(shutil.rmtree, _profiles, True)              # one per test run: do not leave it in /tmp
for d, txt in {"langs/fake/lang.toml": LANG, "langs/fake-py/lang.toml": PY_SOURCE,
               "targets/rust/target.toml": TARGET, "targets/rust/RULEBOOK.md": "# fake rulebook\n",
               "targets/rust/prompts/plan.md": "- fake target rule\n",
               "bridges/fake-rust/RULES.md": "# fake bridge rules\n",
               "langs/fake/syntax.scm": (ROOT / "profiles" / "langs" / "c" / "syntax.scm").read_text(),
               "langs/fake-dec/lang.toml": LANG_BASE + DECISIONS,  # no generators: fake has them
               "langs/fake-dec/syntax.scm": (ROOT / "profiles" / "langs" / "c" / "syntax.scm").read_text(),
               "bridges/fake-dec-rust/RULES.md": "# fake bridge rules\n\n## Strings & bytes\n- char* is &[u8]\n",
               "bridges/fake-rust/prompts/plan.md": "- fake bridge rule\n",
               "langs/asm/lang.toml": (ROOT / "profiles" / "langs" / "asm" / "lang.toml").read_text(),
               # the fake Rust target's parser (its items: tak/testing/target/symbols.py Defs); no [source], so no source language
               "langs/rust/lang.toml": '[syntax]\ngrammar = "rust"\n',
               "langs/rust/syntax.scm": (ROOT / "profiles" / "langs" / "rust" / "syntax.scm").read_text(),
               "bridges/fake-py-rust/RULES.md": "# fake python bridge rules\n",
               "langs/fake-cpp/lang.toml": CPP_SOURCE,
               "langs/fake-cpp/syntax.scm": (ROOT / "profiles" / "langs" / "cpp" / "syntax.scm").read_text(), "bridges/fake-cpp-rust/RULES.md": "# fake c++ bridge rules\n",
               "boundaries/c-abi/boundary.toml": BOUNDARY, "boundaries/c-abi/RULES.md": "# fake c-abi rules\n",
               "boundaries/c-abi/hybrid.md": "# fake mixed build\n",
               "boundaries/c-abi/load.c": (ROOT / "profiles" / "boundaries" / "c-abi" / "load.c").read_text(),
               "boundaries/c-abi/probe.c": (ROOT / "profiles" / "boundaries" / "c-abi" / "probe.c").read_text(),
               "boundaries/c-abi/dwarf.py": (ROOT / "profiles" / "boundaries" / "c-abi" / "dwarf.py").read_text(),
               "bridges/_template/RULES.md": (ROOT / "profiles" / "bridges" / "_template" / "RULES.md").read_text(),
               # the kit's own grammar tool cards
               **{f"providers/{f.relative_to(ROOT / 'profiles' / 'providers')}": f.read_text()
                  for f in (ROOT / "profiles" / "providers").rglob("*") if f.is_file()},
               # the kit's own cards of agent programs (every `tak init` reads the run's), and two fake programs:
               # tests/helpers/agent_cli.py with one command line each, the task by an argument and by stdin
               **{f"harnesses/{f.relative_to(ROOT / 'profiles' / 'harnesses')}": f.read_text()
                  for f in (ROOT / "profiles" / "harnesses").rglob("*")
                  if f.is_file() and f.parent.name != "__pycache__"},    # a program's Python compiles a card's module
               **{f"harnesses/{k}/harness.toml": v for k, v in FAKE_HARNESS.items()},
               **{f"grammars/{f.relative_to(ROOT / 'profiles' / 'grammars')}": f.read_text()
                  for f in (ROOT / "profiles" / "grammars").rglob("*") if f.is_file()},
               # the kit's own build system profiles: they apply only where a build leaves their files
               **{f"builds/{f.relative_to(ROOT / 'profiles' / 'builds')}": f.read_text()
                  for f in (ROOT / "profiles" / "builds").glob("*/*") if f.is_file()}}.items():
    (_profiles / d).parent.mkdir(parents=True, exist_ok=True)
    (_profiles / d).write_text(txt)
os.environ["TAK_PROFILES_DIR"] = str(_profiles)
# never the user's registry (~/.tak/workspaces.json): it held 163 pytest folders, each protecting a fake source in
# every Claude session. Set before tak is imported (tak/run/registry.py reads it then); each test gets its
# own (_own_registry).
os.environ["TAK_REGISTRY"] = str(_profiles / "registry.json")
# a measure's command runs the measure itself, as a job of the run does: a test calls it in this process, with what
# the test put in place. tests/testing/test_measurewait.py sets the wait to test the process of its own.
os.environ["TAK_MEASURE_WAIT_S"] = "0"
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def _own_registry(monkeypatch, tmp_path):
    """Each test registers its workspaces in a registry of its own."""
    import tak.run.registry as mreg
    monkeypatch.setenv("TAK_REGISTRY", str(tmp_path / "registry.json"))
    monkeypatch.setattr(mreg, "REGISTRY", tmp_path / "registry.json")


_PROFILES_BACK: list[contextlib.ExitStack] = []     # the running test's way back to the suite's profiles


@pytest.fixture(autouse=True)
def _profiles_back():
    """Whatever profiles a test points the kit at (profiles_at), the next test reads the suite's own again."""
    with contextlib.ExitStack() as stack:
        _PROFILES_BACK.append(stack)
        try:
            yield
        finally:
            _PROFILES_BACK.pop()


def profiles_at(root: Path, kit: Path | None = None) -> Path:
    """For the rest of this test the kit reads the profiles of `root`, not the suite's fake ones (above); `kit`:
    what it takes for the kit's own folder too, as while a command reads a run's copy. The one place the tests
    set the folder; a second call in a test is undone first."""
    from tak.profiles import (
        folder,  # here, not at the top: the lines above point it at the suite's profiles
    )
    _PROFILES_BACK[-1].enter_context(folder.use(root, kit=kit))
    return root


@pytest.fixture
def kit_profiles(_profiles_back) -> Path:
    """The kit's own profiles, not the fake ones the other tests load."""
    return profiles_at(ROOT / "profiles")


@pytest.fixture(autouse=True)
def _no_advice_left():
    """Each test starts with no lint advice waiting for a receipt (tak/core/checks.py `_advice`, one per process): a
    test that found advice and wrote no receipt left it to the next test of its worker, whose first receipt then
    booked a line it never made (test_trust saw a `[forbidden]` line of another test once the tests were shared out
    among the workers in another order)."""
    from tak.core import checks
    del checks._advice[1:]
    checks._advice[0].clear()
    yield


@pytest.fixture(autouse=True)
def _no_codewiki_config(monkeypatch):
    """The CodeWiki installed on the machine is never asked its config or its flags (tak/driver/docs.py
    codewiki_config, _has_flag: 2 s a call, and the answer is the machine's): it answers "cannot tell" and "no
    flag", as does the bare name `codewiki` some tests set. A test sets `codewiki_bin` to a fake one."""
    from tak.core.util import find_tool
    from tak.driver import docs
    real = find_tool("codewiki", "TAK_CODEWIKI")
    monkeypatch.setattr(docs, "_CONFIG", {real: None} if real else {})
    monkeypatch.setattr(docs, "_FLAGS", {b: "" for b in (real, "codewiki") if b})


def pytest_configure(config):
    config.addinivalue_line("markers", "guard_restores: the test makes tak put back a frozen file (tak/driver/frozen.py)")


@pytest.fixture(autouse=True)
def _guard_net(request, tmp_path):
    """tak itself never writes a file no agent may change while a dispatch is open (tak/driver/frozen.py would put its
    own write back): a test whose dispatch records say tak put files back fails, unless it means to (`guard_restores`).
    Each hit is a write of tak's the freeze rules do not know of (it belongs in tak/core/owned.py), or a test that plays
    an agent doing what the guard forbids."""
    yield
    if request.node.get_closest_marker("guard_restores"):
        return
    hits = []
    for p in tmp_path.glob("**/.tak/**/dispatch/*/*.json"):
        try:
            rec = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and (rec.get("restored") or rec.get("restored_unsure") or rec.get("not_restored")):
            hits.append(f"{p.relative_to(tmp_path)}: {rec.get('restored') or rec.get('restored_unsure')}")
    assert not hits, "tak put back frozen files: " + "; ".join(hits[:5])


@pytest.fixture(autouse=True)
def _driver(monkeypatch):
    """Every test is one driver run, so dispatch records do not depend on the real parent process."""
    monkeypatch.setenv("TAK_DRIVER_RUN", "test")


@pytest.fixture(autouse=True)
def _master_program(monkeypatch):
    """The agent that owns a fix loop is always a process of its own (tak/phases/common/fixloop.py), started with the run's
    card: on a run of the Workflow route that is Claude Code's. Here such a run's job starts the fake program
    (the card `fake`), as a run on the process route does with its own."""
    from tak.driver import swarm
    from tak.driver.programs import harness
    real = swarm.card_of

    def card_of(w):
        if (w.top.config.get("harness") or harness.DEFAULT) == harness.DEFAULT:
            return harness.load(str(_profiles / "harnesses" / "fake"))      # by its folder: a test may run on the
        return real(w)                                                     # kit's own profiles, which have no such card
    monkeypatch.setattr(swarm, "card_of", card_of)


@pytest.fixture(autouse=True)
def _profile_recipes(monkeypatch):
    """The fake profiles' commands stand as the recipe of these tests (tak/run/recipe.py: no recipe-writer unit);
    the tests of recipes and the hints-off smoke turn the unit on (tests/core/test_recipe.py)."""
    import tak.run.config as mcfg
    monkeypatch.setitem(mcfg.DEFAULT_CONFIG["rules"], "recipe", "profile")


@pytest.fixture(autouse=True)
def _no_early_measure(monkeypatch):
    """The agent that builds the measure is sent a first time beside the phases that plan and write the new code
    (tak/phases/measure/step_measure.py `early`), a process of its own that no step of `tak next` waits for: a thing most flows
    here are not about, and one that would leave a process running in each. Off here; the tests of that send turn it
    on (tests/testing/test_measuring.py)."""
    import tak.run.config as mcfg
    monkeypatch.setitem(mcfg.DEFAULT_CONFIG["measure"], "early", False)


def hand_in(w, label, lost=(), words=None):
    """What the agents of a workflow do when they return, then the driver's next `tak next`: every unit not in `lost`
    hands in its words with `tak say` (`words`: {unit: {"summary", "blockers", "hints_ignored"}}; a summary "ok" for
    the others), and the dispatch is closed from what is on the disk. On the process route its job closes it, its
    agents the fake program (helpers/actions.py run_swarm). Gives the closed record."""
    from tak.driver import dispatch
    rec = dispatch.load(w, label)
    for u in rec["units"] if rec["status"] == "running" else []:
        if u not in lost:
            dispatch.say(w, rec["phase"], u, (words or {}).get(u) or {"summary": "ok"})
    if dispatch.by_job(rec) and rec["status"] == "running":        # the process route: its job closes it
        from helpers.actions import run_swarm
        return run_swarm(w, rec, lost)
    return dispatch.close(w, rec)


def report_open(w):
    """Every workflow still out returned, each of its agents with its words handed in (in a split repo, those of the
    module at work too). Not the agents at work beside the phases (tak/driver/side.py): the driver waits for none of
    them, so a step of `tak next` does not bring them back (`side_back` does)."""
    from tak.run import dispatched
    w._state = None
    for x in w.top.current().both() if w.module is None else [w]:
        for rec in dispatched.open_dispatches(x):
            if not rec.get("side"):
                hand_in(x, rec["label"])


def side_back(w, lost=(), words=None, seconds=60):
    """The agents at work beside the phases come back: each unit not in `lost` hands in its words, and the lane's
    job (a process of its own, the fake program its agents) closes the dispatch. Gives the closed records."""
    import time

    from tak.driver import dispatch, side
    out = []
    for x, rec in side.lanes(w):
        for u in rec["units"]:
            if u not in lost:
                dispatch.say(x, rec["phase"], u, (words or {}).get(u) or {"summary": "ok"})
        end = time.time() + seconds
        while time.time() < end and dispatch.load(x, rec["label"])["status"] == "running":
            side.ensure(w)
            time.sleep(0.05)
        out.append(dispatch.load(x, rec["label"]))
        assert out[-1]["status"] != "running", f"the lane {rec['label']} did not close in {seconds} s"
    return out


def rows_known(a):
    """Every unit a workflow sends out has a check in the one table of unit kinds (tak/phases/table.py): a new kind of
    unit without one could not be checked for an agent that returned without its verify step. Every helper that plays
    `tak next` calls this, so the fake whole runs fail on such a unit."""
    from helpers.actions import args_of, as_workflow
    a = as_workflow(a)          # the process route's job: the same units
    if a.get("action") != "workflow":
        return a

    from tak.phases import table
    args = args_of(a)
    for u in args["units"]:
        table.check_of(args["phase"], u["id"])
        kind = table.brief_of(args["phase"], u["id"])
        # the unit is of a kind with a brief, and goes out with a word and a role the kind names
        assert kind is not None and (u["kind"], u["agent"]) in kind.sent, (args["phase"], u, kind and kind.sent)
        # what fills the holes of the agent's task (tak/driver/task.py): a value that is no string leaves its hole
        assert all(isinstance(u.get(k), str) for k in ("id", "kind", "agent")), u
    return a


def ws_of(a):
    """The workspace a workflow action was sent from (in a split repo, the module at work), from its script."""
    from helpers.actions import args_of

    from tak.run.ws import Workspace
    return Workspace.locate(args_of(a)["ws"]).current()


def drop_materials(w):
    """The materials step with the fixture's non-code files dropped (tests/source/test_materials.py tests the step)."""
    from tak.cli import main
    from tak.core.util import write_json
    assert w.state["phase"] == "materials"
    from tak.source import materials
    write_json(materials.plan_path(w), {"entries": [{"path": f["path"], "verdict": "drop", "reason": "test"}
                                                    for f in materials.inventory(w)["files"]]})
    assert main(["verify", "materials", "plan", "--ws", str(w.root)]) == 0
    w.write_receipt("materials", "manifest", True, {})       # package metadata: left as the scaffold wrote it
    w._state = None


def analysis(w, roles: list[dict], suites: list[dict] | None = None, libraries: list[dict] | None = None):
    """A verified analysis with this answer, unchecked (tests/source/test_analyze.py tests the checks)."""
    from tak.core.util import write_json
    from tak.source import analyze
    write_json(analyze.base.roles_path(w), {"found": [], "entries": [{"reason": "test", "confidence": "high", **e}
                                                                     for e in roles]})
    write_json(analyze.base.tests_path(w), {"suites": suites or []})
    write_json(analyze.base.libraries_path(w), {"libraries": libraries or []})
    w.write_receipt("analyze", "analyze", True, {})
    return w


def skip_analyze(w):
    """The analysis counts as approved with no answer, so the rules stand in (tests/source/test_analyze.py tests it)."""
    w.state["analyze"] = {"approved": True, "mode": "test"}
    w.state["phase"] = "docs"
    w.save()
    return w


SMALL = ("max_attempts=2", "difftest.min_cases=5")     # the fake repos' harnesses are small


def make_ws(tmp_path: Path, fixture: str | None = "tiny-c", pair: str = "fake-rust", *, sets=SMALL, args=(),
            docs: bool | str | None = True, files: dict | None = None, src: str | None = None, reshape=None,
            kit_profiles: bool = False, analyzed: bool = True, config: dict | None = None):
    """A workspace made by `tak init` in tmp_path/out, of a copy of the fixture repo `fixture` (None: `files` only)
    in tmp_path/`src` (default: the fixture's name), with `files` ({path: text}) written into it. `docs`: the
    CodeWiki docs copied in (True: the fixture's own `<fixture>-docs`, a name: that folder, None: none).
    `reshape`: (fn of the source, fn of the docs), run on each copy. `kit_profiles`: on the kit's own profiles, not
    the fake ones. `analyzed`: the analysis approved with no answer (skip_analyze). `config`: keys set into the
    run's config and saved."""
    from tak.cli import main
    from tak.run.ws import Workspace
    if kit_profiles:
        profiles_at(ROOT / "profiles")
    repo = tmp_path / (src or fixture)
    if fixture:
        shutil.copytree(FIX / fixture, repo, ignore=shutil.ignore_patterns("__pycache__"))
    for rel, text in (files or {}).items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    if reshape:
        reshape[0](repo)
    assert main(["init", str(repo), "--pair", pair, "--out", str(tmp_path / "out"), *args,
                 *(x for kv in sets for x in ("--set", kv))]) == 0
    w = Workspace(tmp_path / "out")
    if docs:
        shutil.copytree(FIX / (f"{fixture}-docs" if docs is True else docs), w.source_docs)
        if reshape:
            reshape[1](w.source_docs)
    if config:
        configure(w, **config)
    return skip_analyze(w) if analyzed else w


def configure(w, **sections):
    """These keys of the run's config set (each replaces what was there), and saved."""
    w.state["config"].update(sections)
    w.save()
    return w


@pytest.fixture
def ws(tmp_path):
    return make_ws(tmp_path)


CORE = ("lexer.c", "lexer.h", "parser.c", "parser.h", "eval.c", "eval.h")
MOD_MAKEFILE = ("CC ?= cc\nSRC = src/core/lexer.c src/core/parser.c src/core/eval.c\n"
                "tinycalc: $(SRC) src/cli/main.c\n\t$(CC) -O2 -o $@ $(SRC) src/cli/main.c\n"
                "test_eval: $(SRC) tests/test_eval.c\n\t$(CC) -O2 -o $@ $(SRC) tests/test_eval.c\n"
                "check: test_eval\n\t./test_eval\n")


def mod_path(p: str) -> str:
    """A tiny-c path in tiny-c with folders (the `mws` fixture)."""
    return p.replace("src/main.c", "src/cli/main.c") if "main.c" in p else p.replace("src/", "src/core/")


def reshape_tiny_c(src: Path) -> None:
    """tiny-c with folders, so it can be split into modules (a folder is the smallest piece of a module):
    src/core/ (lexer, parser, evaluator) and src/cli/main.c."""
    (src / "src" / "core").mkdir()
    (src / "src" / "cli").mkdir()
    for f in CORE:
        (src / "src" / f).rename(src / "src" / "core" / f)
    main = (src / "src" / "main.c").read_text()
    (src / "src" / "cli" / "main.c").write_text(re.sub(r'#include "(\w+\.h)"', r'#include "../core/\1"', main))
    (src / "src" / "main.c").unlink()
    t = src / "tests" / "test_eval.c"
    t.write_text(t.read_text().replace('"../src/', '"../src/core/'))
    (src / "Makefile").write_text(MOD_MAKEFILE)


@pytest.fixture
def mws(tmp_path):
    """tiny-c with folders (src/core/, src/cli/): the fixture of a repo split into modules."""
    return make_ws(tmp_path, reshape=(reshape_tiny_c, reshape_tiny_c_docs))


def reshape_tiny_c_docs(docs: Path) -> None:
    for f in docs.rglob("*.json"):
        f.write_text(re.sub(r'src/[\w.]+\.[ch]\b', lambda m: mod_path(m.group(0)), f.read_text()))


@pytest.fixture
def pyws(tmp_path):
    return make_ws(tmp_path, "tiny-py", "fake-py-rust")
