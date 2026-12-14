"""One reading of what an include or import names: the resolver the facts, the split rounds' links
and the dependency scan all ask (tak/source/analyze/imports.py). Each case is a tiny repo with the real language
profiles; the resolver's kind and the scan's answer must be one."""

import pytest
from conftest import ROOT, profiles_at

from tak.profiles import pairs
from tak.source import depscan
from tak.source.analyze import imports
from tak.source.analyze.names import side_rule


@pytest.fixture
def side():
    profiles_at(ROOT / "profiles")
    return lambda lang: pairs.load_profile(lang, "rust").source


def repo(tmp_path, files: dict[str, str]):
    for f, text in files.items():
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text(text)
    return tmp_path


def resolver(root, s) -> imports.Resolver:
    from tak.source.repo import listed
    every = listed(root, s.skip_dirs)
    own = imports.local_decls(root, s.local_names_from, every, s.skip_dirs, s.name_fold, imports.package_langs())
    return imports.Resolver(every, {s.lang: own} if own else {}, (s.index_stem,) if s.index_stem else ())


def kind_of(root, s, f: str) -> tuple[str, list[str]]:
    """The kind of the one import line of file f."""
    rx = side_rule(s)
    refs = imports.refs_of({"rules": {s.lang: rx}, "exts": {e: s.lang for e in s.exts}, "files": {}}, f,
                           (root / f).read_text())
    assert len(refs) == 1, refs
    return resolver(root, s).kind(refs[0], f, rx)


