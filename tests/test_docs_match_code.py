"""The kit's docs name only what the code has.

The README once told users of five target languages when the kit had fifteen, of a check the plan no longer ran,
and of plan files that were gone: each simplification changed the code, and the docs kept the old words. A sentence
cannot be checked by a test, but a name can: every `tak` command, every flag of a command or script, every path of
the kit, every `--set` key and every check id the docs write in code font is looked up in the code here.

Not covered: a sentence that tells a wrong story with names that exist; a name written outside code font.
"""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = [*(["README.md"] if (ROOT / "README.md").is_file() else []), *sorted(str(p.relative_to(ROOT)) for p in (ROOT / "docs").glob("*.md")),
        *sorted(str(p.relative_to(ROOT)) for p in (ROOT / "skills").glob("*/SKILL.md")),
        *sorted(str(p.relative_to(ROOT)) for p in (ROOT / "profiles" / "harnesses").glob("*/skills/*/SKILL.md"))]
KIT_DIRS = ("tak/", "profiles/", "scripts/", "hooks/", "workflows/", "agents/", "skills/", "bin/", "tests/", "docs/")
SOURCES = ("bin", "tak", "scripts", "skills", "workflows", "hooks", "profiles", "agents")
FILE_ENDS = {"json", "jsonl", "md", "toml", "py", "rs", "txt", "html", "sh", "js", "ts", "go", "c", "h", "a", "so",
             "lock", "yaml", "yml", "cfg", "scm", "log", "csv", "xml", "dat", "rb", "java", "cs", "re", "l", "y"}


def code_of(text: str) -> list[str]:
    """What a doc writes in code font: each inline code span, and each line of a fenced block."""
    out, fence, para = [], False, []
    for line in [*text.splitlines(), ""]:
        if line.lstrip().startswith("```"):
            fence = not fence
        elif fence:
            out.append(line)
        elif line.strip():
            para.append(line.strip())
        else:                                   # a code span may go on over a line break, not over a paragraph
            out += re.findall(r"`([^`]+)`", " ".join(para))
            para = []
    return out


@pytest.fixture(scope="module")
def spans() -> dict[str, list[str]]:
    return {d: code_of((ROOT / d).read_text(encoding="utf-8")) for d in DOCS}


def _commands() -> set[str]:
    from tak.cli import build_parser
    sub = next(a for a in build_parser()._actions if a.dest == "cmd")
    return set(sub.choices)


def test_every_tak_command_is_one_of_the_cli(spans):
    have = _commands()
    bad = [f"{d}: `{s}`" for d, ss in spans.items() for s in ss
           for c in re.findall(r"(?:^|[\s(|;&$])tak ([a-z][a-z-]*)", s) if c not in have]
    assert not bad, "no such tak command:\n" + "\n".join(bad)


def _path_exists(token: str) -> bool:
    p = re.split(r"[:#]", token, maxsplit=1)[0].rstrip(".,;)")
    p = re.sub(r"<[^>]*>|\{[^}]*\}", "*", p)
    return any(ROOT.glob(p.rstrip("/"))) if "*" in p else (ROOT / p).exists()


def test_every_kit_path_is_there(spans):
    # `tests/` is also a folder of the repos a run migrates: only a kit test file or folder is looked up
    bad = [f"{d}: {t}" for d, ss in spans.items() for s in ss for t in re.split(r"[\s,()'\"]+", s)
           if t.startswith(KIT_DIRS) and (not t.startswith("tests/") or t.endswith((".py", "/")))
           and not _path_exists(t)]
    assert not bad, "no such file or folder in the kit:\n" + "\n".join(bad)


def test_every_flag_of_a_kit_command_is_in_the_code(spans):
    known = set(subprocess.run(["git", "grep", "-h", "-o", "-e", r"--[a-z][a-z0-9-]*", "--", *SOURCES], cwd=ROOT,
                               capture_output=True, text=True, check=True).stdout.split())
    bad = []
    for d, ss in spans.items():
        for s in ss:
            s = s.strip().removeprefix("$ ")
            if re.match(r"(tak |bin/tak |scripts/|/translate|~/.local/opt/task-auto)", s):
                bad += [f"{d}: `{s}`: {f}" for f in re.findall(r"(?<![\w-])--[a-z][a-z0-9-]*", s) if f not in known]
    assert not bad, "no such flag in the kit's code:\n" + "\n".join(bad)


def _config_errors(key: str) -> list[str]:
    from tak.run.config import config_errors
    cfg: dict = {}
    *parents, last = key.split(".")
    cur = cfg
    for k in parents:
        cur = cur.setdefault(k, {})
    cur[last] = "x"
    return config_errors(cfg)


def test_every_set_key_is_a_config_key(spans):
    bad = [f"{d}: {e}" for d, ss in spans.items() for s in ss
           for key in re.findall(r"--set '?([a-z_][a-z0-9_.]*)=", s)
           if key != "key"                      # a usage line's placeholder: `--set key=value`
           for e in _config_errors(key)]
    assert not bad, "\n".join(bad)


def test_every_dotted_name_is_in_the_code(spans):
    """A check id (`plan.owned_once`), a config key (`acceptance.mining`), a unit (`acc.features`): a dotted name the
    docs write is somewhere in the kit's code or profiles, so a name the code dropped is not still told of."""
    code = subprocess.run(["git", "grep", "-h", "-o", "-E", "-e", r"[a-z_]+\.[a-z_]+", "--", *SOURCES], cwd=ROOT,
                          capture_output=True, text=True, check=True).stdout
    known = set(code.split())
    bad = [f"{d}: `{s}`" for d, ss in spans.items() for s in ss
           if re.fullmatch(r"[a-z_]+\.[a-z_]+", s) and s.split(".")[1] not in FILE_ENDS and s not in known
           and _config_errors(s)]
    assert not bad, "no such name in the kit's code:\n" + "\n".join(bad)
