"""What is a comment and what is the text of a string in a language: a table of the profile, one scanner for all.

A language profile (`lang.toml` [source], `target.toml` [target]) has `lexical`, a table:

    line_comments   ["//"]                 each opener runs to the end of the line
    block_comments  [["/*", "*/"]]         opener and closer
    nested          false                  a block opener inside a block opens another one (Rust, Swift, Kotlin)
    strings         [{open, close, ...}]   each form of string; keys per form:
                      escape     true      a backslash keeps the next character in the text
                      multiline  false     the text may run over lines
                      hashes     false     Rust raw strings: `open` is a prefix + the quote (`r"`), any number of `#`
                                           between them and after the close (r#".."#)
    chars           false                  'x' with at most one escaped character is a character, not a string
                                           (C, Rust: in Rust a lifetime 'a is not one)
    regex_literals  false                  JS and TS: `/../flags` where a value may start
    templates       {}                     JS and TS: {open: "`", interp: ["${", "}"]}: the text of a template is dropped,
                                           the code in its interpolation is kept

The scanner (`strip`) drops comments and the text of strings (the quotes and the line breaks stay), so a stub marker, a
forbidden call or a name in a comment or a string is not read as code. `noise` is the same by one regular expression
(fast: no nesting, no regex literals), for the name readers. A language is told here, not in code: a new language fills
the table. tak/profiles/profilecheck.py checks the table when the profile loads (`problems`).
"""

from __future__ import annotations

import functools
import json
import re

KEYS = {"line_comments", "block_comments", "nested", "strings", "chars", "regex_literals", "templates"}
STRING_KEYS = {"open", "close", "escape", "multiline", "hashes"}

NONE: dict = {"line_comments": []}          # a table with nothing in it: the text as it is


def table(x) -> dict:
    """The table of a side (its `lexical`) or the table itself. A language with none (a profile that says nothing,
    a language with no profile, a run with hints off) has nothing read as a comment or a string (NONE): better no hint
    than another language's read wrong without anyone knowing. Every table is a profile's
    (profiles/langs/c/lang.toml): the kit holds none of a language."""
    if isinstance(x, str):
        return NONE
    if isinstance(x, dict):
        return x or NONE
    return getattr(x, "lexical", None) or NONE


def problems(lex) -> list[str]:
    """What is wrong with a `lexical` table (checked when the profile loads: a wrong table must not silently read a
    language as C)."""
    if not isinstance(lex, dict):
        return ["lexical must be a table"]
    bad = [f"lexical.{k} is not a key (one of {', '.join(sorted(KEYS))})" for k in lex if k not in KEYS]
    lc = lex.get("line_comments", [])
    if not (isinstance(lc, list) and all(isinstance(x, str) and x for x in lc)):
        bad.append("lexical.line_comments is a list of openers")
    bc = lex.get("block_comments", [])
    if not (isinstance(bc, list) and all(isinstance(x, list) and len(x) == 2 and all(isinstance(y, str) and y for y in x)
                                         for x in bc)):
        bad.append('lexical.block_comments is a list of [open, close]')
    for k in ("nested", "chars", "regex_literals"):
        if k in lex and not isinstance(lex[k], bool):
            bad.append(f"lexical.{k} is true or false")
    ss = lex.get("strings", [])
    if not isinstance(ss, list):
        return [*bad, "lexical.strings is a list of {open, close}"]
    for i, s in enumerate(ss):
        if not isinstance(s, dict) or not isinstance(s.get("open"), str) or not s["open"] \
                or not isinstance(s.get("close"), str) or not s["close"]:
            bad.append(f"lexical.strings[{i}] needs an open and a close (text)")
            continue
        bad += [f"lexical.strings[{i}].{k} is not a key (one of {', '.join(sorted(STRING_KEYS))})"
                for k in s if k not in STRING_KEYS]
        bad += [f"lexical.strings[{i}].{k} is true or false" for k in ("escape", "multiline", "hashes")
                if k in s and not isinstance(s[k], bool)]
    t = lex.get("templates", {})
    if t and not (isinstance(t, dict) and isinstance(t.get("open"), str) and t["open"]
                  and isinstance(t.get("interp"), list) and len(t["interp"]) == 2
                  and all(isinstance(y, str) and y for y in t["interp"])):
        bad.append('lexical.templates is {open = "`", interp = ["${", "}"]}')
    return bad


# ---- one regular expression (the name readers) -------------------------------------------------------------------

def regex(lex) -> re.Pattern | None:
    """The one regular expression that matches a comment or a string of the table (None: the table has none)."""
    return _noise(json.dumps(table(lex), sort_keys=True))


