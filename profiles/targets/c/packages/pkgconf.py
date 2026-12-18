"""The libraries a C or C++ project names in its build files: listed for tak (a profile's [target.packages] cmd; the
form tak reads is tak/run/targetpkgs.py common_packages), and turned into the flags of the compilers the C and C++
target profiles run alone (cc and c++ take -I, -L and -l, they find and fetch nothing). pkg-config is the one place
the flags come from; vcpkg puts the libraries the machine does not have where pkg-config sees them. Run in the
folder to read.

  pkgconf.py [list] [--skip DIR ...]  prints {"packages": [...]}: each library a build file names, its version where
                                      one is known, its file. Nothing is fetched.
  pkgconf.py fetch [--skip DIR ...]   installs the ports of vcpkg.json and checks every named pkg-config module is
                                      there; says what it got. The fetch of a dependency spike (a profile's
                                      spike_install).
  pkgconf.py cflags [--skip ...]      prints the compile flags of the named libraries (-I, -D).
  pkgconf.py libs [--skip ...]        prints their link flags (-L, -l). Both are empty, and no tool runs, when no
                                      build file names a library that has flags.

Where a library is named:
  vcpkg.json at the root        its "dependencies" are vcpkg ports (a name, or {"name", "version>=", "features"});
                                "overrides" pin versions. vcpkg installs them, in manifest mode, into the cache
                                folder (--cache, .tak-build/deps: beside the objects the profiles' commands build),
                                under the hash of the manifest, so a build that names the same ports again runs no
                                install. The manifest is copied there first: vcpkg writes nothing in the project.
                                vcpkg is `$VCPKG_ROOT/vcpkg`, or `vcpkg` on PATH; its own cache of built packages
                                makes the same port in another folder an unpack, not a build.
  CMakeLists.txt, *.cmake       `pkg_check_modules(X REQUIRED zlib libxml-2.0>=2.9)`, `pkg_search_module(...)`
  Makefile, *.mk, meson.build   `pkg-config --cflags --libs zlib`
                                These are pkg-config module names: a library the machine has, or one a port
                                installed.

The flags: pkg-config's answer for every named module and for every module the installed ports bring (each port's
.pc files; a port's libraries are static, so they are asked with --static), then the installed tree's include and
lib folders (a library of headers only has no .pc file), then each library file of the tree no .pc file names (a
port that ships none), by its path.

`list` also prints what a build file links another way (`-lx`, CMake find_package, meson dependency()): those are
named for the delivery's build tool and give no flag here.

Without `vcpkg` a project whose vcpkg.json names a port fails with that reason; without `pkg-config` one that names
a module does. A project that names neither needs neither.

What it does not read: a vcpkg.json below the root, a version a vcpkg registry other than the checkout's gives when
the manifest has no baseline (vcpkg says so), a module named through a variable.
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# the platform's own, and CMake's module that finds pkg-config: no library from outside
SYSTEM = {"c", "m", "pthread", "dl", "rt", "util", "PkgConfig"}
MAKE_NAMES = ("Makefile", "makefile", "GNUmakefile", "meson.build")
CMAKE_KEYWORDS = {"REQUIRED", "QUIET", "IMPORTED_TARGET", "GLOBAL", "NO_CMAKE_PATH", "NO_CMAKE_ENVIRONMENT_PATH"}
PKG_CHECK = re.compile(r"\bpkg_(?:check_modules|search_module)\s*\(([^)]*)\)", re.IGNORECASE)
PKG_CONFIG = re.compile(r"\bpkg-config\b((?:[ \t]+[^\s)`'\"|;&]+)+)")
MODULE = re.compile(r"[A-Za-z0-9][\w.+-]*")
OTHER = [r"(?<![\w-])-l([A-Za-z][\w+.-]*)", r"find_package\(\s*(\w+)", r"dependency\(\s*\x27([\w.+-]+)\x27"]


class Failed(Exception):
    pass


def _files(root: Path, skip: set[str]):
    """Every file under `root`, the folders named in `skip` left unread."""
    for d, dirs, names in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in skip)
        for n in sorted(names):
            yield Path(d) / n


def _text(f: Path) -> str:
    try:
        return f.read_text(errors="replace")
    except OSError:
        return ""


def build_files(root: Path, skip: set[str]) -> list[Path]:
    return [f for f in _files(root, skip) if f.name in MAKE_NAMES or f.name == "CMakeLists.txt"
            or f.suffix in (".mk", ".cmake")]


def modules(root: Path, skip: set[str]) -> list[dict]:
    """Each pkg-config module the build files name: {name, file}, once each, in the files' order."""
    out, seen = [], set()
    for f in build_files(root, skip):
        text, names = _text(f), []
        for m in PKG_CHECK.finditer(text):
            names += [x for x in m.group(1).split()[1:] if x not in CMAKE_KEYWORDS]     # the first word: the prefix
        for m in PKG_CONFIG.finditer(text):
            names += [x for x in m.group(1).split() if not x.startswith("-")]
        for n in names:
            n = re.split(r"[<>=]", n, maxsplit=1)[0]
            if MODULE.fullmatch(n) and n not in seen:
                seen.add(n)
                out.append({"name": n, "file": f.relative_to(root).as_posix()})
    return out


