"""The libraries of a JVM target (Java, Kotlin, Scala): a build file names them as Maven coordinates, the kit's
script (profiles/targets/java/packages/maven.py) fetches them, and every command of the three profiles has them on
its class path. No network and no Maven here: `mvn` is a stand-in that hands back jars the test made (no LLM)."""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ROOT, profiles_at

from tak.testing.translated.junit import parse_junit

SCRIPT = ROOT / "profiles" / "targets" / "java" / "packages" / "maven.py"
needs_jdk = pytest.mark.skipif(not (shutil.which("javac") and shutil.which("jar")),
                               reason="no JDK on PATH (source ~/.local/opt/toolchains.env)")

# what the script asks of Maven: `mvn -q -B -f <pom> dependency:build-classpath -Dmdep.outputFile=<file> ...`
FAKE_MVN = '''#!{python}
import os, re, sys
args = sys.argv[1:]
pom = args[args.index("-f") + 1]
out = next(a.split("=", 1)[1] for a in args if a.startswith("-Dmdep.outputFile="))
repo = os.environ["FAKE_MVN_REPO"]
with open(os.path.join(repo, "calls.log"), "a") as f:
    f.write(pom + "\\n")
jars = []
for g, a, v in re.findall(r"<groupId>([^<]+)</groupId>\\s*<artifactId>([^<]+)</artifactId>\\s*<version>([^<]+)</version>",
                          open(pom).read()):
    if g == "tak.local":
        continue
    j = os.path.join(repo, a + "-" + v + ".jar")
    if not os.path.isfile(j):
        print("[ERROR] Could not find artifact " + g + ":" + a + ":jar:" + v + " in central")
        sys.exit(1)
    jars.append(j)
with open(out, "w") as f:
    f.write("\\n".join(jars))
'''


def _put(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)


@pytest.fixture
def maven(tmp_path, monkeypatch):
    """A stand-in `mvn` first on PATH and its repository folder: a library is there once `<artifact>-<version>.jar`
    is; `calls.log` has a line per run."""
    repo, bin_ = tmp_path / "repo", tmp_path / "bin"
    repo.mkdir()
    bin_.mkdir()
    (bin_ / "mvn").write_text(FAKE_MVN.format(python=sys.executable))
    (bin_ / "mvn").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_MVN_REPO", str(repo))
    return repo


def _calls(repo: Path) -> int:
    return len((repo / "calls.log").read_text().splitlines()) if (repo / "calls.log").exists() else 0


def _script(cwd: Path, *args: str, env: dict | None = None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True, check=False,
                          env=env)


def test_the_script_lists_the_coordinates_of_pom_gradle_and_sbt_files(tmp_path):
    import json
    _put(tmp_path, {
        "pom.xml": '<project xmlns="http://maven.apache.org/POM/4.0.0">\n<properties><v.cli>1.9.0</v.cli></properties>\n'
                   "<dependencyManagement><dependencies><dependency><groupId>m</groupId><artifactId>managed</artifactId>"
                   "<version>1</version></dependency></dependencies></dependencyManagement>\n"
                   "<dependencies>\n<dependency><groupId>commons-cli</groupId><artifactId>commons-cli</artifactId>"
                   "<version>${v.cli}</version></dependency>\n</dependencies>\n"
                   "<build><plugins><plugin><groupId>p</groupId><artifactId>plugin</artifactId><dependencies><dependency>"
                   "<groupId>p</groupId><artifactId>of-plugin</artifactId><version>1</version></dependency></dependencies>"
                   "</plugin></plugins></build>\n</project>\n",
        "build.gradle.kts": 'plugins {\n    kotlin("jvm") version "2.0.0"\n}\nbuildscript { dependencies {\n'
                            '    classpath("org.x:a-plugin:1.0")\n} }\ndependencies {\n    implementation(kotlin("stdlib"))\n'
                            '    implementation("com.squareup.okio:okio-jvm:3.9.0")\n'
                            '    implementation(platform("org.bom:bom:2.0"))\n'
                            '    testImplementation("org.t:t-lib:0.1")\n}\n',
        "sub/build.gradle": "dependencies {\n    api 'org.g:groovy-form:1.2'\n    runtimeOnly(\"org.g:brackets:3\")\n}\n",
        "build.sbt": 'scalaVersion := "3.3.1"\nlibraryDependencies += "com.lihaoyi" %% "fansi" % "0.5.0"\n'
                     'libraryDependencies += "org.j" % "plain" % "1.0" % Test\n',
        "project/plugins.sbt": 'addSbtPlugin("com.x" % "sbt-thing" % "1.0")\n',
        "src/test/resources/pom.xml": "<project><dependencies><dependency><groupId>data</groupId>"
                                      "<artifactId>only</artifactId><version>1</version></dependency></dependencies></project>",
        "lib/vendored.jar": "jar", ".tak-build/deps/built.jar": "jar"})
    r = _script(tmp_path, "list", "--skip", ".tak-build")
    got = sorted((e["name"], e.get("version", ""), e["file"]) for e in json.loads(r.stdout)["packages"])
    assert got == [("com.lihaoyi:fansi", "0.5.0", "build.sbt"),
                   ("com.squareup.okio:okio-jvm", "3.9.0", "build.gradle.kts"),
                   ("commons-cli:commons-cli", "1.9.0", "pom.xml"),
                   ("org.bom:bom", "2.0", "build.gradle.kts"),
                   ("org.g:brackets", "3", "sub/build.gradle"),
                   ("org.g:groovy-form", "1.2", "sub/build.gradle"),
                   ("org.j:plain", "1.0", "build.sbt"),
                   ("org.t:t-lib", "0.1", "build.gradle.kts"),
                   ("vendored", "", "lib/vendored.jar")]


