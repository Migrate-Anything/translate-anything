"""The profiles folder a command reads.

The kit's own folder is `profiles/` next to `tak/` (or TAK_PROFILES_DIR). A run reads its own copy of it
(tak/run/runcopy.py): while a command of that run works, `profiles_dir()` is the copy, and `kit_profiles_dir()`
is still the kit's. Every reader asks these functions each time it reads; no other file keeps the folder in a
name of its own. A name bound when a file loads would stay on the kit's folder for the whole command, and the run
would read the kit's profiles instead of its copy with no error to show it (tests/profiles/test_folder.py).
"""
from __future__ import annotations

import contextlib
import copy
import os
from pathlib import Path

import tomllib

from tak.core.util import PLUGIN_ROOT, TakError

_DIR = Path(os.environ.get("TAK_PROFILES_DIR") or PLUGIN_ROOT / "profiles")
_KIT: Path | None = None    # the kit's own folder while a command reads a run's copy (runcopy.active)


def profiles_dir() -> Path:
    """The folder every loader reads now (languages, targets, bridges, builds, boundaries, grammar cards): the
    run's copy while a command of a run works, else the kit's."""
    return _DIR


def kit_profiles_dir() -> Path:
    """The kit's own folder, also while a command reads a run's copy: where the runner's cards are (providers,
    harnesses) and where a draft is promoted to."""
    return _KIT or _DIR


def reads_copy() -> bool:
    """A command is reading a run's copy: the kit's own folder is named apart from the one in use."""
    return _KIT is not None


@contextlib.contextmanager
def use(root: Path, kit: Path | None = None):
    """While the block runs, `root` is the folder in use; `kit`: and that one the kit's own (not given: the kit's
    own stays what it was). Both are as before when the block ends."""
    global _DIR, _KIT
    old = _DIR, _KIT
    _DIR = root
    if kit is not None:
        _KIT = kit
    try:
        yield
    finally:
        _DIR, _KIT = old


def filled(field_: str, values: dict) -> str:
    """A reader field `cmd:<command>` with the profile's placeholders filled; any other field as it is."""
    if not isinstance(field_, str) or not field_.startswith("cmd:"):
        return field_
    for k, v in values.items():
        field_ = field_.replace("{" + k + "}", v)
    return field_


def names(sub: str, marker: str, base: Path | None = None) -> list[str]:
    """The folders of `sub` (langs, builds, ...) that hold the file `marker`, by name; one whose name starts with
    `_` is a template. `base`: another profiles folder than the one in use (a run's drafts, the kit's own)."""
    d = (base or profiles_dir()) / sub
    return sorted(p.name for p in d.iterdir() if (p / marker).exists() and not p.name.startswith("_")) if d.is_dir() else []


def lang_toml(lang: str, base: Path | None = None) -> Path:
    """Where a language's profile is (there or not): langs/<lang>/lang.toml of the folder in use, or of `base`."""
    return (base or profiles_dir()) / "langs" / lang / "lang.toml"


def target_toml(target: str, base: Path | None = None) -> Path:
    """Where a target's profile is (there or not): targets/<target>/target.toml of the folder in use, or of `base`."""
    return (base or profiles_dir()) / "targets" / target / "target.toml"


_TOML: dict[tuple[str, int, int], dict] = {}     # a profile file as parsed, by its path, time of change and size


def read_toml(f: Path) -> dict:
    """A profile file, parsed. One command reads the same file many times (`Workspace.profile` loads the pair at
    each use, and `lang_folders` every language's file to find one), so the parsed file is kept until the file
    changes (a fix written into the run's copy changes its time and size); each caller gets its own copy."""
    st = f.stat()
    key = (str(f), st.st_mtime_ns, st.st_size)
    if key not in _TOML:
        try:
            _TOML[key] = tomllib.loads(f.read_text())
        except tomllib.TOMLDecodeError as e:
            raise TakError(f"invalid profile {f}: {e}") from e
    return copy.deepcopy(_TOML[key])
