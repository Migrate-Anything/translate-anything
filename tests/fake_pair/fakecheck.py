"""Fake compiler: every target file containing COMPILE_ERROR yields a cargo-json error. The target's files are those
with the endings given as arguments (`fakecheck.py .kt`; none given: `.rs`). A file holding
LINK_ERROR(<name>) yields an error with no file, as a linker's (a cargo-json message with no span), and a file holding
TEXT_ERROR a failure only the text reader can read (plain words on stderr, no JSON). A Cargo.toml holding
MANIFEST_ERROR stops the build before any file is read, as a manifest that does not parse does (plain words on
stderr)."""
import json
import pathlib
import re
import sys

root = pathlib.Path.cwd()
bad = 0
link, text = [], False
exts = tuple(sys.argv[1:]) or (".rs",)
if (root / "Cargo.toml").is_file() and "MANIFEST_ERROR" in (root / "Cargo.toml").read_text():
    print("error: failed to parse manifest at `Cargo.toml`", file=sys.stderr)
    sys.exit(101)
for p in sorted(f for f in root.rglob("*") if f.is_file() and f.name.endswith(exts)):
    src = p.read_text()
    if "COMPILE_ERROR" in src:
        bad += 1
        rel = str(p.relative_to(root))
        print(json.dumps({"reason": "compiler-message", "manifest_path": str(root / "Cargo.toml"),
                          "message": {"level": "error", "message": "boom", "rendered": f"error: boom\n --> {rel}:1:1",
                                      "spans": [{"file_name": rel, "is_primary": True, "line_start": 1}]}}))
    link += re.findall(r"LINK_ERROR\((\w+)\)", src)
    text = text or "TEXT_ERROR" in src
for name in link:
    print(json.dumps({"reason": "compiler-message", "manifest_path": str(root / "Cargo.toml"),
                      "message": {"level": "error", "message": "linking with `cc` failed: exit status: 1",
                                  "rendered": f"error: linking with `cc` failed: exit status: 1\n  = note: undefined "
                                              f"reference to `{name}'", "spans": []}}))
if text:
    print("error: failed to run custom build command for `calc v0.1.0`", file=sys.stderr)
sys.exit(1 if bad or link or text else 0)
