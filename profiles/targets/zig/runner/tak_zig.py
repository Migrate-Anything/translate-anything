"""The kit's test command for the Zig target (Zig's own `zig test`, with the kit's test runner): run in the target
root by the profile's `test` command:

    python3 tak_zig.py [--tests tests] [--only <ids>] [--files <paths>] [--timeout 600] [--list]

The library is the module `src/root.zig`, named by build.zig.zon's `.name` (a test imports it by that name). Each
test file under --tests (`*_test.zig`, --files: only these) is compiled alone with the runner (tak_runner.zig next to
this file) into .tak-test/bin/; a file that does not compile is reported as a file that did not load, with the
compiler's errors, and the others still run. Each test then runs in its own process: PASS, a failure with its error
name and what std.testing printed, a leak of std.testing.allocator, a skip; a test running longer than --timeout
seconds, or one that crashes, fails alone. Prints JUnit XML on stdout (a suite per test file, a test named by its
`test "..."` text) and a line per failure on stderr; exits 0 when every test passed. --only `<file>#<name>` ids joined
by commas; --list: the tests, none run. The kit's tool: never part of the translation or its delivery.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

HERE = Path(__file__).resolve().parent


def module_name(root: Path) -> str:
    zon = root / "build.zig.zon"
    m = re.search(r'(?m)^\s*\.name\s*=\s*\.@?"?([A-Za-z_][\w]*)', zon.read_text()) if zon.is_file() else None
    return m.group(1) if m else "lib"


def short(name: str) -> str:
    """`calc_test.test.sums a list` -> `sums a list` (`decltest.add` -> `add`)."""
    for sep in (".test.", ".decltest."):
        if sep in name:
            return name.split(sep, 1)[1]
    return name


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tests", default="tests")
    ap.add_argument("--only", default="")
    ap.add_argument("--files", default="")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    root = Path.cwd()
    name = module_name(root)
    lib = root / "src" / "root.zig"
    only = {x.strip() for x in a.only.split(",") if x.strip()}
    want = {x.strip() for x in a.files.split(",") if x.strip()}
    files = sorted(p.relative_to(root).as_posix() for p in (root / a.tests).rglob("*_test.zig")) \
        if (root / a.tests).is_dir() else []
    files = [f for f in files if not want or f in want]
    bins = root / ".tak-test" / "bin"
    bins.mkdir(parents=True, exist_ok=True)
    results: dict[str, list[dict]] = {}
    broken: dict[str, str] = {}
    for rel in files:
        names = None if not only else [i.split("#", 1)[1] for i in only if i.split("#", 1)[0] == rel]
        if names == []:
            continue
        exe = bins / rel.replace("/", "__").removesuffix(".zig")
        cmd = ["zig", "test", "--test-no-exec", f"-femit-bin={exe}", "--test-runner", str(HERE / "tak_runner.zig"),
               "--dep", name, f"-Mroot={rel}", f"-M{name}={lib.relative_to(root).as_posix()}"]
        c = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if c.returncode != 0 or not exe.is_file():
            broken[rel] = (c.stderr + c.stdout)[-6000:]
            continue
        listed = subprocess.run([str(exe), "list"], capture_output=True, text=True, timeout=120, check=False).stdout.splitlines()
        done = []
        for i, full in enumerate(listed):
            tname = short(full)
            if names is not None and tname not in names:
                continue
            if a.list:
                done.append({"name": tname, "status": "pass", "message": "", "detail": "", "seconds": 0})
                continue
            t0 = time.monotonic()
            try:
                r = subprocess.run([str(exe), "run", str(i)], capture_output=True, text=True, timeout=a.timeout, check=False)
                said = r.stdout.strip().splitlines()[-1:] or [""]
                word = said[0]
                if word == "PASS":
                    st, msg = "pass", ""
                elif word == "SKIP":
                    st, msg = "skipped", "skipped"
                elif word == "LEAK":
                    st, msg = "failure", "the test leaked memory of std.testing.allocator"
                elif word.startswith("FAIL"):
                    st, msg = "failure", f"error.{word[5:]}"
                else:
                    st, msg = "error", f"the test crashed (exit {r.returncode})"
                detail = r.stderr[-4000:]
            except subprocess.TimeoutExpired as e:
                st, msg = "error", f"the test ran longer than {a.timeout} s (stopped)"
                detail = (e.stderr or b"")[-2000:].decode("utf-8", "replace") if isinstance(e.stderr, bytes) else ""
            done.append({"name": tname, "status": st, "message": msg, "detail": detail,
                         "seconds": round(time.monotonic() - t0, 3)})
        if done:
            results[rel] = done
    x = ['<?xml version="1.0" encoding="UTF-8"?>', "<testsuites>"]
    for rel, why in broken.items():
        x.append(f'  <testcase name={quoteattr(rel)} file={quoteattr(rel)}><failure message="the test file does not '
                 f'compile">{escape(why)}</failure></testcase>')
    failed = 0
    for rel, cases in results.items():
        x.append(f'  <testsuite name={quoteattr(rel)} tests="{len(cases)}">')
        for c in cases:
            body = ""
            if c["status"] in ("failure", "error"):
                failed += 1
                body = f'<{c["status"]} message={quoteattr(c["message"])}>{escape(c["detail"])}</{c["status"]}>'
                print(f"FAIL {rel} {c['name']}: {c['message']}", file=sys.stderr)
            elif c["status"] == "skipped":
                body = '<skipped message="skipped"/>'
            x.append(f'    <testcase name={quoteattr(c["name"])} classname={quoteattr(rel)} file={quoteattr(rel)} '
                     f'time="{c["seconds"]}">{body}</testcase>')
        x.append("  </testsuite>")
    x.append("</testsuites>")
    print("\n".join(x))
    print(f"{sum(len(c) for c in results.values())} tests, {failed} failed, {len(broken)} files did not compile",
          file=sys.stderr)
    for rel, why in broken.items():
        print(f"DID NOT COMPILE {rel}\n{why}", file=sys.stderr)
    return 0 if a.list or (failed == 0 and not broken) else 1


if __name__ == "__main__":
    sys.exit(main())
