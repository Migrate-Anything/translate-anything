"""The packages a Python project uses from outside the repo, for tak (the profile's [target.packages] cmd; the form
tak reads is tak/run/targetpkgs.py common_packages), and the fetch of a dependency spike. Run in the folder to read.

  pip.py          prints {"packages": [...]}: the requirements of pyproject.toml ([project] dependencies,
                  optional-dependencies, [dependency-groups]) and of requirements*.txt, each with its version
                  requirement and its file.
  pip.py install  the spike's fetch (the profile's spike_install): a fresh virtual environment in .venv/, pip
                  installs those requirements into it (pip's own error when a name or version does not exist), then
                  each module the folder's .py files import at their top level (not in a try, not relative) must be
                  found there: the standard library, the folder's own modules or an installed package. A failure
                  exits non-zero with what was missing, as `npm install` does for a package the registry does not
                  have.
"""
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

import tomllib

SPEC = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*([^;#]*)")
VENV = ".venv"
NOT_CODE = {".git", VENV, "venv", "__pycache__", "build", "dist", ".tak-build", ".tak-test"}


def requirements(root: Path) -> list[dict]:
    """[{name, version, file, direct, spec}]: spec is the requirement as written (pip reads it)."""
    out = []

    def add(spec: str, f: str) -> None:
        m = SPEC.match(spec)
        if m and not spec.strip().startswith(("-", "#")):
            out.append({"name": m.group(1), "version": m.group(3).strip(), "file": f, "direct": True,
                        "spec": spec.split("#", 1)[0].strip()})

    p = root / "pyproject.toml"
    if p.is_file():
        d = tomllib.loads(p.read_text())
        proj = d.get("project", {})
        for s in proj.get("dependencies", []):
            add(s, p.name)
        for g in proj.get("optional-dependencies", {}).values():
            for s in g:
                add(s, p.name)
        for g in d.get("dependency-groups", {}).values():
            for s in g:
                if isinstance(s, str):
                    add(s, p.name)
    for r in sorted(root.glob("requirements*.txt")):
        for line in r.read_text().splitlines():
            if line.strip():
                add(line, r.name)
    return out


def top_imports(root: Path) -> set[str]:
    """The top names of the modules the folder's code imports at module level, outside a try (an import that may
    fail on purpose) and not relative."""
    names: set[str] = set()
    for f in sorted(root.rglob("*.py")):
        if NOT_CODE & set(f.relative_to(root).parts[:-1]):
            continue
        try:
            tree = ast.parse(f.read_bytes(), str(f))
        except (SyntaxError, ValueError):
            continue                        # the build says so
        for node in tree.body:
            if isinstance(node, ast.Import):
                names |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module and node.module != "__future__":
                names.add(node.module.split(".")[0])
    return names


FIND = ("import importlib.util, json, sys\n"
        "sys.path[:0] = sys.argv[2:4]\n"
        "print(json.dumps([n for n in json.loads(sys.argv[1]) if importlib.util.find_spec(n) is None]))")


def install(root: Path) -> int:
    py = root / VENV / "bin" / "python"
    r = subprocess.run([sys.executable, "-m", "venv", "--clear", str(root / VENV)], capture_output=True, text=True,
                       check=False)
    if r.returncode != 0:
        print(f"could not make the virtual environment: {r.stderr or r.stdout}", file=sys.stderr)
        return r.returncode
    specs = [e["spec"] for e in requirements(root)]
    if specs:
        r = subprocess.run([str(py), "-m", "pip", "install", "--quiet", *specs], check=False)
        if r.returncode != 0:
            return r.returncode
    names = sorted(top_imports(root))
    r = subprocess.run([str(py), "-c", FIND, json.dumps(names), str(root), str(root / "src")],
                       capture_output=True, text=True, check=False)
    missing = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None
    if missing is None:
        print(f"could not look for the imported modules: {r.stderr}", file=sys.stderr)
        return 1
    if missing:
        print(f"imported at the top of the code but not installed (no requirement of pyproject.toml or "
              f"requirements*.txt provides it): {', '.join(missing)}", file=sys.stderr)
        return 1
    return 0


def main() -> None:
    root = Path.cwd()
    if sys.argv[1:] == ["install"]:
        sys.exit(install(root))
    print(json.dumps({"packages": [{k: v for k, v in e.items() if k != "spec"} for e in requirements(root)]}))


if __name__ == "__main__":
    main()