def test_a_fetch_asks_maven_once_and_fails_with_maven_s_words(tmp_path, maven):
    """The answer is kept by what was asked: the same libraries again run no tool, another version asks again. No
    library named: nothing runs, the class path is empty. A library Maven does not have, a library with no version
    and a machine without Maven each fail with the reason, on the file that names the library."""
    p = tmp_path / "p"
    _put(p, {"build.gradle.kts": 'dependencies {\n    implementation(kotlin("stdlib"))\n}\n'})
    r = _script(p, "classpath")
    assert (r.returncode, r.stdout.strip(), _calls(maven)) == (0, "", 0) and not (p / ".tak-build").exists()
    assert _script(p, "add-reads").stdout.strip() == ""
    for n in ("tiny-1.0", "other_3-2.0"):
        (maven / f"{n}.jar").write_text("jar")
    _put(p, {"build.gradle.kts": 'dependencies {\n    implementation("org.tiny:tiny:1.0")\n}\n',
             "build.sbt": 'libraryDependencies += "org.o" %% "other" % "2.0"\n',
             "src/main/java/module-info.java": "// module not.this {\nopen module org . calc {\n}\n",
             "src/test/java/module-info.java": "module the.tests {\n}\n"})
    r = _script(p, "classpath")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().split(os.pathsep) == [str(maven / "tiny-1.0.jar"), str(maven / "other_3-2.0.jar")]
    assert _script(p, "classpath").stdout == r.stdout and _calls(maven) == 1          # kept: Maven ran once
    assert _script(p, "fetch").stdout.startswith("2 jars on the class path: tiny-1.0.jar other_3-2.0.jar")
    assert _script(p, "add-reads").stdout.strip() == "org.calc=ALL-UNNAMED"
    no_maven = {**os.environ, "PATH": os.pathsep.join(x for x in os.environ["PATH"].split(os.pathsep)
                                                       if not (Path(x) / "mvn").exists())}
    assert _script(p, "classpath", env=no_maven).stdout == r.stdout                    # the kept answer needs no Maven
    _put(p, {"build.gradle.kts": 'dependencies {\n    implementation("org.tiny:tiny:9.9")\n}\n'})
    r = _script(p, "classpath")
    assert r.returncode == 1 and r.stdout == "" and _calls(maven) == 2
    assert r.stderr.startswith("build.gradle.kts:1:1: error: ") and "Could not find artifact org.tiny:tiny:jar:9.9" in r.stderr
    r = _script(p, "fetch", env=no_maven)
    assert r.returncode == 1 and "is not on PATH" in r.stderr and "org.tiny:tiny:9.9" in r.stderr
    _put(p, {"build.gradle.kts": 'dependencies {\n    implementation("org.tiny:tiny")\n}\n'})
    r = _script(p, "classpath")
    assert r.returncode == 1 and "with no version" in r.stderr and _calls(maven) == 2
    _put(p, {"build.gradle.kts": "", "pom.xml": "<project><dependencies>"})
    r = _script(p, "classpath")
    assert r.returncode == 1 and r.stderr.startswith("pom.xml:1:1: error: ") and "not XML" in r.stderr


