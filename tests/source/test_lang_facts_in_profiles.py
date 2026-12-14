"""Keep language-specific paths, imports, lexical rules, file writers, and name handling in profiles."""
from types import SimpleNamespace

import pytest
from conftest import ROOT
from helpers.core import lang_of_folder, lex

from tak.core import lexical, syntax
from tak.core.paths import glob_name
from tak.source.analyze import base, imports, names

JS = lex("js")
C = lex("c")
VUE = [{"exts": [".vue"], "regex": r"(?s)<script\b[^>]*>(.*?)</script>"}]


# the kit's own profiles, not the fake ones the other tests load (tests/conftest.py)
pytestmark = pytest.mark.usefixtures("kit_profiles")


def test_build_files_come_from_the_profiles_and_the_build_cards():
    globs = base.build_file_globs()
    for f in ("CMakeLists.txt", "sub/Makefile", "meson.build", "pyproject.toml", "go.mod", "a/b/rules.mk",
              "third/BUILD.gn", "pom.xml", "package.json", "App/App.csproj"):
        assert glob_name(f, globs), f
    for f in ("src/main.c", "README.md", "build/notes.txt"):
        assert not glob_name(f, globs), f


def test_a_write_call_comes_from_the_profiles():
    rx = base.write_call_rule()
    for line in (b"Path(out).write_text(s)", b"fs.writeFileSync(p, s)", b"f, _ := os.Create(name)",
                 b"new FileWriter(f)", b"File.WriteAllText(p, s)"):
        assert rx.search(line), line
    assert not rx.search(b"print(x)")


def test_the_kit_holds_no_comment_table_of_a_language():
    assert lexical.table("c") is lexical.NONE and lexical.table("js") is lexical.NONE
    assert lexical.strip("a // b", "c") == "a // b"


def test_an_import_in_a_comment_or_a_string_is_no_import():
    """The parser reads code, not text: an import in a comment or a string is none."""
    js = lang_of_folder("js", ROOT / "profiles" / "langs" / "js")
    text = ("import a from 'x';  // import b from 'y'\n/* require('z') */\n"
            "const s = `import c from 'w'`;\nconst t = \"require('v')\";\nconst u = require('u');\n")
    assert [r.name for r in imports.import_refs(text, "", js, "a.js")] == ["x", "u"]
    c_lang = lang_of_folder("c", ROOT / "profiles" / "langs" / "c")
    c = '#include "a.h"\n// #include "b.h"\n/* #include <c.h> */\nconst char *s = "#include \\"d.h\\"";\n'
    assert [r.name for r in imports.import_refs(c, "", c_lang, "a.c")] == ["a.h"]


def test_a_vue_file_is_read_in_its_script_only(tmp_path):
    vue = ("<template>\n  <!-- import Fake from 'not-a-package' -->\n  <p>{{ x }}</p>\n</template>\n\n"
           "<script setup>\nimport { sum } from '../calc.js'\nimport { ref } from 'vue'\n</script>\n\n"
           "<style>\n.a { color: red }\n</style>\n")
    got = lexical.region_text("src/A.vue", vue, VUE)
    assert got.count("\n") == vue.count("\n") and len(got) == len(vue)
    assert "Fake" not in got and "import { sum } from '../calc.js'" in got and "color" not in got
    assert lexical.region_text("src/a.js", vue, VUE) == vue          # another ending: all of it
    js = lang_of_folder("js", ROOT / "profiles" / "langs" / "js")
    assert [r.name for r in imports.import_refs(vue, "", js, "src/A.vue")] == ["../calc.js", "vue"]


def test_a_folded_local_name_is_the_one_the_code_writes(tmp_path):
    (tmp_path / "Cargo.toml").write_text('[package]\nname = "tiny-calc"\n')
    spec = [{"file": "Cargo.toml", "regex": r'(?m)^name\s*=\s*"([^"]+)"'}]
    assert imports.local_decls(tmp_path, spec, ["Cargo.toml"]) == {"tiny-calc": ["Cargo.toml"]}
    assert imports.local_decls(tmp_path, spec, ["Cargo.toml"], fold="-") == {"tiny-calc": ["Cargo.toml"],
                                                                              "tiny_calc": ["Cargo.toml"]}


