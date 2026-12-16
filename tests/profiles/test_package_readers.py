"""The packages readers the kit ships beside target profiles (profiles/targets/<t>/packages/): each
reads a folder with the files of one package system and prints the common form (tak/source/deps.py
common_packages), the direct packages the manifest names and what lockfiles pin and vendor or install folders hold.
No tool of the language runs: the files are written by hand here (no LLM)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ROOT, profiles_at

from tak.run.targetpkgs import common_packages

T = ROOT / "profiles" / "targets"


def _write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)


def _read(root: Path, script: Path, *args: str) -> list[tuple]:
    r = subprocess.run([sys.executable, str(script), *args], cwd=root, capture_output=True, text=True, check=True)
    rows = common_packages(json.loads(r.stdout))
    return sorted((e["name"], e.get("file", ""), e["direct"], e.get("version", ""), e.get("source", ""),
                   e.get("note", "")[:20]) for e in rows)


def _git(root: Path) -> None:
    subprocess.run(["git", "init", "-q", str(root)], check=True)


@pytest.mark.parametrize("repo", [False, True])
def test_cargo_reads_manifests_and_what_the_lockfile_pins(tmp_path, repo):
    _write(tmp_path, {
        "Cargo.toml": '[package]\nname = "t"\n[dependencies]\nserde = "1"\nown = { path = "own" }\n'
                      'clap = { version = "4", package = "clap-x" }\n[dev-dependencies]\nproptest = "1"\n'
                      '[target.\'cfg(unix)\'.dependencies]\nlibc = "0.2"\n',
        "own/Cargo.toml": '[package]\nname = "own"\n[dependencies]\nshared = { workspace = true }\n',
        "Cargo.lock": '[[package]]\nname = "t"\nversion = "0.1.0"\n\n[[package]]\nname = "serde"\nversion = "1.0.1"\n'
                      'source = "registry+https://github.com/rust-lang/crates.io-index"\n',
        "target/debug/Cargo.toml": '[dependencies]\nbuilt = "1"\n'})
    if repo:
        _git(tmp_path)
        (tmp_path / ".gitignore").write_text("/target\n")
    got = _read(tmp_path, T / "rust" / "packages" / "cargo.py", "--skip", "target")
    assert got == [("clap-x", "Cargo.toml", True, "", "", ""), ("libc", "Cargo.toml", True, "", "", ""),
                   ("proptest", "Cargo.toml", True, "", "", ""),
                   ("serde", "Cargo.lock", False, "1.0.1", "registry", ""), ("serde", "Cargo.toml", True, "", "", "")]


@pytest.mark.parametrize("repo", [False, True])
def test_gomod_reads_requires_go_sum_and_a_vendor_folder(tmp_path, repo):
    _write(tmp_path, {
        "go.mod": "module x\n\nrequire golang.org/x/text v0.3.0 // indirect\nrequire (\n\tgithub.com/a/b v1.2.0\n"
                  "\tlocal/mod v0.0.0\n)\nreplace local/mod => ./mod\n",
        "go.sum": "golang.org/x/text v0.3.0 h1:x\ngolang.org/x/text v0.3.0/go.mod h1:y\n",
        "vendor/github.com/a/b/b.go": "package b\n",
        "bin/go.mod": "module built\nrequire z/z v1.0.0\n"})
    if repo:
        _git(tmp_path)
        (tmp_path / ".gitignore").write_text("/bin\n")
    got = _read(tmp_path, T / "go" / "packages" / "gomod.py", "--skip", "bin")
    assert got == [("github.com/a/b", "go.mod", True, "", "", ""), ("golang.org/x/text", "go.mod", True, "", "", ""),
                   ("golang.org/x/text", "go.sum", False, "", "", ""),
                   ("vendor", "vendor/", False, "", "", "holds copies of pack")]


@pytest.mark.parametrize("repo", [False, True])
def test_npm_reads_package_json_locks_and_installed_packages(tmp_path, repo):
    _write(tmp_path, {
        "package.json": json.dumps({"dependencies": {"vue": "^3", "own": "file:../own", "rel": "./rel"},
                                    "devDependencies": {"vitest": "1"}, "bundleDependencies": ["vue"]}),
        "package-lock.json": json.dumps({"packages": {"": {}, "node_modules/vue": {"version": "3.5.0"},
                                                      "node_modules/own": {"link": True}}}),
        "yarn.lock": "# a comment\nvue@^3:\n  version 3.5.0\n",
        "node_modules/vue/package.json": "{}",
        "dist/package.json": json.dumps({"dependencies": {"built": "1"}})})
    if repo:
        _git(tmp_path)
        (tmp_path / ".gitignore").write_text("/node_modules\n/dist\n")
    got = _read(tmp_path, T / "ts" / "packages" / "npm.py", "--skip", "dist", "node_modules")
    assert got == [("node_modules", "node_modules/", False, "", "", "holds installed pack"),
                   ("vitest", "package.json", True, "", "", ""),
                   ("vue", "package-lock.json", False, "3.5.0", "", ""), ("vue", "package.json", True, "", "", ""),
                   ("yarn.lock", "yarn.lock", False, "", "", "pins packages (anoth")]
    assert (T / "js" / "packages" / "npm.py").resolve() == (T / "ts" / "packages" / "npm.py").resolve()


@pytest.mark.parametrize("repo", [False, True])
def test_jpms_reads_requires_and_jars_in_the_tree(tmp_path, repo):
    _write(tmp_path, {
        "src/main/java/module-info.java": 'module m {\n  requires java.base;\n  requires transitive com.google.gson;\n'
                                          '  requires static jdk.unsupported;\n  // requires not.this;\n'
                                          '  /* requires nor.that; */\n  requires org . slf4j ;\n}\n',
        "lib/x.jar": "jar",
        ".tak-build/y.jar": "built"})
    if repo:
        _git(tmp_path)
        (tmp_path / ".gitignore").write_text("/.tak-build\n")
    got = _read(tmp_path, T / "java" / "packages" / "jpms.py", "--skip", ".tak-build")
    assert got == [("com.google.gson", "src/main/java/module-info.java", True, "", "", ""),
                   ("org.slf4j", "src/main/java/module-info.java", True, "", "", ""),
                   ("x.jar", "lib/x.jar", False, "", "", "is a compiled librar")]
    # a library a pom.xml names (the build fetches it: maven.py) is listed by its coordinates, with its version
    _write(tmp_path, {"pom.xml": "<project><dependencies><dependency><groupId>commons-cli</groupId>"
                                 "<artifactId>commons-cli</artifactId><version>1.9.0</version></dependency>"
                                 "</dependencies></project>\n"})
    got = _read(tmp_path, T / "java" / "packages" / "jpms.py", "--skip", ".tak-build")
    assert ("commons-cli:commons-cli", "pom.xml", True, "1.9.0", "", "") in got and len(got) == 4


def test_each_profile_names_its_reader_and_the_reader_exists():
    """The targets with a package system of their own files name the kit's reader in [target.packages] (Kotlin and
    Scala name the Java target's reader of Maven coordinates, a link in their own folder)."""
    import tomllib
    for t, tool in (("rust", "cargo"), ("go", "gomod"), ("js", "npm"), ("ts", "npm"), ("java", "jpms"),
                    ("kotlin", "maven"), ("scala", "maven")):
        pk = tomllib.loads((T / t / "target.toml").read_text())["target"]["packages"]
        assert pk["reader"] == "json" and f"{{target_dir}}/packages/{tool}.py" in pk["cmd"], t
        assert (T / t / "packages" / f"{tool}.py").is_file(), t


