from helpers.core import lex

from tak.core import lexical


def test_uncomment_drops_comments_and_keeps_the_text_of_strings():
    c = "int a; // note\n/* block\nmore */ char *s = \"// not a comment\";\n"
    out = lexical.uncomment(c, lex("c"))
    assert "note" not in out and "block" not in out and '"// not a comment"' in out
    assert out.count("\n") == c.count("\n")
    assert '"// not a comment"' not in lexical.strip(c, lex("c")).replace('""', "")


def test_uncomment_keeps_templates_chars_and_regex_literals_of_js():
    t = "const r = /a\\/b[/]/g; // x\nconst s = `a ${b + '#'} c`; /* y */ let c = 1;\n"
    out = lexical.uncomment(t, lex("js"))
    assert "/a\\/b[/]/g" in out and "`a ${b + '#'} c`" in out and " x" not in out and " y " not in out


def test_uncomment_hash_style_and_nested_rust():
    assert lexical.uncomment("x = '#a' # drop\n", lex("python")) == "x = '#a' \n"
    assert lexical.uncomment("a /* b /* c */ d */ e", {"block_comments": [["/*", "*/"]], "nested": True}) == "a  e"


def test_a_multiline_string_left_open_before_many_backslashes_is_read_at_once():
    # one regex branch per way to read a backslash: an open quote before 40 of them took hours
    import time
    t = 'x = """' + "\\\\" * 40 + "\ny = 1  # note\n"
    start = time.monotonic()
    out = lexical.noise(t, lex("python"))
    assert time.monotonic() - start < 1
    assert "note" not in out and out.count("\n") == t.count("\n")
    assert lexical.noise('s = """a\\"""b"""\n', lex("python")) == "s =  \n"