def test_a_pom_s_entry_is_asked_for_whole_with_its_repositories(tmp_path, maven):
    """A <dependency> goes to Maven as written (its exclusions, its scope), with the properties filled in and the
    file's <repositories> and <dependencyManagement>: what the pom means is Maven's to read, not the script's."""
    (maven / "tiny-1.0.jar").write_text("jar")
    _put(tmp_path, {"pom.xml": '<project xmlns="http://maven.apache.org/POM/4.0.0">\n'
                               "<properties><tiny>1.0</tiny></properties>\n"
                               "<repositories><repository><id>own</id><url>https://repo.example/m2</url></repository>"
                               "</repositories>\n<dependencies><dependency><groupId>org.tiny</groupId>"
                               "<artifactId>tiny</artifactId><version>${tiny}</version><exclusions><exclusion>"
                               "<groupId>x</groupId><artifactId>y</artifactId></exclusion></exclusions></dependency>"
                               "</dependencies>\n</project>\n"})
    assert _script(tmp_path, "classpath").stdout.strip() == str(maven / "tiny-1.0.jar")
    asked = next((tmp_path / ".tak-build" / "deps").glob("*.pom.xml")).read_text()
    assert "<version>1.0</version>" in asked and "<exclusion>" in asked and "https://repo.example/m2" in asked


def test_the_three_jvm_profiles_fetch_with_the_script_and_list_with_it():
    from tak.profiles import pairs
    profiles_at(ROOT / "profiles")
    for lang in ("java", "kotlin", "scala"):
        t = pairs.load_profile("python", lang).target
        assert t.spike_install.startswith(f"python3 {ROOT}/profiles/targets/{lang}/packages/maven.py fetch"), lang
        for cmd in (t.check, t.build, t.test, t.test_list["cmd"], t.snippet_run):
            assert "/packages/maven.py classpath" in cmd and "{target_dir}" not in cmd, (lang, cmd[:200])
        assert "pom.xml" in t.packages["files"] and t.spike_template.format(name="n", deps="").strip()
    assert (ROOT / "profiles/targets/kotlin/packages/maven.py").read_text() == SCRIPT.read_text()
    assert (ROOT / "profiles/targets/scala/packages/maven.py").read_text() == SCRIPT.read_text()


def test_the_compiler_s_own_library_is_no_library_from_outside(tmp_path):
    """A pom.xml of a Kotlin project names kotlin-stdlib (Maven needs the line), an sbt file may name Scala's: the
    Kotlin and Scala profiles' reader lists neither and fetches neither. For Java code the same line is a library
    from outside."""
    import json
    _put(tmp_path, {"pom.xml": "<project><dependencies>"
                               "<dependency><groupId>org.jetbrains.kotlin</groupId><artifactId>kotlin-stdlib</artifactId>"
                               "<version>2.0.0</version></dependency>"
                               "<dependency><groupId>org.jetbrains.kotlin</groupId><artifactId>kotlin-test-junit</artifactId>"
                               "<version>2.0.0</version></dependency>"
                               "<dependency><groupId>org.scala-lang</groupId><artifactId>scala3-library_3</artifactId>"
                               "<version>3.3.1</version></dependency></dependencies></project>"})

    def names(lang: str) -> list[str]:
        r = subprocess.run([sys.executable, str(ROOT / "profiles/targets" / lang / "packages/maven.py"), "list"],
                           cwd=tmp_path, capture_output=True, text=True, check=True)
        return [e["name"] for e in json.loads(r.stdout)["packages"]]
    assert names("kotlin") == ["org.scala-lang:scala3-library_3"]
    assert names("scala") == ["org.jetbrains.kotlin:kotlin-stdlib", "org.jetbrains.kotlin:kotlin-test-junit"]
    assert len(names("java")) == 3