@functools.lru_cache(maxsize=64)
def _noise(key: str) -> re.Pattern | None:
    lex = json.loads(key)
    alts = [re.escape(o) + "[^\\n]*" for o in lex.get("line_comments", [])]
    alts += [re.escape(o) + ".*?" + re.escape(c) for o, c in lex.get("block_comments", [])]
    forms = [s for s in lex.get("strings", []) if not s.get("hashes")]
    for s in sorted(forms, key=lambda s: -len(s["open"])):
        o, c = re.escape(s["open"]), re.escape(s["close"])
        stop = re.escape(s["close"][0])
        if s.get("multiline"):
            # [^\\], not `.`: two ways to read a backslash make a quote left open before many of them try every split
            alts.append(o + (r"(?:\\.|[^\\])*?" if s.get("escape", True) else ".*?") + c)
        else:
            alts.append(o + (r"(?:\\.|[^" + stop + r"\\\n])*" if s.get("escape", True) else r"[^" + stop + r"\n]*") + c)
    if t := lex.get("templates"):
        o = re.escape(t["open"])
        alts.append(o + r"(?:\\.|[^" + re.escape(t["open"][0]) + r"\\])*" + o)
    if lex.get("chars"):
        alts.append(r"'(?:\\.|[^'\\\n])*'")
    return re.compile("|".join(alts), re.DOTALL) if alts else None


def noise(text: str, lex) -> str:
    """The code without comments and the text of strings, by one regex; line breaks kept (the declaration regexes
    anchor on them). Not nested comments, not raw strings with hashes, not regex literals: strip does those."""
    rx = regex(lex)
    return rx.sub(lambda m: "\n" * m.group(0).count("\n") or " ", text) if rx else text


# ---- the scanner ------------------------------------------------------------------------------------------------

_CHAR = re.compile(r"'(?:\\.[^'\n]{0,8}|[^\\'\n])'")   # a character literal ('/', '\'', '\u{1F600}'), not a lifetime

# a `/` after one of these (or at the start) opens a regex literal in JS/TS; after a name, a number, `)` or `]` it
# divides. `}` ends a block more often than an object, so a regex may follow it.
_JS_RX_AFTER = set("(,=:[!&|?{};+-*%<>~^}")
_JS_RX_WORDS = {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case", "do", "else",
                "yield", "await"}


