"""The packages an npm project uses from outside the repo, for tak (the profile's [target.packages] cmd; the form
tak reads is tak/run/targetpkgs.py common_packages). Run in the folder to read; prints {"packages": [...]}.

  npm.py [--manifest package.json] [--lock package-lock.json] [--skip DIR ...]

What a package.json names (every kind: a dev dependency is a package from outside too) is direct, but the repo's
own (a `file:`, `link:`, `workspace:` or `portal:` version, a local path). Not direct: what a package-lock.json or
npm-shrinkwrap.json pins (but links to the repo's own), another package manager's lockfile (yarn, pnpm, bun) and a
node_modules/ folder that holds installed packages (git ignores it, so it is looked for on disk). The files read are
git's view of the folder when it is a repo (ignored files left out), else every file outside the folders named by
--skip (the build output's).
"""
import argparse
import json
import os
import re
import subprocess
from pathlib import Path

KEYS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies", "bundleDependencies",
        "bundledDependencies")
OTHER_LOCKS = ("yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb")
INSTALLED = "node_modules"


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
        d = json.loads(path.read_text())
    except (OSError, UnicodeDecodeError, ValueError):
        return []
    out = []
    for k in KEYS:
        v = d.get(k) if isinstance(d, dict) else None
        if isinstance(v, list):                     # bundleDependencies: a list of names
            out += [x for x in v if isinstance(x, str)]
        elif isinstance(v, dict):
            out += [n for n, ver in v.items()
                    if not (isinstance(ver, str) and re.match(r"(?:file|link|workspace|portal):|\.{0,2}/", ver))]
    return out


def lock_packages(path: Path) -> list[tuple[str, str]]:
    """(name, version) of what a package-lock.json (v2/v3 "packages", v1 "dependencies") pins, but links to the
    repo's own."""
    try:
        d = json.loads(path.read_text())
    except (OSError, UnicodeDecodeError, ValueError):
        return []
    out = []
    for key, p in (d.get("packages") or {}).items():
        if key and isinstance(p, dict) and not p.get("link") and f"{INSTALLED}/" in key:
            out.append((key.rsplit(f"{INSTALLED}/", 1)[-1], str(p.get("version", ""))))
    if not d.get("packages"):
        out += [(n, str(p.get("version", ""))) for n, p in (d.get("dependencies") or {}).items()
                if isinstance(p, dict) and not str(p.get("version", "")).startswith("file:")]
    return out


def packages(root: Path, manifest: str, lock: str, skip: set[str]) -> list[dict]:
    out: list[dict] = []
    for dp, dns, _ in os.walk(root):
        rel = Path(dp).relative_to(root)
        if ".git" in rel.parts or INSTALLED in rel.parts:
            dns[:] = []
            continue
        if INSTALLED in dns and (got := sorted(p.name for p in (Path(dp) / INSTALLED).iterdir()
                                               if not p.name.startswith("."))):
            out.append({"name": INSTALLED, "file": f"{(rel / INSTALLED).as_posix()}/", "direct": False,
                        "note": f"holds installed packages: {got[:10]}"})
    for f in repo_files(root, skip):
        r = f.relative_to(root).as_posix()
        if f.name == manifest:
            out += [{"name": c, "file": r, "direct": True} for c in sorted(set(dependencies(f)))]
        elif f.name in (lock, "npm-shrinkwrap.json"):
            out += [{"name": n, "file": r, "direct": False, "version": v} for n, v in lock_packages(f)]
        elif f.name in OTHER_LOCKS and any(ln.strip() and not ln.lstrip().startswith("#")
                                           for ln in f.read_text(errors="replace").splitlines()):
            out.append({"name": f.name, "file": r, "direct": False,
                        "note": "pins packages (another package manager's lockfile)"})
    return [{k: v for k, v in e.items() if v != ""} for e in out]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="package.json")
    ap.add_argument("--lock", default="package-lock.json")
    ap.add_argument("--skip", nargs="*", default=[])
    a = ap.parse_args()
    print(json.dumps({"packages": packages(Path.cwd(), a.manifest, a.lock, {".git", *a.skip})}))


if __name__ == "__main__":
    main()
