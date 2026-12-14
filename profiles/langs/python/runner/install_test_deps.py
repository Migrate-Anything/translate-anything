"""Install what the source's tests need to be collected, in the copy's venv (the source profile's test_list.setup):

    python3 install_test_deps.py <src> <env> <group>...

pytest, then each group of test packages the repo declares under one of the names given (the profile's list):
PEP 735 [dependency-groups] (an include-group too), [project.optional-dependencies] (and extras a setup.py or
setup.cfg makes: `<src>[<group>]`), poetry dev-dependencies and [tool.poetry.group.<group>], and the files
requirements*<group>*.txt and requirements/<group>*.txt. Each install runs on its own; one that fails is printed and
the others go on (a file whose tests then do not load falls back to the repo's rule or the regex). Exits 1 only when
pytest itself could not be installed. The kit's tool: never part of a translation."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import tomllib


def installer(env: Path) -> list[str]:
    py = env / "bin" / "python"
    if not py.exists():
        py = env / "Scripts" / "python.exe"
    if shutil.which("uv"):
        return ["uv", "pip", "install", "-q", "-p", str(py)]
    return [str(py), "-m", "pip", "install", "-q"]


def step(cmd: list[str], what: str, env: dict | None = None) -> bool:
    r = subprocess.run(cmd, capture_output=True, text=True, env={**os.environ, **(env or {})}, check=False)
    print(f"{what}: {'ok' if r.returncode == 0 else f'failed (exit {r.returncode})'}", flush=True)
    if r.returncode:
        print((r.stdout + r.stderr)[-3000:], flush=True)
    return r.returncode == 0


def pep735(groups: dict, name: str, seen=None) -> list[str]:
    seen = seen or set()
    if name in seen or name not in groups:
        return []
    seen.add(name)
    out = []
    for x in groups[name] or []:
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict) and x.get("include-group"):
            out += pep735(groups, x["include-group"], seen)
    return out


def main(src: Path, env: Path, names: list[str]) -> int:
    pip = installer(env)
    if not step(pip + ["pytest"], "pytest"):
        return 1
    pp = src / "pyproject.toml"
    data = tomllib.loads(pp.read_text()) if pp.is_file() else {}
    proj = data.get("project") or {}
    dyn_extras = "optional-dependencies" in (proj.get("dynamic") or []) or (src / "setup.py").is_file() \
        or (src / "setup.cfg").is_file()
    poetry = (data.get("tool") or {}).get("poetry") or {}
    for g in names:
        if reqs := pep735(data.get("dependency-groups") or {}, g):
            step(pip + reqs, f"[dependency-groups] {g}")
        if reqs := (proj.get("optional-dependencies") or {}).get(g):
            step(pip + list(reqs), f"[project.optional-dependencies] {g}")
        # the copy has no .git: a version read from git (setuptools-scm) is missing, so the build stops; a
        # stand-in version is enough to read and install the extra's packages
        elif dyn_extras and not step(pip + [f"{src}[{g}]"], f"extra {g} of the package"):
            step(pip + [f"{src}[{g}]"], f"extra {g} of the package (a stand-in version)",
                 {"SETUPTOOLS_SCM_PRETEND_VERSION": "0.0.0"})
        pdeps = (poetry.get("group") or {}).get(g, {}).get("dependencies") or {}
        if g == "dev":
            pdeps = {**(poetry.get("dev-dependencies") or {}), **pdeps}
        if pkgs := [k for k in pdeps if k.lower() != "python"]:
            step(pip + pkgs, f"poetry {g}")
        for f in sorted({*src.glob(f"requirements*{g}*.txt"), *src.glob(f"requirements/{g}*.txt")}):
            step(pip + ["-r", str(f)], f"{f.relative_to(src)}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit("usage: install_test_deps.py <src> <env> <group>...")
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]))