def _wheel(d: Path, name: str, ver: str) -> None:
    """A wheel made by hand (no build tool, no network): one module of that name."""
    import base64
    import hashlib
    import zipfile
    files = {f"{name}/__init__.py": "X = 1\n",
             f"{name}-{ver}.dist-info/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {ver}\n",
             f"{name}-{ver}.dist-info/WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\n"
                                              "Tag: py3-none-any\n"}
    rec = "".join(f"{k},sha256={base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b'=').decode()},"
                  f"{len(v)}\n" for k, v in files.items())
    files[f"{name}-{ver}.dist-info/RECORD"] = rec + f"{name}-{ver}.dist-info/RECORD,,\n"
    d.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(d / f"{name}-{ver}-py3-none-any.whl", "w") as z:
        for k, v in files.items():
            z.writestr(k, v)


def test_pyproject_lists_requirements_and_a_spike_fetch_installs_them(tmp_path):
    """The Python target's spike fetch (spike_install): a virtual environment in the spike, pip installs what
    pyproject.toml and requirements*.txt name, and each module the code imports at its top level must be found
    there. A name the index does not have, or an import no requirement provides, fails the fetch, as npm install
    does; an import in a try, the standard library and the folder's own modules are never asked for."""
    import os
    import shutil
    script = T / "python" / "packages" / "pip.py"
    spike = tmp_path / "spike"
    _write(spike, {"pyproject.toml": '[project]\nname = "s"\nversion = "0"\ndependencies = ["tinypkg>=1"]\n'
                                     '[project.optional-dependencies]\ndev = ["tinydev"]\n',
                   "requirements-dev.txt": "# tools\ntinydev==0.1\n",
                   "main.py": "import json\nimport own\nimport tinypkg\ntry:\n    import not_there\n"
                              "except ImportError:\n    pass\nprint(tinypkg.X)\n",
                   "own.py": "\n"})
    assert _read(spike, script) == [("tinydev", "pyproject.toml", True, "", "", ""),
                                    ("tinydev", "requirements-dev.txt", True, "==0.1", "", ""),
                                    ("tinypkg", "pyproject.toml", True, ">=1", "", "")]
    if subprocess.run([sys.executable, "-c", "import ensurepip"], check=False).returncode:
        pytest.skip("this Python has no ensurepip: no virtual environment with pip")
    wheels = tmp_path / "wheels"
    _wheel(wheels, "tinypkg", "1.2.0")
    _wheel(wheels, "tinydev", "0.1")
    env = {**os.environ, "PIP_NO_INDEX": "1", "PIP_FIND_LINKS": str(wheels), "PIP_DISABLE_PIP_VERSION_CHECK": "1"}

    def fetch():
        return subprocess.run([sys.executable, str(script), "install"], cwd=spike, env=env, capture_output=True,
                              text=True, check=False)
    r = fetch()
    assert r.returncode == 0, r.stderr
    (spike / "other.py").write_text("import yaml\n")
    r = fetch()
    assert r.returncode != 0 and "yaml" in r.stderr
    (spike / "other.py").unlink()
    (spike / "requirements-dev.txt").write_text("nopkg\n")
    r = fetch()
    assert r.returncode != 0 and "nopkg" in r.stderr + r.stdout
    shutil.rmtree(spike / ".venv")


def test_the_python_profile_fetches_a_spike_with_its_script():
    from tak.profiles import pairs
    profiles_at(ROOT / "profiles")
    t = pairs.load_profile("python", "python").target
    assert t.spike_install.endswith("/packages/pip.py install") and "{target_dir}" not in t.spike_install
    assert t.packages["cmd"].endswith("/packages/pip.py") and "{deps}" in t.spike_env["PIP_CACHE_DIR"]