PROJECTS = {
    "java": {
        "tool": "javac", "jar": "tiny-1.0.jar", "manifest": "pom.xml",
        "files": {
            "pom.xml": '<project xmlns="http://maven.apache.org/POM/4.0.0">\n  <modelVersion>4.0.0</modelVersion>\n'
                       "  <groupId>org.calc</groupId>\n  <artifactId>calc</artifactId>\n  <version>0</version>\n"
                       "  <dependencies>\n    <dependency>\n      <groupId>org.tiny</groupId>\n"
                       "      <artifactId>tiny</artifactId>\n      <version>1.0</version>\n    </dependency>\n"
                       "  </dependencies>\n</project>\n",
            "src/main/java/module-info.java": "module org.calc {\n    exports org.calc;\n}\n",
            "src/main/java/org/calc/Calc.java": "package org.calc;\n\npublic final class Calc {\n    private Calc() {\n    }\n\n"
                                                "    public static int twice(int a) {\n"
                                                "        return a * org.tiny.Tiny.two();\n    }\n}\n",
            "src/test/java/org/calc/CalcTest.java": "package org.calc;\n\npublic class CalcTest {\n"
                                                    "    public void testLib() {\n"
                                                    "        if (Calc.twice(2) != 4 || org.tiny.Tiny.two() != 2) {\n"
                                                    "            throw new AssertionError(\"no\");\n        }\n    }\n}\n",
            "examples/acc_x.java": "public class acc_x {\n    public static void main(String[] a) {\n"
                                   "        System.out.println(org.calc.Calc.twice(21) + org.tiny.Tiny.two());\n    }\n}\n"},
        "test": "src/test/java/org/calc/CalcTest.java", "snippet": "examples/acc_x.java"},
    "kotlin": {
        "tool": "kotlinc", "jar": "tiny-1.0.jar", "manifest": "build.gradle.kts",
        "files": {
            "build.gradle.kts": 'plugins {\n    kotlin("jvm") version "2.0.0"\n}\n\ndependencies {\n'
                                '    implementation("org.tiny:tiny:1.0")\n}\n',
            "src/main/kotlin/org/calc/Calc.kt": "package org.calc\n\nobject Calc {\n"
                                                "    fun twice(a: Int): Int = a * org.tiny.Tiny.two()\n}\n",
            "src/test/kotlin/org/calc/CalcTest.kt": "package org.calc\n\nimport kotlin.test.assertEquals\n\n"
                                                    "class CalcTest {\n    fun testLib() = assertEquals(4, Calc.twice(org.tiny.Tiny.two()))\n}\n",
            "examples/acc_x.kt": "fun main() {\n    println(org.calc.Calc.twice(21) + org.tiny.Tiny.two())\n}\n"},
        "test": "src/test/kotlin/org/calc/CalcTest.kt", "snippet": "examples/acc_x.kt"},
    "scala": {
        "tool": "scalac", "jar": "tiny_3-1.0.jar", "manifest": "build.sbt",
        "files": {
            "build.sbt": 'scalaVersion := "3.3.1"\n\nlibraryDependencies += "org.tiny" %% "tiny" % "1.0"\n',
            "src/main/scala/org/calc/Calc.scala": "package org.calc\n\nobject Calc:\n"
                                                  "  def twice(a: Int): Int = a * org.tiny.Tiny.two()\n",
            "src/test/scala/org/calc/CalcTest.scala": "package org.calc\n\nclass CalcTest:\n"
                                                      "  def testLib(): Unit = assert(Calc.twice(org.tiny.Tiny.two()) == 4)\n",
            "examples/acc_x.scala": "object acc_x:\n  def main(args: Array[String]): Unit =\n"
                                    "    println(org.calc.Calc.twice(21) + org.tiny.Tiny.two())\n"},
        "test": "src/test/scala/org/calc/CalcTest.scala", "snippet": "examples/acc_x.scala"},
}


def _tiny_jar(work: Path, out: Path) -> None:
    """A library made here: the class org.tiny.Tiny with `static int two()`."""
    _put(work, {"org/tiny/Tiny.java": "package org.tiny;\n\npublic final class Tiny {\n    private Tiny() {\n    }\n\n"
                                      "    public static int two() {\n        return 2;\n    }\n}\n"})
    subprocess.run(["javac", "--release", "17", "-d", str(work / "classes"), str(work / "org/tiny/Tiny.java")], check=True)
    subprocess.run(["jar", "cf", str(out), "-C", str(work / "classes"), "."], check=True)


