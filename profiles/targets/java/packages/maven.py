"""The libraries a JVM project (Java, Kotlin, Scala) names in its build files, as Maven coordinates: listed for tak
(a profile's [target.packages] cmd; the form tak reads is tak/run/targetpkgs.py common_packages), and fetched for
the compilers the JVM target profiles run alone (javac, kotlinc, scalac take a class path, they fetch nothing). Run
in the folder to read.

  maven.py [list] [--skip DIR ...]   prints {"packages": [...]}: each library a build file names (`group:artifact`,
                                     its version, its file), and each .jar in the tree. Nothing is fetched.
  maven.py fetch [--skip DIR ...]    fetches the named libraries and all they need; says what it got. The fetch
                                     of a dependency spike (a profile's spike_install).
  maven.py classpath [--skip ...]    prints the jars of the named libraries and of all they need, joined by the
                                     path separator: what a compile or a run puts on its class path. Empty (and no
                                     tool run) when no build file names a library.
  maven.py add-reads [--skip ...]    Java: prints `<module>=ALL-UNNAMED` when a library is named and the code has
                                     a module-info.java, for javac's --add-reads. A library sits on the class path
                                     (the unnamed module), which a named module does not read by itself; on the
                                     module path many libraries do not load at all (two jars with one package, a
                                     jar holding a package the JDK also has).

The build files read, anywhere in the tree but in a folder named `src` (build files sit beside it; a pom.xml
below it is a test's data) and in the folders named by --skip (the build output's):
  pom.xml             the <dependency> entries of <project><dependencies>, each kept whole (scope, classifier,
                      exclusions), with the file's own <properties>, <repositories> and <dependencyManagement>
  build.gradle(.kts)  lines `implementation("group:artifact:version")` (any configuration but `classpath`, a build
                      plugin; with or without brackets; `platform(...)` is a list of versions)
  *.sbt               `"group" % "artifact" % "version"`; `%%` adds the Scala version's ending (--scala-suffix, _3)

The fetch is Maven's own: the coordinates are written into a small pom.xml in the cache folder (--cache,
.tak-build/deps: beside the classes the profiles' commands build) and `mvn dependency:build-classpath` resolves it,
from the machine's Maven repository and, for what is not there yet, from the network. Its answer is kept by the
hash of that pom, so a build that names the same libraries again runs no tool. Without `mvn` on PATH a project
that names a library fails with that reason; one that names none needs no Maven.

A library the language's own compiler brings (Kotlin's standard library, Scala's) is no library from outside: a
build file names it for its build tool, the compilers here have it already. The file `maven-own.txt` beside this
script, in the folder it is started from (each target profile's own packages/), lists such coordinates, one
`group:artifact` pattern a line; they are neither listed nor fetched.

What it does not read: a version a parent pom or a Gradle catalog gives, a Gradle repository other than Maven's
central one (the machine's Maven settings say where to fetch), an sbt setting made of variables.
"""
import argparse
import fcntl
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

POM_NS = "http://maven.apache.org/POM/4.0.0"
GRADLE = re.compile(r"""(?m)^[ \t]*(\w+)[ \t]*\(?[ \t]*(platform[ \t]*\([ \t]*|enforcedPlatform[ \t]*\([ \t]*)?"""
                    r"""["']([\w.-]+):([\w.-]+)(?::([\w.+\-\[\](),]+))?(?::([\w.-]+))?(?:@(\w+))?["']""")
SBT = re.compile(r'"([\w.-]+)"\s*(%%?%?)\s*"([\w.-]+)"\s*%\s*"([^"]+)"')
MODULE = re.compile(r"\b(?:open\s+)?module\s+([\w$]+(?:\s*\.\s*[\w$]+)*)\s*\{")
NOT_CODE = re.compile(r'"(?:\\.|[^"\\])*"?|//[^\n]*|/\*.*?(?:\*/|\Z)', re.DOTALL)


def _own() -> list[str]:
    """The coordinates the language's compiler brings itself (maven-own.txt beside the script as it was started)."""
    try:
        lines = (Path(__file__).parent / "maven-own.txt").read_text().splitlines()
    except OSError:
        return []
    return [x.strip() for x in lines if x.strip() and not x.startswith("#")]


OWN = _own()


def _files(root: Path, skip: set[str]):
    """Every file under `root`, the folders named in `skip` left unread."""
    for d, dirs, names in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in skip)
        for n in sorted(names):
            yield Path(d) / n


def build_files(root: Path, skip: set[str]) -> list[Path]:
    out = []
    for f in _files(root, skip | {"src"}):
        plugins = f.suffix == ".sbt" and f.parent.name == "project" and "addSbtPlugin" in _text(f)
        if f.name in ("pom.xml", "build.gradle", "build.gradle.kts") or (f.suffix == ".sbt" and not plugins):
            out.append(f)
    return out


