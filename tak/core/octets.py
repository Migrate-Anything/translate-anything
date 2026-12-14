"""Bytes a test case reads and writes, kept exactly.

A program under test may print bytes that are not UTF-8 (a compressor, an image tool, text in another encoding, a
parser handed broken input). tak runs every case in raw mode (util.run_proc raw=True) and decodes with
`surrogateescape`: each byte that is not part of valid UTF-8 becomes one character U+DC80..U+DCFF of its own, so the
`str` is a lossless copy of the bytes. Comparing two such strings, or a `normalize` regex on them, compares bytes.


On disk such a string is written as JSON with each of those characters as a `\\udcXX` escape (util.write_json,
`escape`): the file stays UTF-8 and json.loads gives back the same string. A case's own input may be given as bytes:
`stdin` and the values of `files` take a string or {"b64": "..."} or {"hex": "..."} (`unpack`). An agent reads a
string with `show` (`\\x80`)."""

from __future__ import annotations

import base64
import binascii
import re

SURR = re.compile("[\ud800-\udfff]")


def decode(b: bytes | None) -> str:
    return (b or b"").decode("utf-8", "surrogateescape")


def encode(s: str) -> bytes:
    return s.encode("utf-8", "surrogateescape")


def escape(text: str) -> str:
    """JSON text (ensure_ascii=False) with every lone surrogate written as a \\uXXXX escape (only strings hold one)."""
    return SURR.sub(lambda m: f"\\u{ord(m.group()):04x}", text)


def is_bytes_spec(v) -> bool:
    return isinstance(v, dict) and len(v) == 1 and next(iter(v)) in ("b64", "hex") and isinstance(next(iter(v.values())), str)


def unpack(v) -> str | None:
    """A case's input: None, a string, {"b64": ...} or {"hex": ...}, as a surrogateescape string."""
    if v is None or isinstance(v, str):
        return v
    if is_bytes_spec(v):
        try:
            raw = base64.b64decode(v["b64"], validate=True) if "b64" in v else bytes.fromhex(v["hex"])
        except (binascii.Error, ValueError) as e:
            raise ValueError(f"bad bytes {v}: {e}") from None
        return decode(raw)
    raise ValueError(f"not a string or {{\"b64\"|\"hex\": ...}}: {v!r}")


def bad_input(v) -> str:
    """'' when `v` is a valid case input (None, a string, {"b64"} or {"hex"}), else why not."""
    try:
        unpack(v)
        return ""
    except ValueError as e:
        return str(e)


def show(s) -> str:
    """A string for a reader: bytes that are not UTF-8 as \\xNN, other text as it is."""
    if not isinstance(s, str):
        return str(s)
    return encode(s).decode("utf-8", "backslashreplace")