@needs_jdk
@pytest.mark.parametrize("lang", sorted(PROJECTS))
def test_a_library_a_build_file_names_is_on_the_class_path_of_every_command(lang, tmp_path, maven):
    """The profile's own commands on a small program that calls a library: the build and its check of the tests, a
    test round, and a snippet run in a folder of its own. Without the library's line the build fails on the name."""
    from tak.profiles import pairs
    c = PROJECTS[lang]
    if not shutil.which(c["tool"]):
        pytest.skip(f"{c['tool']} is not on this machine")
    _tiny_jar(tmp_path / "lib", maven / c["jar"])
    profiles_at(ROOT / "profiles")
    t = pairs.load_profile("python", lang).target
    p, case = tmp_path / "p", tmp_path / "case"
    _put(p, c["files"])
    case.mkdir()

    def sh(cmd: str, cwd: Path = p):
        return subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True, timeout=1200, check=False)
    r = sh(t.check)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    r = sh(t.test.replace("{filter}", ""))
    got = {(x["path"], x["name"]): x["status"] for x in parse_junit(r.stdout)["tests"]}
    assert got == {(c["test"], "testLib"): "pass"}, (got, r.stderr[-2000:])
    r = sh(t.snippet_run.format(target=shlex.quote(str(p)), file=shlex.quote(str(p / c["snippet"])), name="acc_x",
                                tmp=shlex.quote(str(case))), cwd=case)
    assert r.stdout.strip() == "44", r.stderr[-2000:]
    assert _calls(maven) == 1                               # one fetch served the three commands
    (p / c["manifest"]).unlink()
    r = sh(t.check)
    assert r.returncode != 0 and "tiny" in (r.stdout + r.stderr).lower()


POM = ('<project xmlns="http://maven.apache.org/POM/4.0.0">\n  <modelVersion>4.0.0</modelVersion>\n'
       "  <groupId>tak.local</groupId>\n  <artifactId>spike-click</artifactId>\n  <version>0</version>\n"
       "  <dependencies>\n    <dependency>\n      <groupId>{g}</groupId>\n      <artifactId>{a}</artifactId>\n"
       "      <version>{v}</version>\n    </dependency>\n  </dependencies>\n</project>\n")


@needs_jdk
def test_a_chosen_library_s_spike_is_fetched_built_and_compared_with_the_decision(tmp_path, maven):
    """The dependency step of a run to Java, on the kit's own profile: the resolver's spike (a pom.xml, a module, a
    program that calls the library) is fetched and built by tak, and the library it names is compared with the
    decision. A version Maven does not have is a failed fetch, said apart from a build error."""
    from conftest import make_ws
    from helpers.deps import write_list
    from helpers.flow import tak

    from tak.core.util import write_json
    from tak.source import deps
    _tiny_jar(tmp_path / "lib", maven / "tiny-1.0.jar")
    ws = make_ws(tmp_path / "w", "tiny-py", "python-java", sets=(), kit_profiles=True)
    assert tak("deps", "scan", "--ws", str(ws.root)) == 0
    write_list(ws)
    assert deps.verify_list(ws)["ok"]
    deps.finalize(ws)
    entry = deps.packages(ws)["click"]
    write_json(deps.decision_path(ws, "click"),
               {"dep": "click", "category": "framework", "strategy": "swap", "facade": False,
                "packages": [{"name": "org.tiny:tiny", "version": "1.0"}],
                "surface": [{"symbol": s["symbol"], "target": "x", "notes": ""} for s in entry["surface"]],
                "gaps": [], "io": "none", "env": [], "conventions": "one command class per command", "slice": None,
                "rationale": "test"})
    d = deps.spike_dir(ws, "click")
    _put(d, {"pom.xml": POM.format(g="org.tiny", a="tiny", v="1.0"),
             "src/main/java/module-info.java": "module spike {\n}\n",
             "src/main/java/spike/Main.java": "package spike;\n\npublic final class Main {\n"
                                              "    public static void main(String[] a) {\n"
                                              "        System.out.println(org.tiny.Tiny.two());\n    }\n}\n"})
    r = deps.verify_dep(ws, "click")
    assert r["ok"] and r["spike"]["ok"] and not r["spike"]["packages"], r
    assert (Path(r["spike"]["dir"]) / ".tak-build/classes/spike/Main.class").is_file()
    _put(d, {"pom.xml": POM.format(g="org.tiny", a="tiny", v="7.7")})
    r = deps.verify_dep(ws, "click")
    assert not r["ok"] and r["errors"][0].startswith("fetch failed") and "org.tiny:tiny:jar:7.7" in r["errors"][0], r
    shutil.copy(maven / "tiny-1.0.jar", maven / "other-1.0.jar")
    _put(d, {"pom.xml": POM.format(g="org.other", a="other", v="1.0"), "src/main/java/spike/Main.java":
             "package spike;\n\npublic final class Main {\n    public static void main(String[] a) {\n    }\n}\n"})
    r = deps.verify_dep(ws, "click")
    assert not r["ok"] and any("does not name the chosen Maven library `org.tiny:tiny`" in e for e in r["errors"]), r["errors"]