def manifest(root: Path) -> dict | None:
    """vcpkg.json at the root: {"ports": [{name, version}], "text": the file's bytes and those of the
    vcpkg-configuration.json beside it}; None when there is none or it names no port. Failed: it is no JSON."""
    f = root / "vcpkg.json"
    if not f.is_file():
        return None
    try:
        obj = json.loads(f.read_text())
    except (OSError, ValueError) as e:
        raise Failed(f"vcpkg.json:1:1: error: vcpkg.json is not JSON, the ports it names cannot be read: {e}") from e
    deps = obj.get("dependencies") if isinstance(obj, dict) else None
    pins = {x["name"]: str(x.get("version") or x.get("version-string") or x.get("version-semver") or
                           x.get("version-date") or "")
            for x in (obj.get("overrides") or []) if isinstance(x, dict) and isinstance(x.get("name"), str)} \
        if isinstance(obj, dict) else {}
    ports = []
    for x in deps if isinstance(deps, list) else []:
        if isinstance(x, str):
            x = {"name": x}
        if isinstance(x, dict) and isinstance(x.get("name"), str) and x["name"].strip():
            n = x["name"].strip()
            ports.append({"name": n, "version": pins.get(n) or str(x.get("version>=") or "").split("#")[0]})
    if not ports:
        return None
    conf = root / "vcpkg-configuration.json"
    return {"ports": ports, "files": [f, *([conf] if conf.is_file() else [])]}


def _tree(root: Path, cache: Path) -> Path | None:
    """The folder the manifest's ports are (to be) installed in; None: no port named."""
    man = manifest(root)
    if man is None:
        return None
    h = hashlib.sha256()
    for f in man["files"]:
        h.update(f.name.encode() + b"\0" + f.read_bytes() + b"\0")
    h.update(os.environ.get("VCPKG_DEFAULT_TRIPLET", "").encode())
    return cache.resolve() / "vcpkg" / h.hexdigest()[:16]


def _triplet(tree: Path) -> Path | None:
    """The installed tree's folder of headers and libraries (named after vcpkg's triplet)."""
    inst = tree / "installed"
    found = sorted(d for d in inst.iterdir() if d.is_dir() and d.name != "vcpkg") if inst.is_dir() else []
    return found[0] if found else None


def _installed(tree: Path) -> dict[str, str]:
    """{port: version} of the installed tree (vcpkg's status file), the ports' features left out."""
    out: dict[str, str] = {}
    for block in _text(tree / "installed" / "vcpkg" / "status").split("\n\n"):
        row = dict(x.split(": ", 1) for x in block.splitlines() if ": " in x)
        if row.get("Package") and "Feature" not in row and row.get("Status", "").endswith(" installed"):
            v = row.get("Version", "")
            out[row["Package"]] = v + (f"#{row['Port-Version']}" if row.get("Port-Version") else "")
    return out


def _vcpkg() -> str | None:
    home = os.environ.get("VCPKG_ROOT", "")
    if home and os.access(Path(home) / "vcpkg", os.X_OK):
        return str(Path(home) / "vcpkg")
    return shutil.which("vcpkg")


