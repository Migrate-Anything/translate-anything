"""The packages a Go module uses from outside the repo, for tak (the profile's [target.packages] cmd; the form tak
reads is tak/run/targetpkgs.py common_packages). Run in the folder to read; prints {"packages": [...]}.

  gomod.py [--manifest go.mod] [--lock go.sum] [--skip DIR ...]

A go.mod's `require` lines (one or a block) are direct, but a module `replace`d by a local folder (the repo's own);
the modules go.sum pins and a vendor/ folder (copies of packages from outside the module) are not direct. The files
read are git's view of the folder when it is a repo (ignored files left out), else every file outside the folders
named by --skip (the build output's).
"""
import argparse
import json
import re
import subprocess
from pathlib import Path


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
    text = re.sub(r"//[^\n]*", "", text)
    local = set(re.findall(r"(?m)^\s*(?:replace\s+)?(\S+)(?:\s+v\S+)?\s*=>\s*\.{1,2}/", text))
    mods = re.findall(r"(?m)^\s*require\s+(\S+)\s+v\S+", text)
    for block in re.findall(r"(?ms)^\s*require\s*\((.*?)\)", text):
        mods += re.findall(r"(?m)^\s*(\S+)\s+v\S+", block)
    return [m for m in mods if m not in local]


def packages(root: Path, manifest: str, lock: str, skip: set[str]) -> list[dict]:
    out: list[dict] = []
    vendors: set[Path] = set()
    for f in repo_files(root, skip):
        rel = f.relative_to(root)
        r = rel.as_posix()
        if "vendor" in rel.parts[:-1]:
            vd = Path(*rel.parts[:rel.parts.index("vendor") + 1])
            if vd not in vendors:
                vendors.add(vd)
                out.append({"name": "vendor", "file": f"{vd.as_posix()}/", "direct": False,
                            "note": "holds copies of packages from outside the module"})
            continue
        if f.name == manifest:
            out += [{"name": c, "file": r, "direct": True} for c in sorted(set(requires(f)))]
        elif lock and f.name == lock:
            out += [{"name": m, "file": r, "direct": False}
                    for m in sorted({ln.split()[0] for ln in f.read_text(errors="replace").splitlines() if ln.strip()})]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="go.mod")
    ap.add_argument("--lock", default="go.sum")
    ap.add_argument("--skip", nargs="*", default=[])
    a = ap.parse_args()
    print(json.dumps({"packages": packages(Path.cwd(), a.manifest, a.lock, {".git", *a.skip})}))


if __name__ == "__main__":
    main()