def _text(f: Path) -> str:
    try:
        return f.read_text()
    except (OSError, UnicodeDecodeError):
        return ""


def _plain(e: ET.Element, props: dict) -> ET.Element:
    """A copy of an element of a pom.xml with no namespace on its names and the file's properties filled in."""
    def fill(s):
        return re.sub(r"\$\{([^}]+)\}", lambda m: props.get(m.group(1), m.group(0)), s) if s else s
    c = ET.Element(e.tag.rsplit("}", 1)[-1], dict(e.attrib))
    c.text, c.tail = fill(e.text), e.tail
    c.extend(_plain(x, props) for x in e)
    return c


def _pom(f: Path) -> dict | None:
    """{"deps": [<dependency>], "extra": [<repositories>, <dependencyManagement>]} of a pom.xml, or None: no XML."""
    try:
        root = _plain(ET.parse(f).getroot(), {})
    except (ET.ParseError, OSError):
        return None
    props = {p.tag: (p.text or "").strip() for p in root.findall("properties/*")}
    for k in ("version", "groupId"):
        v = root.findtext(k) or root.findtext(f"parent/{k}")
        if v:
            props[f"project.{k}"] = v.strip()
    root = _plain(root, props)
    return {"deps": root.findall("dependencies/dependency"),
            "extra": [x for t in ("repositories", "dependencyManagement") for x in root.findall(t)]}


def declared(root: Path, skip: set[str], scala_suffix: str = "_3") -> list[dict]:
    """Each library the build files name: {name, version, file, xml: its <dependency> for the fetch} (and
    {"extra": elements, ...} rows for a pom's repositories and version lists, {"broken": file} for a pom that is
    no XML). The compiler's own libraries (OWN) are left out."""
    return [e for e in _declared(root, skip, scala_suffix)
            if not (e.get("name") and any(fnmatch.fnmatchcase(e["name"], p) for p in OWN))]


def _declared(root: Path, skip: set[str], scala_suffix: str) -> list[dict]:
    out: list[dict] = []
    for f in build_files(root, skip):
        rel = f.relative_to(root).as_posix()
        if f.name == "pom.xml":
            pom = _pom(f)
            if pom is None:
                out.append({"broken": rel})
                continue
            for d in pom["deps"]:
                g, a = (d.findtext("groupId") or "").strip(), (d.findtext("artifactId") or "").strip()
                if g and a:
                    out.append({"name": f"{g}:{a}", "version": (d.findtext("version") or "").strip(), "file": rel,
                                "xml": d})
            out += [{"extra": x, "file": rel} for x in pom["extra"]]
            continue
        text = _text(f)
        if f.suffix == ".sbt":
            for g, op, a, v in SBT.findall(text):
                out.append({"name": f"{g}:{a}", "version": v, "file": rel,
                            "xml": _dep(g, a + (scala_suffix if len(op) > 1 else ""), v)})
            continue
        for conf, bom, g, a, v, classifier, kind in GRADLE.findall(text):
            if conf == "classpath":
                continue
            e = {"name": f"{g}:{a}", "version": v, "file": rel}
            if bom:
                m = ET.Element("dependencyManagement")
                ET.SubElement(m, "dependencies").append(_dep(g, a, v, kind="pom", scope="import"))
                out.append({**e, "extra": m, "bom": True})
            else:
                out.append({**e, "xml": _dep(g, a, v, classifier=classifier, kind=kind)})
    return out


def _dep(g: str, a: str, v: str, **more: str) -> ET.Element:
    d = ET.Element("dependency")
    for k, val in (("groupId", g), ("artifactId", a), ("version", v), ("classifier", more.get("classifier")),
                   ("type", more.get("kind")), ("scope", more.get("scope"))):
        if val:
            ET.SubElement(d, k).text = val
    return d


def packages(root: Path, skip: set[str]) -> list[dict]:
    rows = [{k: e[k] for k in ("name", "version", "file") if e.get(k)} for e in declared(root, skip) if e.get("name")]
    rows += [{"name": f.stem, "file": f.relative_to(root).as_posix()} for f in _files(root, skip) if f.suffix == ".jar"]
    return rows


class Failed(Exception):
    pass


def _fetch_pom(rows: list[dict]) -> str:
    """The pom.xml Maven resolves: every named library, the poms' repositories and version lists."""
    p = ET.Element("project", {"xmlns": POM_NS})
    for k, v in (("modelVersion", "4.0.0"), ("groupId", "tak.local"), ("artifactId", "fetch"), ("version", "0"),
                 ("packaging", "pom")):
        ET.SubElement(p, k).text = v
    deps = ET.SubElement(ET.Element("x"), "dependencies")
    seen: set[str] = set()
    for e in rows:
        x = e.get("extra") if "extra" in e else e.get("xml")
        if x is None:
            continue
        key = ET.tostring(x, encoding="unicode").strip()
        if key in seen:
            continue
        seen.add(key)
        x.tail = "\n"
        (p if "extra" in e else deps).append(x)
    p.append(deps)
    ET.indent(p)
    return ET.tostring(p, encoding="unicode") + "\n"