def install(root: Path, cache: Path) -> Path | None:
    """The installed tree of the manifest's ports (vcpkg's install, kept by the hash of the manifest); None when no
    port is named. Failed: no vcpkg, an install that failed."""
    tree = _tree(root, cache)
    if tree is None:
        return None
    if (tree / "ok").is_file():
        return tree
    man = manifest(root)
    names = ", ".join(p["name"] for p in man["ports"][:8]) + (", ..." if len(man["ports"]) > 8 else "")
    tool = _vcpkg()
    if not tool:
        raise Failed(f"vcpkg.json:1:1: error: vcpkg.json names {len(man['ports'])} ports ({names}) and vcpkg is not "
                     "there to install them (`$VCPKG_ROOT/vcpkg`, or `vcpkg` on PATH): install vcpkg, name a "
                     "library the machine has by its pkg-config module, or name no library")
    tree.mkdir(parents=True, exist_ok=True)
    with open(tree.parent / "lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)          # one install at a time in a folder: the others read its answer
        if (tree / "ok").is_file():
            return tree
        for f in man["files"]:
            shutil.copyfile(f, tree / f.name)
        try:
            r = subprocess.run([tool, "install", f"--x-manifest-root={tree}", f"--x-install-root={tree / 'installed'}"],
                               capture_output=True, text=True, check=False, timeout=6 * 3600,
                               env={**os.environ, "VCPKG_DISABLE_METRICS": "1"})
        except (OSError, subprocess.TimeoutExpired) as e:
            raise Failed(f"vcpkg.json:1:1: error: vcpkg did not run to install {names}: {e}") from e
        (tree / "install.log").write_text(r.stdout + r.stderr)
        if r.returncode != 0:
            lines = (r.stdout + r.stderr).splitlines()
            said = [x.strip() for x in lines if re.search(r"\berror\b", x, re.IGNORECASE) and x.strip()]
            raise Failed(f"vcpkg.json:1:1: error: vcpkg could not install the ports vcpkg.json names ({names}): "
                         + (" ".join(said[:6]) or " ".join(x.strip() for x in lines[-6:]))[:1500]
                         + f" (the whole log: {tree / 'install.log'})")
        (tree / "ok").write_text("")
    return tree


def _pc_dirs(tree: Path | None) -> list[Path]:
    t = _triplet(tree) if tree else None
    return [d for d in ((t / "lib" / "pkgconfig", t / "share" / "pkgconfig") if t else ()) if d.is_dir()]


def _pkg_config(args: list[str], dirs: list[Path]) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if dirs:
        env["PKG_CONFIG_PATH"] = os.pathsep.join([*map(str, dirs), *filter(None, [env.get("PKG_CONFIG_PATH", "")])])
    return subprocess.run(["pkg-config", *args], capture_output=True, text=True, check=False, timeout=600, env=env)


def resolve(root: Path, skip: set[str], cache: Path) -> dict:
    """What the named libraries are on this machine: {"tree": the installed ports' folder or None, "dirs": its
    pkg-config folders, "ported": the modules the ports bring, "named": the other modules the build files name}.
    Failed: a port that did not install, a module pkg-config does not know, no pkg-config."""
    named = modules(root, skip)
    tree = install(root, cache)
    dirs = _pc_dirs(tree)
    ported = sorted({f.stem for d in dirs for f in d.glob("*.pc")})
    rest = [m for m in named if m["name"] not in ported]
    if (ported or rest) and not shutil.which("pkg-config"):
        m = rest[0] if rest else {"file": "vcpkg.json", "name": ported[0]}
        raise Failed(f"{m['file']}:1:1: error: the build files name libraries (`{m['name']}`, ...) and pkg-config is "
                     "not on PATH to give their flags: install pkg-config, or name no library")
    for m in rest:
        r = _pkg_config(["--exists", "--print-errors", m["name"]], dirs)
        if r.returncode != 0:
            raise Failed(f"{m['file']}:1:1: error: {m['file']} names the pkg-config module `{m['name']}`, which is "
                         "neither on this machine nor brought by a port of vcpkg.json: "
                         + " ".join((r.stderr + r.stdout).split())[:800])
    return {"tree": tree, "dirs": dirs, "ported": ported, "named": [m["name"] for m in rest]}


def _bare_libs(tree: Path, said: str) -> list[str]:
    """The library files of the installed tree no .pc file's answer names, by path."""
    t = _triplet(tree)
    if t is None:
        return []
    known = {x[2:] for x in said.split() if x.startswith("-l")}
    known |= {Path(x).name for x in said.split() if x.endswith((".a", ".so"))}
    out = []
    for f in sorted((t / "lib").glob("lib*.a")) + sorted((t / "lib").glob("lib*.so")):
        if f.stem[3:] not in known and f.name not in known:
            out.append(str(f))
    return out


def flags(root: Path, skip: set[str], cache: Path, what: str) -> str:
    """The compile flags (`cflags`) or the link flags (`libs`) of the named libraries; '' when none is named."""
    got = resolve(root, skip, cache)
    out: list[str] = []
    for mods, more in ((got["ported"], ["--static"] if what == "libs" else []), (got["named"], [])):
        if not mods:
            continue
        r = _pkg_config([f"--{what}", *more, *mods], got["dirs"])
        if r.returncode != 0:
            raise Failed(f"vcpkg.json:1:1: error: pkg-config gave no {what} for {', '.join(mods[:8])}: "
                         + " ".join((r.stderr + r.stdout).split())[:800])
        out.append(r.stdout.strip())
    t = _triplet(got["tree"]) if got["tree"] else None
    if t is not None:
        if what == "cflags" and (t / "include").is_dir():
            out.append(f"-I{t / 'include'}")
        if what == "libs" and (t / "lib").is_dir():
            bare = _bare_libs(got["tree"], " ".join(out))
            out.insert(0, f"-L{t / 'lib'}")
            if bare:                               # no .pc file gives their order: the linker looks through them all
                out.insert(1, " ".join(["-Wl,--start-group", *bare, "-Wl,--end-group"]))
    return " ".join(x for x in out if x)


def packages(root: Path, skip: set[str], cache: Path) -> list[dict]:
    """Every library the build files name, in the common form. A port's version is the installed one when its
    manifest was installed here, else the one the manifest asks for; a module's is pkg-config's. Nothing is
    fetched."""
    out, seen = [], set()

    def add(name: str, file: str, version: str = "") -> None:
        if name not in SYSTEM and name not in seen:
            seen.add(name)
            out.append({"name": name, **({"version": version} if version else {}), "file": file})
    try:
        man, tree = manifest(root), _tree(root, cache)
    except Failed:
        man = tree = None
    have = _installed(tree) if tree and (tree / "ok").is_file() else {}
    for p in man["ports"] if man else []:
        add(p["name"], "vcpkg.json", (have.get(p["name"]) or p["version"]).split("#")[0])
    dirs, pc = _pc_dirs(tree), shutil.which("pkg-config")
    for m in modules(root, skip):
        r = _pkg_config(["--modversion", m["name"]], dirs) if pc and m["name"] not in seen else None
        add(m["name"], m["file"], r.stdout.strip().splitlines()[0] if r and r.returncode == 0 and r.stdout.strip() else "")
    for f in build_files(root, skip):
        text = _text(f)
        for rx in OTHER:
            for m in re.finditer(rx, text):
                add(m.group(1), f.relative_to(root).as_posix())
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", nargs="?", default="list", choices=("list", "fetch", "cflags", "libs"))
    ap.add_argument("--skip", nargs="*", default=[])
    ap.add_argument("--cache", default=".tak-build/deps")
    a = ap.parse_args()
    root, skip, cache = Path.cwd(), {".git", "vcpkg_installed", *a.skip}, Path(a.cache)
    if a.what == "list":
        print(json.dumps({"packages": packages(root, skip, cache)}))
        return
    try:
        if a.what == "fetch":
            got = resolve(root, skip, cache)
            ports = _installed(got["tree"]) if got["tree"] else {}
            print(f"{len(ports)} ports installed" + (": " + " ".join(f"{k}:{v}" for k, v in sorted(ports.items()))
                                                     if ports else " (vcpkg.json names none)")
                  + f"; {len(got['named'])} pkg-config modules of the machine"
                  + (": " + " ".join(got["named"]) if got["named"] else ""))
        else:
            print(flags(root, skip, cache, a.what))
    except Failed as e:
        print(e, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
