"""The globs of a profile, read the same way everywhere tak reads them."""

from tak.core.paths import glob_disk, glob_path

FILES = ["src/a.cc", "third_party/lib/x.cc", "third_party/top.h", "sub/vendor/y.cc", "lib/copied/z.cc",
         "lib/copied/deep/w.cc", "tests/t.cc", "tests/unit/u.cc"]


def tree(root):
    for f in FILES:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text("int x;\n")
    return root


def found(root, patterns):
    return sorted(p.relative_to(root).as_posix() for p in glob_disk(root, patterns))


def test_a_glob_ending_in_two_stars_is_every_file_under_its_folder(tmp_path):
    """Python before 3.13 matches only folders with a glob ending in `**`: `**/third_party/**` left every file in."""
    root = tree(tmp_path)
    assert found(root, ["**/third_party/**", "**/vendor/**", "lib/copied/**"]) == [
        "lib/copied/deep/w.cc", "lib/copied/z.cc", "sub/vendor/y.cc", "third_party/lib/x.cc", "third_party/top.h"]
    assert found(root, ["tests/**/*"]) == ["tests/t.cc", "tests/unit/u.cc"]       # as it always was
    assert found(root, ["**"]) == sorted(FILES)


def test_the_globs_of_the_line_count_and_of_the_dependency_scan_mean_the_same_files(tmp_path):
    root = tree(tmp_path)
    for pat in ("**/third_party/**", "**/vendor/**", "lib/copied/**", "tests/**/*", "**/*.h", "**"):
        assert found(root, [pat]) == sorted(f for f in FILES if glob_path(f, pat)), pat
