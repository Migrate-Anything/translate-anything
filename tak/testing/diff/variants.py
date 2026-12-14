"""Byte variants of a corpus input: the same input with bytes that are not valid UTF-8, a NUL, a BOM, or cut in
the middle of a character. Any program's handling of such bytes is behaviour the old program defines, so each
variant is compared like the input itself (the old program's output is the answer). Language-free: bytes only.

Where a byte goes in: a position fixed by a hash of the input and the variant (the same every run, so a recorded
answer stays valid)."""

from __future__ import annotations

import hashlib

# name -> bytes put in at the hashed position (the special ones are below)
INSERT = {
    "cont": b"\x80",                 # a continuation byte alone
    "lead": b"\xc3",                 # a lead byte with no continuation
    "overlong": b"\xc0\xaf",         # '/' encoded in two bytes
    "surrogate": b"\xed\xa0\x80",    # U+D800, not allowed in UTF-8
    "big": b"\xf4\x90\x80\x80",      # above U+10FFFF
    "fffe": b"\xfe\xff",             # bytes UTF-8 never has
    "nul": b"\x00",
}
KINDS = [*INSERT, "bom", "cut", "empty"]
WHAT = {"cont": "a lone continuation byte (\\x80)", "lead": "a lead byte with no continuation (\\xc3)",
        "overlong": "an overlong encoding (\\xc0\\xaf)", "surrogate": "an encoded surrogate (\\xed\\xa0\\x80)",
        "big": "a code point above U+10FFFF (\\xf4\\x90\\x80\\x80)", "fffe": "bytes UTF-8 never has (\\xfe\\xff)",
        "nul": "a NUL byte", "bom": "a UTF-8 BOM in front", "cut": "the input cut after its first multi-byte lead "
        "byte (or in half)", "empty": "an empty input", "orig": "the input as it is"}


def _at(data: bytes, salt: str) -> int:
    return int(hashlib.sha256(salt.encode() + data).hexdigest(), 16) % (len(data) + 1) if data else 0


def make(data: bytes, kind: str) -> bytes:
    if kind == "orig":
        return data
    if kind in INSERT:
        i = _at(data, kind)
        return data[:i] + INSERT[kind] + data[i:]
    if kind == "bom":
        return b"\xef\xbb\xbf" + data
    if kind == "cut":
        for i, x in enumerate(data):
            if x >= 0xC0:
                return data[:i + 1]
        return data[:len(data) // 2]
    if kind == "empty":
        return b""
    raise ValueError(f"unknown variant {kind}")