# (lang, files, the importing file, its kind, the files it names, where the scan puts its name)
CASES = [
    ("python", {"app/main.py": "import utils\n", "tests/helpers/utils/a.py": "x = 1\n"},
     "app/main.py", "guess", [], "local"),
    ("python", {"tests/test_x.py": "import foo.core\n", "src/foo/__init__.py": "", "src/foo/core.py": "x = 1\n"},
     "tests/test_x.py", "own", ["src/foo/core.py"], "local"),
    ("python", {"mypkg/a.py": "import logging\n", "mypkg/logging.py": "x = 1\n"},
     "mypkg/a.py", "std", [], "stdlib"),
    ("python", {"tests/test_a.py": "from test.helpers import make\n", "test/helpers.py": "make = 1\n"},
     "tests/test_a.py", "own", ["test/helpers.py"], "local"),
    ("python", {"pkg/a.py": "from . import x\n", "pkg/x.py": "x = 1\n"}, "pkg/a.py", "own", ["pkg/x.py"], None),
    ("python", {"pkg/a.py": "from . import gone\n"}, "pkg/a.py", "missing", [], None),
    ("python", {"app.py": "import requests\n"}, "app.py", "outside", [], "package"),
    ("c", {"src/a.c": '#include "util.h"\n', "src/util.h": "int f(void);\n"}, "src/a.c", "own", ["src/util.h"],
     "local"),
    ("c", {"src/a.c": '#include "config.h"\n'}, "src/a.c", "missing", [], "local"),
    ("c", {"src/a.c": '#include "stdio.h"\n'}, "src/a.c", "std", [], "stdlib"),
    ("c", {"src/a.c": "#include <openssl/ssl.h>\n", "src/ssl.h": "int s;\n"}, "src/a.c", "guess", ["src/ssl.h"],
     "local"),
    ("c", {"src/a.c": "#include <zlib.h>\n"}, "src/a.c", "outside", [], "package"),
    ("js", {"src/a.js": "import u from './util'\n"}, "src/a.js", "missing", [], "local"),
    ("js", {"src/a.js": "import u from './util'\n", "src/util.js": "export default 1\n"}, "src/a.js", "own",
     ["src/util.js"], "local"),
    ("js", {"src/a.js": "import x from '#internal/x'\n"}, "src/a.js", "missing", [], "local"),
    ("js", {"src/a.js": "import _ from 'lodash'\n"}, "src/a.js", "outside", [], "package"),
    ("js", {"src/a.js": "import fs from 'node:fs'\n"}, "src/a.js", "std", [], "stdlib"),
    ("go", {"go.mod": "module github.com/me/proj\n", "a.go": 'package a\nimport "github.com/me/proj/internal/x"\n',
            "internal/x/x.go": "package x\n"}, "a.go", "own", ["internal/x/x.go"], "local"),
    ("go", {"go.mod": "module github.com/me/proj\n", "a.go": 'package a\nimport "github.com/me/proj/gen"\n'},
     "a.go", "missing", [], "local"),
    ("go", {"a.go": 'package a\nimport "fmt"\n', "fmt.go": "package a\n"}, "a.go", "std", [], "stdlib"),
    ("ruby", {"lib/tiny_calc.rb": 'require "tiny_calc/fmt"\n', "lib/tiny_calc/fmt.rb": "x = 1\n"},
     "lib/tiny_calc.rb", "own", ["lib/tiny_calc/fmt.rb"], "local"),
    ("rust", {"src/lib.rs": "mod x;\n", "src/x/mod.rs": "pub fn f() {}\n"}, "src/lib.rs", "own", ["src/x/mod.rs"],
     "local"),
    ("rust", {"src/lib.rs": "use serde::Deserialize;\n"}, "src/lib.rs", "outside", [], "package"),
    ("php", {"src/a.php": "<?php\nrequire __DIR__ . '/Fmt.php';\n", "src/Fmt.php": "<?php\n"}, "src/a.php", "own",
     ["src/Fmt.php"], "local"),
    # a name that starts with a dot is a file name, but for a relative import of a dotted language (Python's
    # `from .x.y import z`): `.config.h` is no config/h.h beside the includer
    ("c", {"src/dot.c": '#include ".config.h"\n', "src/config/h.h": "int h;\n"}, "src/dot.c", "missing", [], "local"),
    ("c", {"src/dot.c": '#include ".config.h"\n', "src/.config.h": "int h;\n"}, "src/dot.c", "own",
     ["src/.config.h"], "local"),
    ("js", {"lib/dot.js": "const c = require('.eslintrc.js')\n", "lib/eslintrc/js.js": "x = 1\n"}, "lib/dot.js",
     "missing", [], "local"),
    # a dot joins the parts of a name only in a language whose profile says its names are dotted: `util.h` is no
    # util/h.c, the package `gopkg.in` no gopkg/in.go, `lodash.merge` no lodash/merge.js
    ("c", {"src/dots.c": '#include "util.h"\n', "util/h.c": "int h;\n"}, "src/dots.c", "missing", [], "local"),
    ("c", {"src/dots.c": '#include ".config.h"\n', "config/h.h": "int h;\n"}, "src/dots.c", "missing", [],
     "local"),
    ("go", {"dots.go": 'package a\nimport "gopkg.in"\n', "gopkg/in.go": "package gopkg\n"}, "dots.go", "outside",
     [], "package"),
    ("js", {"src/dots.js": "const m = require('lodash.merge')\n", "lodash/merge.js": "x = 1\n"}, "src/dots.js",
     "outside", [], "package"),
    ("js", {"src/dots.js": "const c = require('.eslintrc.js')\n", "src/eslintrc/js.js": "x = 1\n"}, "src/dots.js",
     "missing", [], "local"),
    ("ruby", {"lib/dots.rb": 'require "foo.bar"\n', "foo/bar.rb": "x = 1\n"}, "lib/dots.rb", "outside", [],
     "package"),
    # a path written with another ending of the language is still the file of its stem (TS `./b.js` is b.ts)
    ("ts", {"src/stem.ts": "import { b } from './b.js'\n", "src/b.ts": "export const b = 1\n"}, "src/stem.ts",
     "own", ["src/b.ts"], "local"),
    # a name that starts with `/` is a path of the machine, no file of the repo: but a string the code joins to a
    # folder it computes (the parser's form "j": the importer's folder, then the root), and a name the profile's
    # import_local calls the repo's own (from the repo's root)
    ("c", {"src/abs.c": '#include "/usr/include/x.h"\n', "src/usr/include/x.h": "int x;\n"}, "src/abs.c", "guess",
     [], "local"),
    ("c", {"src/abs.c": "#include </usr/include/y.h>\n", "usr/include/y.h": "int y;\n"}, "src/abs.c", "missing",
     [], "local"),
    ("ruby", {"lib/abs.rb": 'require "/opt/x.rb"\n', "lib/opt/x.rb": "x = 1\n", "opt/x.rb": "x = 1\n"},
     "lib/abs.rb", "missing", [], "local"),
    ("js", {"web/abs.js": "import x from '/src/x.js'\n", "web/src/x.js": "x = 1\n", "src/x.js": "x = 1\n"},
     "web/abs.js", "own", ["src/x.js"], "local"),
    ("php", {"src/up.php": "<?php\nrequire dirname(__DIR__) . '/lib/b.php';\n", "lib/b.php": "<?php\n"},
     "src/up.php", "own", ["lib/b.php"], "local"),
    ("php", {"tests/t.php": "<?php\nrequire __DIR__ . '/Fmt.php';\n", "src/Fmt.php": "<?php\n"}, "tests/t.php",
     "guess", ["src/Fmt.php"], "local"),
    ("php", {"src/abs.php": "<?php\nrequire '/Fmt.php';\n", "src/Fmt.php": "<?php\n", "lib/Fmt.php": "<?php\n",
             "Fmt.php": "<?php\n"}, "src/abs.php", "own", ["Fmt.php"], "local"),
    # a name written with no ending names code: a file of another kind with the same stem hides no module (a logo
    # sqlglot.png beside the package sqlglot/, a fmt.json beside fmt.js)
    ("python", {"sqlglot.png": "", "sqlglot/__init__.py": "", "tests/sqlglot/__init__.py": "",
                "tests/test_logo.py": "import sqlglot\n"}, "tests/test_logo.py", "own", ["sqlglot/__init__.py"],
     "local"),
    ("python", {"pyproject.toml": '[project]\nname = "sqlglot"\n', "setup.py": "", "sqlglot.png": "",
                "sqlglot/__init__.py": "", "bench/logo.py": "import sqlglot\n"}, "bench/logo.py", "own",
     ["sqlglot/__init__.py"], "local"),
    ("js", {"src/two.js": "import f from './fmt'\n", "src/fmt.js": "", "src/fmt.json": "{}\n"}, "src/two.js", "own",
     ["src/fmt.js"], "local"),
    ("ruby", {"tiny_calc.gemspec": "Gem::Specification.new do |s|\n  s.name = 'tiny'\nend\n",
              "lib/tiny_calc.rb": "X = 1\n", "spec/stem.rb": 'require "tiny_calc"\n'}, "spec/stem.rb", "own",
     ["lib/tiny_calc.rb"], "local"),
    # a name the repo's manifest declares (local_names_from) is the repo's own; its file is the one the name itself
    # leads to under the manifest's folder, never some code file that sits beside the manifest
    ("python", {"pyproject.toml": '[project]\nname = "tiny_calc"\n', "setup.py": "", "conftest.py": "",
                "tiny_calc/__init__.py": "", "tests/test_own.py": "import tiny_calc\n"}, "tests/test_own.py", "own",
     ["tiny_calc/__init__.py"], "local"),
    ("ruby", {"tiny_calc.gemspec": "Gem::Specification.new do |s|\n  s.name = 'tiny_calc'\nend\n",
              "lib/tiny_calc.rb": "X = 1\n", "spec/own.rb": 'require "tiny_calc"\n'}, "spec/own.rb", "own",
     ["lib/tiny_calc.rb"], "local"),
    ("ruby", {"tiny_calc.gemspec": "Gem::Specification.new do |s|\n  s.name = 'tiny_calc'\nend\n",
              "lib/tiny_calc.rb": "X = 1\n", "spec/ext.rb": 'require "tiny_calc/tiny_calc"\n'}, "spec/ext.rb",
     "guess", [], "local"),             # a built extension: no file, and not lib/tiny_calc.rb
    ("zig", {"build.zig": 'const m = b.addModule("tiny", .{});\n', "src/own.zig": 'const t = @import("tiny");\n'},
     "src/own.zig", "missing", [], "local"),
    # the manifest writes tiny-calc, the code tiny_calc (the profile's name_fold): the repo's own name, with its
    # file under the import root, or with none (a package the build makes) and then no package of outside
    ("python", {"pyproject.toml": '[project]\nname = "tiny-calc"\n', "conftest.py": "", "src/tiny_calc/__init__.py": "",
                "src/tiny_calc/fmt.py": "", "tests/test_src.py": "import tiny_calc.fmt\n"}, "tests/test_src.py",
     "own", ["src/tiny_calc/fmt.py"], "local"),
    ("python", {"pyproject.toml": '[project]\nname = "tiny-calc"\n', "tests/test_gen.py": "import tiny_calc\n"},
     "tests/test_gen.py", "missing", [], "local"),
    # ... and where the profile says which folder the name stands for (`root`), a path from that folder
    ("js", {"package.json": '{\n  "name": "tiny-calc"\n}\n', "gulpfile.js": "", "lib/fmt.js": "",
            "test/own.js": "require('tiny-calc')\n"}, "test/own.js", "missing", [], "local"),
    ("js", {"package.json": '{\n  "name": "tiny-calc"\n}\n', "gulpfile.js": "", "index.js": "",
            "test/own.js": "require('tiny-calc')\n"}, "test/own.js", "own", ["index.js"], "local"),
    ("js", {"package.json": '{\n  "name": "tiny-calc"\n}\n', "gulpfile.js": "", "lib/fmt.js": "",
            "test/sub.js": "require('tiny-calc/lib/fmt')\n"}, "test/sub.js", "own", ["lib/fmt.js"], "local"),
    ("js", {"package.json": '{\n  "name": "tiny-calc"\n}\n', "test/man.js": "require('tiny-calc/package.json')\n"},
     "test/man.js", "own", ["package.json"], "local"),
    ("js", {"packages/core/package.json": '{\n  "name": "@me/core"\n}\n', "packages/core/src/fmt.js": "",
            "packages/core/rollup.config.js": "", "src/fmt.js": "",
            "packages/app/sub.js": "import f from '@me/core/src/fmt'\n"}, "packages/app/sub.js", "own",
     ["packages/core/src/fmt.js"], "local"),
    ("js", {"packages/core/package.json": '{\n  "name": "@me/core"\n}\n', "packages/core/index.js": "",
            "packages/core/rollup.config.js": "", "packages/app/own.js": "import c from '@me/core'\n"},
     "packages/app/own.js", "own", ["packages/core/index.js"], "local"),
    # a `root` that is a file stands for the name by itself: a crate's name is its src/lib.rs, from its tests and
    # from another crate of the workspace; with no such file the import is the repo's own with no file
    ("rust", {"Cargo.toml": '[package]\nname = "tiny-calc"\n', "build.rs": "fn main() {}\n", "src/lib.rs": "",
              "src/fmt.rs": "", "tests/own.rs": "use tiny_calc::fmt::show;\n"}, "tests/own.rs", "own",
     ["src/lib.rs"], "local"),
    ("rust", {"crates/core/Cargo.toml": '[package]\nname = "tiny-core"\n', "crates/core/build.rs": "fn main() {}\n",
              "crates/core/src/lib.rs": "", "crates/app/Cargo.toml": '[package]\nname = "app"\n',
              "crates/app/src/main.rs": "use tiny_core::x;\n"}, "crates/app/src/main.rs", "own",
     ["crates/core/src/lib.rs"], "local"),
    ("rust", {"Cargo.toml": '[package]\nname = "tool"\n', "build.rs": "fn main() {}\n", "src/main.rs": "",
              "tests/bin.rs": "use tool::x;\n"}, "tests/bin.rs", "missing", [], "local"),
    # a `root` that is a folder: Dart's `package:<name>/x` is lib/x beside the pubspec that declares the name; a
    # path with no scheme is a file from the importer's folder (form "r"), though it starts with the package's name
    ("dart", {"pubspec.yaml": "name: foo\n", "lib/foo.dart": "", "lib/src/bar.dart": "", "tool/gen.dart": "",
              "test/own.dart": "import 'package:foo/src/bar.dart';\n"}, "test/own.dart", "own", ["lib/src/bar.dart"],
     "local"),
    ("dart", {"pkgs/foo/pubspec.yaml": "name: foo\n", "pkgs/foo/lib/x.dart": "", "pkgs/bar/lib/x.dart": "",
              "app/own.dart": "import 'package:foo/x.dart';\n"}, "app/own.dart", "own", ["pkgs/foo/lib/x.dart"],
     "local"),
    ("dart", {"pubspec.yaml": "name: foo\n", "lib/x.dart": "", "lib/foo/x.dart": "",
              "lib/rel.dart": "import 'foo/x.dart';\n"}, "lib/rel.dart", "own", ["lib/foo/x.dart"], "local"),
    ("dart", {"lib/part.dart": "part 'part.g.dart';\n"}, "lib/part.dart", "missing", [], "local"),
    # `mod x;` is a file beside the one that says it (the parser's form "r"), whatever else bears the name: the
    # crate (bytes), the standard library (core), nothing (gone: a file the build makes, no package)
    ("rust", {"Cargo.toml": '[package]\nname = "bytes"\n', "src/lib.rs": "mod bytes;\n", "src/bytes.rs": ""},
     "src/lib.rs", "own", ["src/bytes.rs"], "local"),
    ("rust", {"src/lib.rs": "mod core;\n", "src/core.rs": ""}, "src/lib.rs", "own", ["src/core.rs"], "local"),
    ("rust", {"src/main.rs": "mod gone;\n"}, "src/main.rs", "missing", [], "local"),
    # where the manifest says which folder its name stands for and no file is there (a package whose entry the
    # build makes), no other place is looked at: not the importer itself, which has the package's name
    ("js", {"acorn/package.json": '{\n  "name": "acorn",\n  "main": "dist/acorn.js"\n}\n',
            "acorn/src/bin/acorn.js": "import {parse} from 'acorn'\n"}, "acorn/src/bin/acorn.js", "missing", [],
     "local"),
    ("js", {"package.json": '{\n  "name": "tiny-calc"\n}\n', "lib/gen.js": "", "test/lib/gen.js": "",
            "test/sub.js": "require('tiny-calc/lib/made')\n", "test/lib/made.js": ""}, "test/sub.js", "missing", [],
     "local"),
    ("dart", {"pubspec.yaml": "name: foo\n", "lib/foo.dart": "", "test/gen.dart": "", "tool/gen.dart": "",
              "test/made.dart": "import 'package:foo/gen.dart';\n"}, "test/made.dart", "missing", [], "local"),
    # a language that names code by its folder (import_form "dir") has the folder's files, not a file of that name
    ("go", {"go.mod": "module example.com/m\n", "x.go": "package m\n", "x/x.go": "package x\n",
            "cmd/own.go": 'package main\nimport "example.com/m/x"\n'}, "cmd/own.go", "own", ["x/x.go"], "local"),
    ("go", {"svc/go.mod": "module example.com/m\n", "svc/main.go": "package main\n", "svc/util.go": "package main\n",
            "svc/cmd/own.go": 'package main\nimport "example.com/m"\n'}, "svc/cmd/own.go", "own",
     ["svc/main.go", "svc/util.go"], "local"),
    # a name under one the repo's code declares, joined by the language's own mark (import_sep): the repo's own
    # with no file (a class the build makes), no package of outside
    ("php", {"src/Calc.php": "<?php\nnamespace Tiny\\Calc;\nclass Calc {}\n",
             "src/gen.php": "<?php\nuse Tiny\\Calc\\Gen\\Table;\n"}, "src/gen.php", "missing", [], "local"),
    ("php", {"src/Calc.php": "<?php\nnamespace Tiny\\Calc;\nclass Calc {}\n",
             "src/own.php": "<?php\nuse Tiny\\Calc\\Calc;\n"}, "src/own.php", "own", ["src/Calc.php"], "local"),
    ("php", {"src/Calc.php": "<?php\nnamespace Tiny\\Calc;\nclass Calc {}\n",
             "src/out.php": "<?php\nuse Tiny\\Calculus\\Table;\n"}, "src/out.php", "outside", [], "package"),
    # a relative import is looked for from the importer's folder only: no q/r.py at the root answers `.q.r`
    ("python", {"pkg/rel.py": "from .q.r import s\n", "q/r.py": "s = 1\n"}, "pkg/rel.py", "missing", [], None),
    ("python", {"pkg/sub/rel.py": "from ..q import s\n", "pkg/q.py": "s = 1\n"}, "pkg/sub/rel.py", "own",
     ["pkg/q.py"], None),
]


