from tak.source.depscan import norm_pkg


def test_norm_pkg_ignores_blanks_around_a_name():
    assert norm_pkg(" + ") == norm_pkg("+")
    assert norm_pkg(" My_Pkg.x ") == "my-pkg-x"


def test_vendored_python_group_nobody_names_is_idle(tmp_path):
    from types import SimpleNamespace

    from tak.boundary import native
    (tmp_path / "theme.py").write_text("x = 1\n")
    (tmp_path / "app.py").write_text("import json\n")
    ws = SimpleNamespace(top=SimpleNamespace(), source=tmp_path)
    g = {"id": "theme", "paths": ["theme.py"], "vendored": True, "langs": ["python"]}
    ws.drafts = None
    from unittest import mock
    with mock.patch("tak.source.analyze.base.files_with", side_effect=lambda w, r: ["app.py"] if r == "migrate" else []), \
            mock.patch("tak.source.analyze.oldbuild.built", return_value=None), \
            mock.patch("tak.source.analyze.base.source_tables", return_value=[{"lang": "python"}]):
        assert native.idle(ws, g)
        (tmp_path / "app.py").write_text("import theme\n")
        assert not native.idle(ws, g)


def _py_side(**kw):
    from tak.profiles.pairs import Side
    return Side(lang="x", exts=[".py"], import_scanner="python_ast", **kw)


def test_a_folder_is_read_unless_the_profile_names_it(tmp_path):
    """`env/` holds real code here: only a profile that lists it as a skip folder hides it."""
    from tak.source.depscan import build_inventory
    (tmp_path / "env").mkdir()
    (tmp_path / "env" / "x.py").write_text("import requests\n")
    (tmp_path / "vendorish").mkdir()
    (tmp_path / "vendorish" / "y.py").write_text("import numpy\n")

    def names(s):
        return {p["name"] for p in build_inventory(tmp_path, s, "x")["packages"]}
    assert names(_py_side()) == {"requests", "numpy"}
    assert names(_py_side(skip_dirs=["vendorish"])) == {"requests"}


REQ = [{"glob": "requirements*.txt", "regex": r"(?m)^[ \t]*([A-Za-z0-9][\w.-]*)", "dev": False}]


def test_aliases_and_dev_words_come_from_the_profile(tmp_path):
    from tak.source.depscan import build_inventory
    (tmp_path / "a.py").write_text("import yaml\nimport zzz\n")
    (tmp_path / "requirements-dev.txt").write_text("PyYAML\n")
    s = _py_side(manifest_deps=REQ, import_aliases={"zzz": "ZedPkg", "yaml": "PyYAML"}, dev_words=["dev"])
    inv = {p["name"]: p for p in build_inventory(tmp_path, s, "x")["packages"]}
    assert set(inv) == {"PyYAML", "ZedPkg"} and inv["PyYAML"]["dev"] is True
    s = _py_side(manifest_deps=REQ)
    inv = {p["name"]: p for p in build_inventory(tmp_path, s, "x")["packages"]}
    assert "PyYAML" in inv and inv["PyYAML"]["dev"] is False and "yaml" in inv and "zzz" in inv   # no alias


# Every form of Python manifest the kit's python profile reads (its manifest_deps), and what the reader written in
# tak/source/depscan.py (python_manifests, since gone) read from them, frozen when it was replaced.
PY_MANIFESTS = {'Pipfile': '[[source]]\nurl = "https://pypi.org/simple"\n\n[packages]\nflask = "*"\npython = "3.11"\n\n[dev-packages]\ncoverage = "*"\n', 'pyproject.toml': '[build-system]\nrequires = ["setuptools>=61"]\n\n[project]\nname = "fake"\ndependencies = [\n    "requests>=2.0",   # http\n    "Foo_Bar[extra1,extra2] ; python_version < \'3.8\'",\n    \'single-quoted==1\',\n]\n\n[project.optional-dependencies]\ndev = ["pytest>=7", "black"]\ndocs = [\n  "sphinx",\n]\n\n[dependency-groups]\nlint = ["ruff", {include-group = "dev"}]\n\n[tool.poetry.dependencies]\npython = "^3.9"\nnumpy = "^1.26"\npandas = { version = "^2", optional = true }\n\n[tool.poetry.dependencies.scipy]\nversion = "^1"\n\n[tool.poetry.dev-dependencies]\nmypy = "*"\n\n[tool.poetry.group.test.dependencies]\nhypothesis = "*"\nrequests = "*"\n', 'requirements/base.txt': 'six\n', 'requirements/docs.txt': 'docutils\n', 'requirements-dev.txt': 'pytest-cov\n', 'requirements.txt': "-r base.txt\n# comment\nurllib3==2.0\n-e .\nhttps://example.com/x.whl\nfile:../local\nidna ; python_version>'3'\n", 'setup.cfg': '[metadata]\nname = fake\n\n[options]\npackages = find:\ninstall_requires =\n    click>=8\n    attrs\n    git+https://github.com/x/y.git\npython_requires = >=3.8\n\n[options.extras_require]\nyaml = PyYAML>=6\nall =\n    tomli\n    rich\n\n[flake8]\nmax-line-length = 100\n'}
PY_DECLARED = {'requests': (['pyproject.toml'], False), 'Foo_Bar': (['pyproject.toml'], False), 'single-quoted': (['pyproject.toml'], False), 'pytest': (['pyproject.toml'], True), 'black': (['pyproject.toml'], True), 'sphinx': (['pyproject.toml'], True), 'ruff': (['pyproject.toml'], True), 'numpy': (['pyproject.toml'], False), 'pandas': (['pyproject.toml'], False), 'scipy': (['pyproject.toml'], False), 'mypy': (['pyproject.toml'], True), 'hypothesis': (['pyproject.toml'], True), 'pytest-cov': (['requirements-dev.txt'], True), 'urllib3': (['requirements.txt'], False), 'idna': (['requirements.txt'], False), 'six': (['requirements/base.txt'], False), 'docutils': (['requirements/docs.txt'], True), 'click': (['setup.cfg'], False), 'attrs': (['setup.cfg'], False), 'PyYAML': (['setup.cfg'], True), 'tomli': (['setup.cfg'], True), 'rich': (['setup.cfg'], True), 'flask': (['Pipfile'], False), 'coverage': (['Pipfile'], True)}


def test_the_python_profile_reads_every_manifest_as_the_old_reader_did(tmp_path):
    """Python's declared packages come from regexes of its profile, the general path of every language: the same
    names, files and dev flags as the hand-written reader they replace (a `python` line, a URL, a git+ link, an
    option or a marker's quoted version names no package)."""
    import tomllib
    from conftest import ROOT

    from tak.source.depscan import declared_deps
    raw = tomllib.loads((ROOT / "profiles" / "langs" / "python" / "lang.toml").read_text())["source"]
    for rel, text in PY_MANIFESTS.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    got = declared_deps(tmp_path, raw["manifest_deps"], raw["skip_dirs"], None, raw["dev_words"])
    assert {d["name"]: (sorted(d["declared_in"]), d["dev"]) for d in got.values()} == PY_DECLARED


def test_bad_tables_of_the_dependency_scan_are_refused():
    from tak.profiles.pairs import Side
    from tak.profiles.profilecheck import dep_table_problems
    assert dep_table_problems(Side(lang="x", exts=[], skip_dirs=["build"])) == []
    assert dep_table_problems(Side(lang="x", exts=[], skip_dirs=[".git"]))
    assert dep_table_problems(Side(lang="x", exts=[], dev_words="dev"))
    assert dep_table_problems(Side(lang="x", exts=[], import_aliases={"a": 1}))
