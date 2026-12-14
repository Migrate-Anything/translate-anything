"""The kit's test command for the Dart target, the Dart SDK alone: the shape every target's runner gives tak (JUnit
XML with each test under its file's path, a file that does not compile reported as not loaded, `--only <file>#<name>`,
`--list --files`), with no package to fetch, so a std_only run uses it too (package:test is a pub package). Run by the
profile's `test` command, in the target root (after `dart pub get --offline`):

    python3 tak_dart.py [--tests test] [--only <ids>] [--files <paths>] [--timeout 600] [--list]

Each test file under --tests (`*_test.dart`, --files: only these) gets a small entry program (.tak-test/dart/) that
finds the file's top-level functions named `test*` taking no argument through dart:mirrors (the VM's JIT has them),
compiled to a kernel file: a file that does not compile is reported as a file that did not load, with the compiler's
words, and the others still run. Each test then runs in its own process with assertions on (`--enable-asserts`),
between the file's top-level `setUp()` and `tearDown()` when it has them: it passes when it returns (or its Future
completes), fails on a thrown error (an AssertionError or a TestFailure-like error: a failure; anything else: an
error); a test running longer than --timeout seconds, or one that crashes, fails alone. Prints JUnit XML on stdout (a
suite per test file, a test named by its function) and a line per failure on stderr; exits 0 when every test passed.
--only `<file>#<name>` ids joined by commas; --list: the tests, none run. The kit's tool: never part of the
translation or its delivery.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

ENTRY = r"""import 'dart:async';
import 'dart:convert';
import 'dart:mirrors';
import '%(rel)s' as t;

LibraryMirror _lib() => currentMirrorSystem().libraries.values.firstWhere((l) => l.uri == Uri.file(%(abs)s));

List<String> _tests(LibraryMirror lib) => lib.declarations.values
    .whereType<MethodMirror>()
    .where((m) => m.isTopLevel && m.isRegularMethod && m.parameters.where((p) => !p.isOptional).isEmpty)
    .map((m) => MirrorSystem.getName(m.simpleName))
    .where((n) => n.startsWith('test'))
    .toList();

Future<void> _call(LibraryMirror lib, String name) async {
  final r = lib.invoke(Symbol(name), []).reflectee;
  if (r is Future) await r;
}

Future<void> main(List<String> args) async {
  final lib = _lib();
  if (args.first == 'list') {
    print(jsonEncode(_tests(lib)));
    return;
  }
  final has = (String n) => lib.declarations.containsKey(Symbol(n));
  try {
    if (has('setUp')) await _call(lib, 'setUp');
    try {
      await _call(lib, args[1]);
    } finally {
      if (has('tearDown')) await _call(lib, 'tearDown');
    }
    print('TAK PASS');
  } catch (e, st) {
    final kind = (e is AssertionError || e.runtimeType.toString().contains('Failure')) ? 'failure' : 'error';
    print('TAK FAIL ' + jsonEncode({'kind': kind, 'message': '${e.runtimeType}: $e', 'detail': '$st'}));
  }
}
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tests", default="test")
    ap.add_argument("--only", default="")
    ap.add_argument("--files", default="")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    root = Path.cwd()
    only = {x.strip() for x in a.only.split(",") if x.strip()}
    want = {x.strip() for x in a.files.split(",") if x.strip()}
    files = sorted(p.relative_to(root).as_posix() for p in (root / a.tests).rglob("*_test.dart")) \
        if (root / a.tests).is_dir() else []
    files = [f for f in files if not want or f in want]
    out = root / ".tak-test" / "dart"
    out.mkdir(parents=True, exist_ok=True)
    results: dict[str, list[dict]] = {}
    broken: dict[str, str] = {}
    for i, rel in enumerate(files):
        names = None if not only else [x.split("#", 1)[1] for x in only if x.split("#", 1)[0] == rel]
        if names == []:
            continue
        entry = out / f"entry{i}.dart"
        entry.write_text(ENTRY % {"rel": "../../" + rel, "abs": json.dumps(str(root / rel))})
        dill = out / f"entry{i}.dill"
        c = subprocess.run(["dart", "compile", "kernel", str(entry), "-o", str(dill)], capture_output=True, text=True, check=False)
        if c.returncode != 0 or not dill.is_file():
            broken[rel] = (c.stdout + c.stderr)[-6000:]
            continue
        lst = subprocess.run(["dart", "run", str(dill), "list"], capture_output=True, text=True, timeout=120, check=False)
        try:
            tests = json.loads(lst.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            broken[rel] = (lst.stdout + lst.stderr)[-6000:] or "the test file's tests could not be listed"
            continue
        done = []
        for n in tests:
            if names is not None and n not in names:
                continue
            if a.list:
                done.append({"name": n, "status": "pass", "message": "", "detail": "", "seconds": 0})
                continue
            t0 = time.monotonic()
            try:
                r = subprocess.run(["dart", "run", "--enable-asserts", str(dill), "run", n], cwd=root,
                                   capture_output=True, text=True, timeout=a.timeout, check=False)
                lines = r.stdout.splitlines()
                if "TAK PASS" in lines and r.returncode == 0:
                    st, msg, detail = "pass", "", ""
                elif fail := next((x for x in lines if x.startswith("TAK FAIL ")), None):
                    d = json.loads(fail[len("TAK FAIL "):])
                    st, msg, detail = d["kind"], d["message"], d["detail"][-4000:]
                else:
                    st, msg, detail = "error", f"the test crashed (exit {r.returncode})", r.stderr[-4000:]
            except subprocess.TimeoutExpired:
                st, msg, detail = "error", f"the test ran longer than {a.timeout} s (stopped)", ""
            done.append({"name": n, "status": st, "message": msg, "detail": detail,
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
            if c["status"] != "pass":
                failed += 1
                body = f'<{c["status"]} message={quoteattr(c["message"][:2000])}>{escape(c["detail"])}</{c["status"]}>'
                print(f"FAIL {rel} {c['name']}: {c['message']}", file=sys.stderr)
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