def test_the_folder_a_manifests_name_stands_for_is_a_path_beside_it():
    """`root` of a local_names_from entry: relative to the manifest's folder and not above it; a profile's check
    and a draft's say so. Every profile of the kit passes."""
    from tak.profiles import pairs
    from tak.profiles.profilecheck import names_root_problems, side_problems
    spec = {"file": "pubspec.yaml", "regex": "x"}
    assert names_root_problems([spec, {**spec, "root": "."}, {**spec, "root": "lib"}, {**spec, "root": "src/lib.x"}]) == []
    for bad in ("/abs", "../up", "a/../../b", "", 3):
        assert "local_names_from[1].root" in names_root_problems([spec, {**spec, "root": bad}])[0], bad
    for lang in ("go", "js", "ts", "dart", "rust", "python", "ruby", "zig", "php"):
        assert side_problems(pairs.load_profile(lang, "rust").source) == [], lang


def test_a_header_of_any_ending_names_its_package(tmp_path):
    """The kit holds no list of header endings: C++'s `.hxx` and an assembly file's `.h` name a package like `.h`."""
    from tak.profiles import pairs
    from tak.source.depscan import build_inventory, c_package_of
    assert [c_package_of(h) for h in ("zlib.h", "foo.hxx", "bar.h++", "tables.inc", "QtCore", "boost/asio.hpp")] \
        == ["zlib", "foo", "bar", "tables", "QtCore", "boost"]
    (tmp_path / "a.cpp").write_text("#include <foo.hxx>\n#include <bar.h++>\n#include <vector>\n")
    cpp = build_inventory(tmp_path, pairs.load_profile("cpp", "rust").source, "now")
    assert [p["name"] for p in cpp["packages"]] == ["bar", "foo"]
    (tmp_path / "b.S").write_text("#include <zlib.h>\n")
    asm = build_inventory(tmp_path, pairs.load_profile("asm", "rust").source, "now")
    assert [p["name"] for p in asm["packages"]] == ["zlib"]


def test_the_file_that_stands_for_its_folder_is_the_groups_own_languages(tmp_path):
    """A copied library no code names is idle. The name of the file that stands for its folder names no module, and
    which file that is comes from the profile of the group's own language: Rust's `mod`, Python's `__init__`; a
    Ruby file `index.rb` is a module like any other."""
    from unittest import mock

    from tak.boundary import native
    for f, text in (("vend/lib/mod.rs", "pub fn f() {}\n"), ("main.rs", "mod util;\nfn main() {}\n"),
                    ("vend/theme/__init__.py", "x = 1\n"), ("app.py", "class A:\n    def __init__(self): pass\n"),
                    ("vend/index.rb", "X = 1\n"), ("app.rb", "require 'index'\n")):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text(text)
    ws = SimpleNamespace(top=SimpleNamespace(), source=tmp_path, drafts=None)

    def idle(lang, path, outside):
        g = {"id": "g", "paths": [path], "vendored": True, "langs": [lang]}
        with mock.patch("tak.source.analyze.base.files_with",
                        side_effect=lambda w, r: [outside] if r == "migrate" else []), \
                mock.patch("tak.source.analyze.oldbuild.built", return_value=None):
            return native.idle(ws, g)
    assert idle("rust", "vend/lib/mod.rs", "main.rs")              # `mod` is a word of every Rust file
    assert idle("python", "vend/theme/__init__.py", "app.py")
    assert not idle("ruby", "vend/index.rb", "app.rb")             # Ruby names no index file: `index` is a module