@pytest.mark.parametrize("lang,files,f,kind,targets,scan", CASES, ids=[f"{c[0]}-{c[2]}-{c[3]}" for c in CASES])
def test_one_answer_to_what_an_import_names(side, tmp_path, lang, files, f, kind, targets, scan):
    s = side(lang)
    root = repo(tmp_path, files)
    assert kind_of(root, s, f) == (kind, targets)
    if scan is None:                    # a relative Python import is no package question (the scan skips it)
        return
    inv = depscan.build_inventory(root, s, "now")
    names = {"local": inv["local"], "stdlib": inv["stdlib"],
             "package": [p["name"] for p in inv["packages"] if p["imported"]]}
    assert [k for k, v in names.items() if v] == [scan], names
    assert bool(inv["guessed"]) == (kind == "guess")


def test_a_guess_is_a_package_when_a_manifest_declares_it(side, tmp_path):
    """The scan's one exception to the resolver: a name only a folder of the repo answers to, which the manifest
    declares, is that package."""
    s = side("python")
    root = repo(tmp_path, {"app/main.py": "import utils\n", "tests/helpers/utils/a.py": "x = 1\n",
                           "pyproject.toml": '[project]\nname = "app"\ndependencies = ["utils>=1"]\n'})
    inv = depscan.build_inventory(root, s, "now")
    assert [p["name"] for p in inv["packages"] if p["imported"]] == ["utils"] and inv["local"] == []


