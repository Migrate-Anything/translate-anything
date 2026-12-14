"""The small repo of each language (tests/fixtures/tiny-<lang>) and what a reader of it must find: one table for the
tests of the profiles (tests/profiles/test_profiles.py) and for the fake agent of the pair smoke
(tests/driver/test_pairs_smoke.py), which answers from it as a good agent answers from the repo."""

# the small repo of a language -> its language and what its profile must find there
FIXTURES = {
    "tiny-cpp": {"lang": "cpp", "test_file": "tests/calc_test.cpp",
        "packages": {"gtest"}, "test_only": {"gtest"},
        "local": {"calc.h", "../src/calc.h"}, "stdlib": {"string", "cstdio", "sstream"}},
    # @tiny/calc (its own name) is local; author.name is not a name of the repo; a repo of JS and TS (two sides)
    "tiny-js": {"lang": "js", "also": ["ts"], "test_file": "test/calc.test.ts",
        "packages": {"chalk", "vitest", "typescript"}, "test_only": {"vitest", "typescript"},
        "local": {"./parse.ts", "../src/index.js", "@tiny/calc/src/parse.ts"}, "stdlib": {"node", "path"}},
    # only quoted paths inside import blocks count; the indirect require is left out
    "tiny-go": {"lang": "go", "test_file": "calc/calc_test.go",
        "packages": {"github.com/tidwall/match", "github.com/google/go-cmp"}, "test_only": {"github.com/google/go-cmp"},
        "local": {"example.com/tinycalc/calc"}, "stdlib": {"fmt", "os", "strconv", "strings", "testing"}},
    # imports name packages (a class, a static member or a Kotlin top-level function is cut off); the repo's own
    # `package` lines are local; a Maven group joins the imports when it is their package (org.apache.commons),
    # gson's group (com.google.code.gson) is not its package (com.google.gson): two entries
    "tiny-java": {"lang": "java", "also": ["kotlin"], "test_file": "src/test/java/com/example/calc/CalcTest.java",
        "packages": {"com.google.gson", "com.google.code.gson", "org.apache.commons", "org.junit.jupiter"},
        "test_only": {"org.junit.jupiter"},
        "local": {"com.example.calc", "com.example.calc.text"}, "stdlib": {"java", "kotlin"}},
    # block and file-scoped namespaces are local (also through `using static`); test packages are dev by name or
    # PrivateAssets; Xunit (the namespace) joins xunit (the package id)
    "tiny-cs": {"lang": "csharp", "test_file": "Calc.Tests/CalcTests.cs",
        "packages": {"Newtonsoft.Json", "Xunit", "xunit.runner.visualstudio", "Microsoft.NET.Test.Sdk"},
        "test_only": {"Xunit", "xunit.runner.visualstudio", "Microsoft.NET.Test.Sdk"},
        "local": {"Tiny.Calc", "Tiny.Calc.Text"}, "stdlib": {"System"}},
    # the c_include scanner: quoted and repo headers are local, no package (the Makefile links no library)
    "tiny-c": {"lang": "c", "test_file": "tests/test_eval.c", "packages": set(), "test_only": set(),
        "local": {"parser.h", "eval.h", "lexer.h", "../src/parser.h"}, "stdlib": {"stdio.h", "stdlib.h", "assert.h"}},
    # the python_ast scanner: yaml is PyYAML; black is declared only (dev), pytest is imported by tests only
    "tiny-py": {"lang": "python", "test_file": "tests/test_util.py",
        "packages": {"PyYAML", "click", "pytest", "black"}, "test_only": {"pytest", "black"},
        "local": {"tinypy"}, "stdlib": {"os"}},
    # Each small repo has one line that only looks like an import (in a comment, a string, a raw string,
    # a template, an HTML comment of a .vue file): no row has its name. Kotlin: an import names a package (gson's
    # Maven group is another entry, as in Java); kotlin.test is a library, imported by the tests only
    "tiny-kotlin": {"lang": "kotlin", "test_file": "src/test/kotlin/com/example/calc/CalcTest.kt",
        "packages": {"com.google.gson", "com.google.code.gson", "kotlin.test", "org.junit.jupiter",
                     "org.junit.platform"},
        "test_only": {"kotlin.test", "org.junit.jupiter", "org.junit.platform"},
        "local": {"com.example.calc.text"}, "stdlib": {"kotlin"}},
    # sbt artifacts are the package names; fansi is used by a path with no import (declared only)
    "tiny-scala": {"lang": "scala", "test_file": "src/test/scala/tiny/calc/CalcSuite.scala",
        "packages": {"fansi", "munit"}, "test_only": {"munit"},
        "local": {"tiny.calc.text.Fmt"}, "stdlib": {"scala"}},
    # a namespace is not its Composer package (Psr\Log, psr/log: two entries); `php` in require is the platform;
    # a class with no namespace is PHP's own; a required path is local
    "tiny-php": {"lang": "php", "test_file": "tests/CalcTest.php",
        "packages": {"psr/log", "Psr\\Log", "phpunit/phpunit", "PHPUnit\\Framework"},
        "test_only": {"phpunit/phpunit", "PHPUnit\\Framework"},
        "local": {"Tiny\\Calc", "/Fmt.php"}, "stdlib": {"InvalidArgumentException"}},
    # gemspec and Gemfile (a `group :test do` block is dev); minitest and json are Ruby's own gems
    "tiny-ruby": {"lang": "ruby", "test_file": "test/tiny_calc_test.rb",
        "packages": {"rainbow", "minitest", "rake"}, "test_only": {"minitest", "rake"},
        "local": {"tiny_calc", "tiny_calc/fmt"}, "stdlib": {"json", "minitest"}},
    # package:tiny_calc/... is the package's own; 'src/fmt.dart' is a file next to the importer
    "tiny-dart": {"lang": "dart", "test_file": "test/calc_test.dart",
        "packages": {"path", "test"}, "test_only": {"test"},
        "local": {"tiny_calc/calc.dart", "src/fmt.dart"}, "stdlib": {"dart"}},
    # no package (like tiny-c); a module build.zig adds is local, so is a file next to the importer
    "tiny-zig": {"lang": "zig", "test_file": "tests/calc_test.zig", "packages": set(), "test_only": set(),
        "local": {"tiny_calc", "fmt.zig"}, "stdlib": {"std"}},
    "tiny-ts": {"lang": "ts", "test_file": "test/calc.test.ts",
        "packages": {"picocolors", "vitest", "typescript", "@types/node"},
        "test_only": {"vitest", "typescript", "@types/node"},
        "local": {"./parse.js", "../src/index.js", "../src/parse.js"}, "stdlib": {"node"}},
    # Cargo.toml's tiny-calc is `use tiny_calc` (name_fold); `mod fmt;` is src/fmt.rs; itoa is used by a path only
    "tiny-rust": {"lang": "rust", "test_file": "tests/calc.rs",
        "packages": {"itoa", "pretty_assertions"}, "test_only": {"pretty_assertions"},
        "local": {"crate", "tiny_calc", "fmt"}, "stdlib": {"std"}},
    # a .vue file is read in its <script> only (the js profile's regions; ts claims .vue too)
    "tiny-vue": {"lang": "js", "test_file": "test/calc.test.js",
        "packages": {"vue", "vitest"}, "test_only": {"vitest"},
        "local": {"./components/SumBox.vue", "./calc.js", "../calc.js", "../src/calc.js"}, "stdlib": set()},
}