def strip(text: str, lex, keep_strings: bool = False) -> str:
    """Code without comments and without the text inside string literals (quotes kept), line breaks kept.
    keep_strings: the text of strings, templates, characters and regex literals stays (only comments go)."""
    lex = table(lex)
    if lex is NONE:
        return text
    lines = tuple(sorted(lex.get("line_comments", []), key=len, reverse=True))
    blocks = sorted(lex.get("block_comments", []), key=lambda b: -len(b[0]))
    forms = sorted(lex.get("strings", []), key=lambda s: -len(s["open"]))
    nested, chars = lex.get("nested", False), lex.get("chars", False)
    rx_lit, tpl = lex.get("regex_literals", False), lex.get("templates") or {}
    tpl_open, (i_open, i_close) = tpl.get("open", ""), tpl.get("interp") or ("", "")
    out: list[str] = []
    n, i = len(text), 0
    # with no regex literal or template, only the first characters of an opener matter: jump from one to the next
    fast = None if rx_lit or tpl_open else re.compile(
        "[" + "".join(sorted({re.escape(o[0]) for o in (*lines, *(b[0] for b in blocks), *(f["open"] for f in forms))}
                             | ({"'"} if chars else set()))) + "]")
    frames: list[int] = []          # templates: one per open interpolation, the depth of { inside it
    sig, word = "", ""              # regex literals: the last code character (w: a name or number) and that name

    def string(start: int, body: int, close: str, one_line: bool, escapes: bool = True) -> int:
        """Keep the opening text[start:body] and the close; drop the body but keep its line breaks."""
        j = body
        while j < n and not text.startswith(close, j) and not (one_line and text[j] == "\n"):
            j += 2 if escapes and text[j] == "\\" else 1
        found = j < n and text.startswith(close, j)
        if keep_strings:
            out.append(text[start:j + len(close)] if found else text[start:min(j, n)])
        else:
            out.append(text[start:body] + "\n" * text.count("\n", body, min(j, n)) + (close if found else ""))
        return j + len(close) if found else j

    def template(j: int) -> int:
        """Template text from j: dropped up to the closing quote or the next interpolation (kept, back to code)."""
        start = j
        while j < n:
            if text[j] == "\\":
                j += 2
            elif text.startswith(tpl_open, j):
                out.append(text[start:j + len(tpl_open)] if keep_strings
                           else "\n" * text.count("\n", start, j) + tpl_open)
                return j + len(tpl_open)
            elif text.startswith(i_open, j):
                out.append(text[start:j + len(i_open)] if keep_strings
                           else "\n" * text.count("\n", start, j) + i_open)
                frames.append(0)
                return j + len(i_open)
            else:
                j += 1
        out.append(text[start:n] if keep_strings else "\n" * text.count("\n", start, n))
        return n

    def opened(s: dict) -> tuple[int, str] | None:
        """(where the body starts, the closer) when string form s opens at i."""
        o = s["open"]
        if o[0].isalnum() and i and (text[i - 1].isalnum() or text[i - 1] == "_"):
            return None                 # r"..": a prefix is the start of a word, not the end of one
        if s.get("hashes"):
            if not text.startswith(o[:-1], i):
                return None
            j = i + len(o) - 1
            k = j
            while k < n and text[k] == "#":
                k += 1
            if text.startswith(o[-1], k):
                return k + 1, s["close"] + "#" * (k - j)
            return None
        return (i + len(o), s["close"]) if text.startswith(o, i) else None

    while i < n:
        if fast:
            m = fast.search(text, i)
            if m is None:
                out.append(text[i:])
                break
            if m.start() > i:
                out.append(text[i:m.start()])
                i = m.start()
        ch = text[i]
        if lines and text.startswith(lines, i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        for o, c in blocks:
            if text.startswith(o, i):
                j, depth = i + len(o), 1
                while j < n and depth:
                    if nested and text.startswith(o, j):
                        depth, j = depth + 1, j + len(o)
                    elif text.startswith(c, j):
                        depth, j = depth - 1, j + len(c)
                    else:
                        j += 1
                out.append("\n" * text.count("\n", i, j))
                i = j
                break
        else:
            for s in forms:
                if (m := opened(s)):
                    i = string(i, m[0], m[1], not s.get("multiline"), s.get("escape", True))
                    sig, word = '"', ""
                    break
            else:
                if tpl_open and text.startswith(tpl_open, i):
                    out.append(tpl_open)
                    i, sig, word = template(i + len(tpl_open)), '"', ""
                    continue
                if chars and ch == "'" and (m := _CHAR.match(text, i)):
                    out.append(m.group(0) if keep_strings else "''")
                    i = m.end()
                    continue
                if rx_lit and ch == "/" and (sig == "" or sig in _JS_RX_AFTER or (sig == "w" and word in _JS_RX_WORDS)):
                    j, cls = i + 1, False
                    while j < n and text[j] != "\n" and (cls or text[j] != "/"):
                        if text[j] == "\\":
                            j += 1
                        elif text[j] == "[":
                            cls = True
                        elif text[j] == "]":
                            cls = False
                        j += 1
                    if j < n and text[j] == "/":
                        j += 1
                        while j < n and (text[j].isalnum() or text[j] == "_"):
                            j += 1
                        out.append(text[i:j] if keep_strings else "/ /")
                        i, sig, word = j, '"', ""
                        continue
                if frames:
                    if ch == "{":
                        frames[-1] += 1
                    elif text.startswith(i_close, i):
                        if frames[-1] == 0:         # the interpolation ends: back to the template's text
                            frames.pop()
                            out.append(i_close)
                            i, sig, word = template(i + len(i_close)), '"', ""
                            continue
                        frames[-1] -= 1
                out.append(ch)
                if ch.isalnum() or ch in "_$":
                    word = word + ch if sig == "w" else ch
                    sig = "w"
                elif not ch.isspace():
                    sig, word = ch, ""
                i += 1
            continue
        # a comment: the code after it goes on
    return "".join(out)


def region_text(path: str, text: str, regions) -> str:
    """A file whose ending a profile's `regions` names: only group 1 of each match of its regex is code (a .vue
    file's <script>), every other character is a space or a line break (offsets and line numbers stay)."""
    for r in regions or ():
        if isinstance(r, dict) and any(path.endswith(e) for e in r.get("exts") or ()):
            try:
                rx = re.compile(r["regex"])
            except (re.error, KeyError, TypeError):
                return text
            keep = [(m.start(1), m.end(1)) for m in rx.finditer(text) if m.group(1) is not None]
            out, at = [], 0
            for a, b in keep:
                out.append(re.sub(r"[^\n]", " ", text[at:a]))
                out.append(text[a:b])
                at = b
            out.append(re.sub(r"[^\n]", " ", text[at:]))
            return "".join(out)
    return text


def uncomment(text: str, lex) -> str:
    """The code without comments, the text of strings kept, line breaks kept (what a change to the code means)."""
    return strip(text, lex, keep_strings=True)