def test_the_facts_and_the_links_read_the_same_answer(side, tmp_path):
    """facts and scan_links ask Resolver.targets: own files, and the files of a guess (the one file of that name,
    recorded for the old build to check); a name only a folder answers to links nothing."""
    s = side("c")
    root = repo(tmp_path, {"src/a.c": '#include "util.h"\n#include <ssl.h>\n#include <stdio.h>\n#include "gen.h"\n',
                           "src/util.h": "int f(void);\n", "lib/ssl.h": "int s;\n"})
    rx = side_rule(s)
    nr = {"rules": {"c": rx}, "exts": {e: "c" for e in s.exts}, "files": {}}
    r = resolver(root, s)
    got = [r.targets(x, "src/a.c", (), rx) for x in imports.refs_of(nr, "src/a.c", (root / "src/a.c").read_text())]
    assert got == [["src/util.h"], ["lib/ssl.h"], [], []]
    assert r.guesses == {("src/a.c", "ssl.h"): "lib/ssl.h"}


def test_a_quoted_include_up_a_folder_is_looked_for_like_any_other(side, tmp_path):
    """`#include "../jconfig.h"` names the file up from the includer's folder, else one found through the include
    folders (C reads both): with neither there, the one file of that name is a guess, not a missing file."""
    s = side("c")
    root = repo(tmp_path, {"lib/simd/nasm/a.h": '#include "../jconfig.h"\n', "lib/jconfig.h": "#define X 1\n"})
    assert kind_of(root, s, "lib/simd/nasm/a.h") == ("guess", ["lib/jconfig.h"])
    (root / "lib/simd/jconfig.h").write_text("#define Y 1\n")
    assert kind_of(root, s, "lib/simd/nasm/a.h") == ("own", ["lib/simd/jconfig.h"])


