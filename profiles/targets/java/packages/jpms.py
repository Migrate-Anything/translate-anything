"""The packages a Java module uses from outside the repo, for tak (the profile's [target.packages] cmd; the form tak
reads is tak/run/targetpkgs.py common_packages). Run in the folder to read; prints {"packages": [...]}.

  jpms.py [--manifest module-info.java] [--skip DIR ...]

The modules a module-info.java requires (`requires [transitive|static] x;`) that are not the JDK's (java.*, jdk.*)
are direct: a module from outside comes as a jar. A .jar or .jmod in the tree (outside the folders named by --skip)
is a compiled library from outside the code, not direct. The files read are git's view of the folder when it is a
repo (ignored files left out), else every file outside the folders named by --skip (the build output's).
The libraries the build files name as Maven coordinates (a pom.xml's <dependency> entries: maven.py, beside this
file, which also fetches them for the build) are direct too, each `group:artifact` with its version.
"""
import argparse
import json
import re
import subprocess
from pathlib import Path

from maven import declared

JDK_MODULE = re.compile(r"(?:java|jdk)\.[\w.]+")
# a string, a line comment, a block comment of module-info.java: a word inside one is no `requires`
NOT_CODE = re.compile(r'"(?:\\.|[^"\\])*"?|//[^\n]*|/\*.*?(?:\*/|\Z)', re.DOTALL)
LIBRARY = (".jar", ".jmod")


def repo_files(root: Path, skip: set[str]) -> list[Path]:
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                           capture_output=True, text=True, check=False)
        if r.returncode == 0 and (root / ".git").exists():
            return [root / f for f in sorted(r.stdout.split("\0")) if f and (root / f).is_file()]
    except OSError:
        pass
    return [f for f in sorted(root.rglob("*")) if f.is_file() and not skip & set(f.relative_to(root).parts[:-1])]


def requires(path: Path) -> list[str]:
    try:
        text = path.read_text()
    except (OSError, UnicodeDecodeError):
        return []
    code = NOT_CODE.sub(lambda m: '""' if m.group().startswith('"') else " ", text)
    mods = re.findall(r"\brequires\s+(?:(?:transitive|static)\s+)*([\w$]+(?:\s*\.\s*[\w$]+)*)\s*;", code)
    return [m for m in (re.sub(r"\s+", "", x) for x in mods) if not JDK_MODULE.fullmatch(m)]


def packages(root: Path, manifest: str, skip: set[str]) -> list[dict]:
    out: list[dict] = []
    for f in repo_files(root, skip):
        rel = f.relative_to(root)
        r = rel.as_posix()
        if f.name == manifest:
            out += [{"name": c, "file": r, "direct": True} for c in sorted(set(requires(f)))]
        elif f.suffix in LIBRARY and not skip & set(rel.parts[:-1]):
            out.append({"name": f.name, "file": r, "direct": False,
                        "note": "is a compiled library from outside the code (a jar holds packages the code does "
                                "not build itself)"})
    out += [{"name": e["name"], "file": e["file"], "direct": True, **({"version": e["version"]} if e["version"] else {})}
            for e in declared(root, skip) if e.get("name")]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="module-info.java")
    ap.add_argument("--skip", nargs="*", default=[])
    a = ap.parse_args()
    print(json.dumps({"packages": packages(Path.cwd(), a.manifest, {".git", *a.skip})}))


if __name__ == "__main__":
    main()
