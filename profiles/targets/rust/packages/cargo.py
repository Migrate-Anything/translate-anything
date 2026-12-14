"""The packages a Cargo project uses from outside the repo, for tak (the profile's [target.packages] cmd; the form
tak reads is tak/run/targetpkgs.py common_packages). Run in the folder to read; prints {"packages": [...]}.

  cargo.py [--manifest Cargo.toml] [--lock Cargo.lock] [--skip DIR ...]

Each manifest's registry and git dependencies (every table: dependencies, dev-, build-, a target's) are direct; a
path or workspace-inherited one is the repo's own and left out. What the lockfile pins from a source (a registry,
git) is not direct. The files read are git's view of the folder when it is a repo (ignored files left out), else
every file outside the folders named by --skip (the build output's).
"""
import argparse
import json
import subprocess
from pathlib import Path

import tomllib

TABLES = ("dependencies", "dev-dependencies", "build-dependencies")


def repo_files(root: Path, skip: set[str]) -> list[Path]:
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                           capture_output=True, text=True, check=False)
        if r.returncode == 0 and (root / ".git").exists():
            return [root / f for f in sorted(r.stdout.split("\0")) if f and (root / f).is_file()]
    except OSError:
        pass
    return [f for f in sorted(root.rglob("*")) if f.is_file() and not skip & set(f.relative_to(root).parts[:-1])]


def dependencies(path: Path) -> list[str]:
    try:
        d = tomllib.loads(path.read_text())
    except (tomllib.TOMLDecodeError, UnicodeDecodeError):
        return []
    tables = []
    for sec in (d, d.get("workspace", {})):
        tables += [sec.get(k, {}) for k in TABLES]
    for t in d.get("target", {}).values():
        if isinstance(t, dict):
            tables += [t.get(k, {}) for k in TABLES]
    out = []
    for t in tables:
        for key, val in (t or {}).items():
            if isinstance(val, dict):
                if "path" in val or val.get("workspace"):
                    continue
                out.append(val.get("package", key))
            else:
                out.append(key)
    return out


def packages(root: Path, manifest: str, lock: str, skip: set[str]) -> list[dict]:
    out: list[dict] = []
    for f in repo_files(root, skip):
        r = f.relative_to(root).as_posix()
        if f.name == manifest:
            out += [{"name": c, "file": r, "direct": True} for c in sorted(set(dependencies(f)))]
        elif lock and f.name == lock:
            try:
                lk = tomllib.loads(f.read_text())
            except (tomllib.TOMLDecodeError, UnicodeDecodeError):
                continue
            out += [{"name": str(p.get("name")), "file": r, "direct": False, "version": str(p.get("version", "")),
                     "source": p["source"].split("+")[0]}
                    for p in lk.get("package", []) if isinstance(p, dict) and p.get("source")]
    return [{k: v for k, v in e.items() if v != ""} for e in out]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="Cargo.toml")
    ap.add_argument("--lock", default="Cargo.lock")
    ap.add_argument("--skip", nargs="*", default=[])
    a = ap.parse_args()
    print(json.dumps({"packages": packages(Path.cwd(), a.manifest, a.lock, {".git", *a.skip})}))


if __name__ == "__main__":
    main()