def test_a_shortened_dotted_name_names_a_file_not_a_folder(side, tmp_path):
    """`from a.b import X` with no a/b.py names a file a longer ending finds (vendored/a/b.py), not every file of an
    unrelated a/ folder at the root (Firefox: taskcluster/mach_commands.py for taskcluster.exceptions)."""
    s = side("python")
    root = repo(tmp_path, {"ci/graph/x.py": "from tc.errs import Failure\n", "tc/commands.py": "x = 1\n",
                           "third_party/tc/tc/errs.py": "class Failure: pass\n"})
    assert kind_of(root, s, "ci/graph/x.py") == ("guess", ["third_party/tc/tc/errs.py"])


def test_a_c_include_is_not_looked_for_under_src(side, tmp_path):
    """C names a header by its name and finds it through the include folders, not under an import root: `<string>`
    in a header is no src/string.c (mruby's oss-fuzz)."""
    s = side("c")
    root = repo(tmp_path, {"fuzz/p.h": "#include <string>\n", "src/string.c": "int s;\n"})
    assert kind_of(root, s, "fuzz/p.h")[1] == []


def test_a_relative_import_the_parser_reads_names_the_package_folder(side, tmp_path):
    """A Python 2 file is read by the parser, which gives `from . import x` as `.` and `from .. import y` as `..`:
    the importer's package and the one above it (the file that stands for the folder), never a file at the root."""
    s = side("python")
    root = repo(tmp_path, {"pkg/__init__.py": "", "pkg/sub/__init__.py": "", "__init__.py": "",
                           "pkg/sub/a.py": "from . import x\nprint 'x'\n",
                           "pkg/sub/b.py": "from .. import y\nprint 'y'\n",
                           "top.py": "from .. import z\nprint 'z'\n"})
    assert kind_of(root, s, "pkg/sub/a.py") == ("own", ["pkg/sub/__init__.py"])
    assert kind_of(root, s, "pkg/sub/b.py") == ("own", ["pkg/__init__.py"])
    assert kind_of(root, s, "top.py") == ("missing", [])               # above the repo: no folder of it


