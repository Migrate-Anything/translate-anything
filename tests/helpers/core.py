"""Helpers of test_core.py that other test files use too."""

import json
from pathlib import Path

import tomllib

KIT = Path(__file__).resolve().parents[2] / "profiles"


def lex(lang: str) -> dict:
    """The comment and string table of a kit language profile (the kit itself holds none: tak/core/lexical.py)."""
    return tomllib.loads((KIT / "langs" / lang / "lang.toml").read_text())["source"]["lexical"]


def lang_of_folder(name: str, folder: Path | None):
    """The parser rules of a language whose lang.toml is in folder (tak/core/syntax.py)."""
    from tak.core import syntax
    table: dict = {}
    if folder and (folder / "lang.toml").is_file():
        try:
            table = tomllib.loads((folder / "lang.toml").read_text()).get("syntax", {})
        except tomllib.TOMLDecodeError:
            table = {}
    return syntax.load(name, folder, table)


def commit_all(repo: Path, message: str, tag: str | None = None) -> str:
    """Every file git's ignore rules do not leave out, committed (a test's repo; the target repo's commits go
    through tak/testing/target/tfiles.py `snapshot`)."""
    from tak.core import git
    git.ensure_repo(repo)
    with git.writing(repo):
        git.git(repo, "add", "-A")
        return git.commit_staged(repo, message, tag)


def read_with(script: str, stream: str, mode: str = "results") -> dict:
    """A runner's output read by the kit's reader script beside a profile (profiles/<script>), as a round reads it."""
    import sys

    from conftest import ROOT

    from tak.run import recipe
    got, why = recipe.run_reader(f"{sys.executable} {ROOT}/profiles/{script} {mode}", stream)
    assert got is not None, why
    return recipe.from_common(got) if mode == "results" else got


def read_nextest(stream: str) -> dict:
    return read_with("targets/rust/runner/nextest.py", stream)


def read_cargo(ws, stream: str) -> list[dict]:
    """cargo's JSON build messages read by the Rust profile's reader script, in the target's root, as a build reads
    them (tak/run/build.py parse_by_command)."""
    import sys

    from conftest import ROOT

    from tak.run import build
    return build.parse_by_command(ws, f"{sys.executable} {ROOT}/profiles/targets/rust/runner/cargo.py build", stream,
                                  "")


def read_gotest(stream: str) -> dict:
    return read_with("targets/go/runner/gotest.py", stream)


def _nextest_stream():
    nx = lambda b: {"nextest": {"crate": "c", "test_binary": b}}
    return "\n".join(json.dumps(o) for o in [
        {"type": "suite", "event": "started", "test_count": 4, **nx("a")},
        {"type": "test", "event": "started", "name": "c::a$ok"},
        {"type": "test", "event": "ok", "name": "c::a$ok"},
        {"type": "test", "event": "started", "name": "c::a$skip1"},                 # #[ignore]: started alone
        {"type": "test", "event": "started", "name": "c::a$skip2"},
        {"type": "test", "event": "ignored", "name": "c::a$skip2"},
        {"type": "test", "event": "started", "name": "c::a$bad"},
        {"type": "test", "event": "failed", "name": "c::a$bad"},
        {"type": "suite", "event": "failed", "passed": 1, "failed": 1, **nx("a")},
        {"type": "suite", "event": "started", "test_count": 3, **nx("b")},          # killed: never ended
        {"type": "test", "event": "started", "name": "c::b$x"},
        {"type": "test", "event": "ok", "name": "c::b$x"},
        {"type": "test", "event": "started", "name": "c::b$y"}])


def parsed(lang: str, code: str, path: str) -> dict[str, list[dict]]:
    """name -> the items the kit's parser reads in `code` (tak/core/syntax.py, the language's syntax.scm), each
    with "empty": its body holds nothing but its braces (None: no body)."""
    from tak.core import syntax
    lg = lang_of_folder(lang, KIT / "langs" / lang)
    lines = code.splitlines(keepends=True)
    out: dict[str, list[dict]] = {}
    for it in syntax.read(lg, code, path).items:
        empty = None
        if b := it.get("body"):
            part = lines[b[0] - 1:b[2]]
            part[-1] = part[-1][:b[3] - 1]
            part[0] = part[0][b[1] - 1:]
            inner = "".join(part).strip()
            inner = inner[1:-1] if inner[:1] == "{" and inner[-1:] == "}" else inner
            empty = not inner.strip()
        out.setdefault(it["name"], []).append({**it, "empty": empty})
    return out


def target_as(monkeypatch, **fields):
    """The run's target as a recipe (or no profile at all) makes it: these fields over the profile's."""
    import dataclasses

    from tak.run import recipe
    real, whole = recipe.overlay, fields.pop("_whole", None)

    def overlay(ws, prof):
        prof = real(ws, prof)
        prof.target = whole or dataclasses.replace(prof.target, **fields)
        return prof
    monkeypatch.setattr(recipe, "overlay", overlay)