def test_what_a_programs_entry_is_called_comes_from_each_profiles_parser():
    """The kit holds no name of an entry function: each language's syntax.scm says it (@main). C#'s is `Main`, a
    static method; a method named `main` of a Python class, or a nested Rust `fn main`, is none."""
    def mains(name, text, path):
        return syntax.read(lang_of_folder(name, ROOT / "profiles" / "langs" / name), text, path).mains
    assert mains("go", "package main\n\nfunc main() {}\nfunc helper() {}\n", "m.go") == [3]
    assert mains("go", "package x\n\nfunc Main() {}\n", "x.go") == []
    assert mains("rust", "fn helper() {}\nfn main() {}\nmod t { fn main() {} }\n", "m.rs") == [2]
    assert mains("zig", "const std = @import(\"std\");\npub fn main() void {}\nfn other() void {}\n", "m.zig") == [2]
    assert mains("python", "import click\n\n@click.command()\ndef main(path):\n    pass\n", "cli.py") == [3]
    assert mains("python", "def main():\n    pass\n\nclass A:\n    def main(self):\n        pass\n", "a.py") == [1]
    assert mains("csharp", "class P {\n    static void Main() {}\n    void main() {}\n}\n", "P.cs") == [2]
    assert mains("js", "function main() {}\nmain()\n", "m.js") == []         # a script has no entry function


def test_an_import_path_starts_under_the_profiles_roots():
    from tak.testing.acceptance.mining import import_name
    ruby = SimpleNamespace(import_exts=[], exts=[".rb"], import_form="path", index_stem="", import_roots=["lib/"])
    assert import_name(ruby, "lib/tiny_calc/fmt.rb") == "tiny_calc/fmt"
    py = SimpleNamespace(import_exts=[], exts=[".py"], import_form="dotted", index_stem="__init__",
                         import_roots=["src/"])
    assert import_name(py, "src/pkg/mod.py") == "pkg.mod" and import_name(py, "pkg/mod.py") == "pkg.mod"
    # a profile that names no root has none: the kit adds no folder of its own (`src/` was Python's and Rust's)
    none = SimpleNamespace(import_exts=[], exts=[".x"], import_form="dotted", index_stem="", import_roots=[])
    assert import_name(none, "src/pkg/mod.x") == "src.pkg.mod" and import_name(none, "pkg/mod.x") == "pkg.mod"


def test_a_class_under_the_build_tools_source_root_is_named_from_there():
    """`src/main/java/com/x/Foo.java` is `com.x.Foo`, not `main.java.com.x.Foo`: the roots are the profile's."""
    from tak.profiles import pairs
    from tak.testing.acceptance.mining import import_name
    java, kotlin = (pairs.load_profile(x, "rust").source for x in ("java", "kotlin"))
    assert import_name(java, "src/main/java/com/x/Foo.java") == "com.x.Foo"
    assert import_name(java, "src/com/x/Foo.java") == "com.x.Foo" == import_name(java, "com/x/Foo.java")
    assert import_name(kotlin, "src/main/kotlin/com/x/Foo.kt") == "com.x.Foo"
    files = ["src/main/java/com/x/Foo.java", "src/main/java/com/y/Bar.java"]
    rule = names.side_rule(java)
    assert imports.Resolver(files, {}, ()).resolve("com.x.Foo", files[1], rule=rule, guess=False) \
        == files[0]


def test_an_import_is_looked_for_under_the_profiles_roots_only():
    """`import foo.core` is src/foo/core.x when the profile says `src/`, and no file of the repo when it names no
    root."""
    files = ["src/foo/core.x", "tests/test_x.x"]
    for roots, want in ((["src/"], "src/foo/core.x"), ([], None)):
        side = SimpleNamespace(lang="x", exts=[".x"], import_form="dotted", import_roots=roots)
        rule = names.side_rule(side)
        got = imports.Resolver(files, {}, ()).resolve("foo.core", "tests/test_x.x", rule=rule, guess=False)
        assert got == want, (roots, got)