def classpath(root: Path, skip: set[str], cache: Path, scala_suffix: str = "_3") -> list[str]:
    """The jars of the libraries the build files name and of all they need (Maven's answer, kept by the hash of
    what was asked). [] when none is named. Failed: a library with no version, no Maven, a fetch that failed."""
    rows = declared(root, skip, scala_suffix)
    libs = [e for e in rows if e.get("name") and not e.get("bom")]
    if broken := [e["broken"] for e in rows if e.get("broken")]:
        raise Failed(f"{broken[0]}:1:1: error: {broken[0]} is not XML: the libraries it names cannot be read")
    if not libs:
        return []
    if bare := [e for e in libs if not e["version"] and not any("extra" in x for x in rows)]:
        e = bare[0]
        raise Failed(f"{e['file']}:1:1: error: {e['file']} names the library `{e['name']}` with no version: "
                     "write the version to fetch")
    pom, cache = _fetch_pom(rows), cache.resolve()      # Maven reads a path from its pom's folder
    key = hashlib.sha256(pom.encode()).hexdigest()[:16]
    kept = cache / f"{key}.classpath"
    names = ", ".join(f"{e['name']}:{e['version']}" for e in libs[:8]) + (", ..." if len(libs) > 8 else "")
    where = libs[0]["file"]

    def read() -> list[str] | None:
        try:
            jars = [x for x in kept.read_text().split("\n") if x]
        except OSError:
            return None
        return jars if all(os.path.isfile(j) for j in jars) else None
    if (jars := read()) is not None:
        return jars
    mvn = shutil.which("mvn")
    if not mvn:
        raise Failed(f"{where}:1:1: error: the build files name {len(libs)} libraries ({names}) and Maven (`mvn`) "
                     "is not on PATH to fetch them: install Maven, or name no library")
    cache.mkdir(parents=True, exist_ok=True)
    with open(cache / "lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)          # one fetch at a time in a folder: the others read its answer
        if (jars := read()) is not None:
            return jars
        asked, got = cache / f"{key}.pom.xml", cache / f"{key}.{os.getpid()}.tmp"
        asked.write_text(pom)
        try:
            r = subprocess.run([mvn, "-q", "-B", "-f", str(asked), "dependency:build-classpath",
                                f"-Dmdep.outputFile={got}", "-Dmdep.pathSeparator=\n"],
                               capture_output=True, text=True, check=False, timeout=3600)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise Failed(f"{where}:1:1: error: Maven did not run to fetch {names}: {e}") from e
        if r.returncode != 0 or not got.is_file():
            said = [x for x in (r.stdout + r.stderr).splitlines() if x.startswith("[ERROR]") and x[7:].strip()]
            got.unlink(missing_ok=True)
            raise Failed(f"{where}:1:1: error: Maven could not fetch the libraries the build files name ({names}): "
                         + (" ".join(x[7:].strip() for x in said[:4])[:1500] or f"mvn ended with {r.returncode} "
                            "and wrote no class path"))
        os.replace(got, kept)
    return read() or []


def add_reads(root: Path, skip: set[str]) -> str:
    """`<module>=ALL-UNNAMED` for the module the code declares (the first module-info.java outside the tests),
    when a build file names a library; else ''."""
    if not any(e.get("name") and not e.get("bom") for e in declared(root, skip)):
        return ""
    for f in _files(root, skip):
        if f.name != "module-info.java" or f.relative_to(root).parts[:2] == ("src", "test"):
            continue
        code = NOT_CODE.sub(lambda m: '""' if m.group().startswith('"') else " ", _text(f))
        if m := MODULE.search(code):
            return re.sub(r"\s+", "", m.group(1)) + "=ALL-UNNAMED"
    return ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", nargs="?", default="list", choices=("list", "fetch", "classpath", "add-reads"))
    ap.add_argument("--skip", nargs="*", default=[])
    ap.add_argument("--cache", default=".tak-build/deps")
    ap.add_argument("--scala-suffix", default="_3")
    a = ap.parse_args()
    root, skip = Path.cwd(), {".git", *a.skip}
    if a.what == "list":
        print(json.dumps({"packages": packages(root, skip)}))
    elif a.what == "add-reads":
        print(add_reads(root, skip))
    else:
        try:
            jars = classpath(root, skip, Path(a.cache), a.scala_suffix)
        except Failed as e:
            print(e, file=sys.stderr)
            sys.exit(1)
        if a.what == "classpath":
            print(os.pathsep.join(jars))
        else:
            print(f"{len(jars)} jars on the class path" + (": " + " ".join(Path(j).name for j in jars) if jars else
                                                           " (no build file names a library)"))


if __name__ == "__main__":
    main()