def test_a_name_joined_by_the_profiles_separator_is_a_path_under_its_roots():
    """A language that joins the parts of a name with its own mark (the profile's import_sep) has the name read as
    a path, without a first part that stands for the package's own root (import_self); a dot joins nothing there."""
    r = imports.Resolver(["src/fmt.x", "src/a/b.x", "a/b.x", "v1/2.x"])
    rule = {"sep": "::", "self": ("crate",), "roots": ("src",), "form": "path"}
    assert r.resolve("crate::fmt", "src/a/b.x", rule=rule, guess=False) == "src/fmt.x"
    assert r.resolve("crate::a::b", "tests/t.x", rule=rule, guess=False) == "a/b.x"
    assert r.resolve("fmt::show", "tests/t.x", rule=rule, guess=False) is None
    assert r.resolve("v1.2", "tests/t.x", rule=rule, guess=False) is None


OLD = "import leftpad\nprint 'x'\n"          # Python 2: Python's own reader refuses the file


def test_a_file_the_languages_own_reader_cannot_parse_is_read_by_its_parser(side, tmp_path, monkeypatch):
    """The dependency scan left such a file out, so a package only that file imports was missing from the draft; the
    links of the analysis already read it with the language's parser (refs_of). With no parser the file is not read,
    and the scan says which (the dep-lister's hint)."""
    s = side("python")
    root = repo(tmp_path, {"pkg/__init__.py": "", "pkg/old.py": OLD, "pkg/new.py": "import requests\n"})
    inv = depscan.build_inventory(root, s, "now")
    pk = {p["name"]: p for p in inv["packages"]}
    assert inv["errors"] == [] and pk["leftpad"]["files"] == ["pkg/old.py"]
    assert pk["leftpad"]["imports"] == ["leftpad"] and pk["requests"]["files"] == ["pkg/new.py"]
    monkeypatch.setattr(depscan.syntax, "of", lambda *a, **k: type("NoParser", (), {"ok": False})())
    inv = depscan.build_inventory(root, s, "now")
    assert [p["name"] for p in inv["packages"]] == ["requests"]
    assert inv["errors"] == ["pkg/old.py: Missing parentheses in call to 'print'. Did you mean print(...)? (line 2)"]
