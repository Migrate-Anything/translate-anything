"""The small path questions of tak/core/paths.py: each answers as the hand-written copies it took the place of did,
edge cases included (an empty folder, `.`, a trailing `/`, a dotted name)."""

from tak.core.paths import covers, inside, lookup, parent, under, under_any


def test_under_is_the_folder_or_below_it_and_cuts_nothing():
    assert under("a", "a") and under("a/b", "a") and not under("ab", "a")
    assert under("yaml.safe_load", "yaml", ".") and not under("yaml/x", "yaml", ".")
    assert not under("a/b", "a/")           # d is taken as it is
    assert under("/x", "") and not under("x", "")


def test_under_any_reads_a_trailing_slash_as_the_same_folder():
    assert under_any("a/b", ["x", "a/"]) and under_any("a", ["a//"]) and under_any("a/", ["a"])
    assert not under_any("ab", ["a/"]) and not under_any("x", []) and not under_any("x", ["", "/"])
    assert not under_any("x", ["."]) and under_any("./x", ["."])


def test_covers_a_folder_entry_covers_what_is_under_it():
    assert covers("a/", "a/b/c") and covers("a/", "a/") and not covers("a/", "a")
    assert covers("a", "a") and not covers("a", "a/b")
    assert not covers("", "x") and not covers("./", "x")    # the root is no entry here


def test_lookup_finds_the_most_specific_entry():
    es = [{"path": p} for p in ("a/", "a/b/", "a/b/c.c", "x.c", "a/b/c/", "./", "")]
    find = lookup(es)
    want = {"a/z.c": "a/", "a/b/c.c": "a/b/c.c", "a/b/d.c": "a/b/", "a/b/c/e.c": "a/b/c/", "x.c": "x.c",
            "y.c": None, "b/a/x.c": None, "a": None}
    assert {f: (e or {}).get("path") for f, e in ((f, find(f)) for f in want)} == want
    first, second = {"path": "a/", "n": 1}, {"path": "a/", "n": 2}
    assert lookup([first, second])("a/x") is first


def test_inside_a_relative_path_that_does_not_climb_out():
    assert inside("a/b") and inside(".") and inside("./") and inside("a/./b")
    assert not inside("") and not inside("/a") and not inside("../a") and not inside("a/../b")


def test_parent_is_dot_at_the_root():
    assert parent("a/b/c.c") == "a/b" and parent("c.c") == "." and parent("") == "."
