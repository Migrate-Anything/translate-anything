"""The kit's test runner for the Python target, the standard library only (unittest): the shape every target's
runner gives tak (JUnit XML with each test under its file's path, a file that does not import reported as not loaded,
`--only <file>#<name>`, `--list --files`), with no package to install, so a std_only run uses it too (pytest is a
package). Run by the profile's `test` command, in the target root:

    python3 tak_unittest.py [--tests tests] [--only <ids>] [--files <paths>] [--timeout 600] [--list]

1. Finds the test files under --tests: `test_*.py` and `*_test.py` (--files <paths joined by commas>: only these).
2. Runs each file in a child process (a test that calls sys.exit, crashes the interpreter or never ends cannot stop
   the round): its unittest.TestCase classes (each test method, named `Class > method`, with setUp/tearDown and
   setUpClass/tearDownClass) and its module-level functions `test_*` that take no argument (named by the function).
   An AssertionError fails a test (a failure), any other exception too (an error); a test running longer than
   --timeout seconds fails alone (the child is stopped and started again for the tests after it). A file that does
   not import is reported as a file that did not load; the other files still run.
3. Prints JUnit XML on stdout (one <testsuites>, a suite per test file named by its path) and a line per failure on
   stderr; exits 0 when every test passed.

--only takes `<file>#<name>` ids joined by commas (to run those tests only). --list: the tests it
would run, found as for a run, none run: the same XML, every test passing. The target root and its src/ folder are on
sys.path, as for a program of the target. The kit's tool: never part of the translation or its delivery.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import inspect
import io
import json
import os
import signal
import subprocess
import sys
import time
import traceback
import unittest
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

NEST = " > "


def _paths(root: Path, f: Path) -> None:
    for p in (f.parent, root / "src", root):
        if p.is_dir() and str(p) not in sys.path:
            sys.path.insert(0, str(p))


def _load(root: Path, f: Path):
    _paths(root, f)
    rel = f.relative_to(root).with_suffix("")
    name = "_tak_test_" + "_".join(rel.parts)
    spec = importlib.util.spec_from_file_location(name, f)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _cases(mod) -> list[tuple[str, object]]:
    """(name, how to run it) of every test of a module, in the file's order."""
    out = []
    loader = unittest.TestLoader()
    items = sorted(vars(mod).items(), key=lambda kv: _line(kv[1]))
    for name, obj in items:
        if inspect.isclass(obj) and issubclass(obj, unittest.TestCase) and obj.__module__ == mod.__name__:
            out += [(f"{name}{NEST}{m}", (obj, m)) for m in loader.getTestCaseNames(obj)]
        elif inspect.isfunction(obj) and name.startswith("test") and obj.__module__ == mod.__name__ \
                and all(p.default is not p.empty or p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD)
                        for p in inspect.signature(obj).parameters.values()):
            out.append((name, obj))
    return out


def _line(obj) -> int:
    try:
        return inspect.getsourcelines(obj)[1]
    except (OSError, TypeError):
        return 1 << 30


class _Timeout(BaseException):
    pass


def _alarm(_signum, _frame):
    raise _Timeout()


def _run_one(how, timeout: int) -> dict:
    out = io.StringIO()
    t0 = time.monotonic()
    res = {"status": "pass", "message": "", "detail": ""}
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(timeout)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            if isinstance(how, tuple):
                cls, meth = how
                r = unittest.TestResult()
                cls(meth).run(r)
                bad = r.failures or r.errors or r.unexpectedSuccesses
                if r.failures:
                    res = {"status": "failure", "message": r.failures[0][1].strip().splitlines()[-1],
                           "detail": r.failures[0][1]}
                elif r.errors:
                    res = {"status": "error", "message": r.errors[0][1].strip().splitlines()[-1],
                           "detail": r.errors[0][1]}
                elif r.unexpectedSuccesses:
                    res = {"status": "failure", "message": "unexpected success", "detail": ""}
                elif r.skipped and not bad:
                    res = {"status": "skipped", "message": r.skipped[0][1], "detail": ""}
            else:
                how()
    except _Timeout:
        res = {"status": "error", "message": f"the test ran longer than {timeout} s (stopped)", "detail": ""}
    except AssertionError as e:
        res = {"status": "failure", "message": f"AssertionError: {e}", "detail": traceback.format_exc()}
    except unittest.SkipTest as e:
        res = {"status": "skipped", "message": str(e), "detail": ""}
    except SystemExit as e:
        res = {"status": "error", "message": f"the test called sys.exit({e.code}): a test fails by raising, it never "
                                             "ends the process", "detail": ""}
    except BaseException as e:  # noqa: BLE001 - any error of the test fails it
        res = {"status": "error", "message": f"{type(e).__name__}: {e}", "detail": traceback.format_exc()}
    finally:
        signal.alarm(0)
    res["seconds"] = round(time.monotonic() - t0, 3)
    res["out"] = out.getvalue()[-3000:]
    return res


def child(root: Path, f: Path, names: list[str] | None, skip: set[str], timeout: int, listing: bool) -> None:
    """In the child process: one JSON line per event on the real stdout (`start`, `end`, `broken`, `cases`)."""
    w = os.fdopen(os.dup(1), "w", buffering=1)

    def say(**kw):
        w.write(json.dumps(kw) + "\n")
        w.flush()
    try:
        mod = _load(root, f)
        cases = _cases(mod)
    except BaseException as e:  # noqa: BLE001 - a file that does not import is reported, the others run
        say(ev="broken", detail="".join(traceback.format_exception(type(e), e, e.__traceback__))[-6000:])
        return
    want = [(n, h) for n, h in cases if (names is None or n in names) and n not in skip]
    if listing:
        say(ev="cases", names=[n for n, _ in want])
        return
    by_class: dict = {}
    for n, how in want:
        cls = how[0] if isinstance(how, tuple) else None
        if cls is not None and cls not in by_class:
            by_class[cls] = True
            try:
                cls.setUpClass()
            except BaseException as e:  # noqa: BLE001
                for n2, h2 in want:
                    if isinstance(h2, tuple) and h2[0] is cls:
                        say(ev="end", name=n2, status="error", message=f"setUpClass: {type(e).__name__}: {e}",
                            detail=traceback.format_exc(), seconds=0, out="")
                continue
        say(ev="start", name=n)
        say(ev="end", name=n, **_run_one(how, timeout))
    for cls in by_class:
        with contextlib.suppress(BaseException):
            cls.tearDownClass()


def _files(tests: Path, only_files: set[str] | None, root: Path) -> list[Path]:
    if not tests.is_dir():
        return []
    fs = sorted(p for p in tests.rglob("*.py") if p.is_file() and (p.name.startswith("test_") or p.name.endswith("_test.py"))
                and "__pycache__" not in p.parts)
    return [p for p in fs if only_files is None or p.relative_to(root).as_posix() in only_files]


def parent(a) -> int:
    root = Path.cwd()
    only = {x.strip() for x in a.only.split(",") if x.strip()} if a.only else None
    files = _files(root / a.tests, {x.strip() for x in a.files.split(",") if x.strip()} if a.files else None, root)
    results: dict[str, list[dict]] = {}
    broken: dict[str, str] = {}
    for f in files:
        rel = f.relative_to(root).as_posix()
        names = None if only is None else [i.split("#", 1)[1] for i in only if i.split("#", 1)[0] == rel]
        if names == []:
            continue
        done: list[dict] = []
        skip: set[str] = set()
        while True:
            cmd = [sys.executable, __file__, "--one", rel, "--timeout", str(a.timeout)]
            if names is not None:
                cmd += ["--names", json.dumps(names)]
            if skip:
                cmd += ["--skip", json.dumps(sorted(skip))]
            if a.list:
                cmd.append("--list")
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            started = None
            try:
                outs, errs = p.communicate(timeout=None if a.list else a.timeout * 4 + 60)
            except subprocess.TimeoutExpired:
                p.kill()
                outs, errs = p.communicate()
            for line in outs.splitlines():
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if ev.get("ev") == "broken":
                    broken[rel] = ev["detail"]
                elif ev.get("ev") == "cases":
                    done += [{"name": n, "status": "pass", "message": "", "detail": "", "seconds": 0, "out": ""}
                             for n in ev["names"]]
                elif ev.get("ev") == "start":
                    started = ev["name"]
                elif ev.get("ev") == "end":
                    started = None
                    done.append({k: v for k, v in ev.items() if k != "ev"})
                    skip.add(ev["name"])
            if started is None or a.list:
                if p.returncode not in (0, None) and not done and rel not in broken:
                    broken[rel] = (errs or outs)[-6000:] or f"the test file's process ended with {p.returncode}"
                break
            # the child ended (or was stopped) inside a test: that test fails, the ones after it run again
            done.append({"name": started, "status": "error", "seconds": a.timeout,
                         "message": f"the test did not end (stopped after {a.timeout} s) or ended the process "
                                    f"(exit {p.returncode})", "detail": errs[-3000:], "out": ""})
            skip.add(started)
        if done:
            results[rel] = done
    x = ['<?xml version="1.0" encoding="UTF-8"?>', "<testsuites>"]
    for rel, why in broken.items():
        x.append(f'  <testcase name={quoteattr(rel)} file={quoteattr(rel)}><failure message="the test file did not '
                 f'load">{escape(why)}</failure></testcase>')
    failed = 0
    for rel, cases in results.items():
        x.append(f'  <testsuite name={quoteattr(rel)} tests="{len(cases)}">')
        for c in cases:
            st = c["status"]
            body = ""
            if st in ("failure", "error"):
                failed += 1
                body = f'<{st} message={quoteattr(c["message"][:2000])}>{escape(c["detail"][-4000:])}</{st}>'
                print(f"FAIL {rel} {c['name']}: {c['message']}", file=sys.stderr)
            elif st == "skipped":
                body = f'<skipped message={quoteattr(c["message"][:500])}/>'
            if c.get("out"):
                body += f"<system-out>{escape(c['out'])}</system-out>"
            x.append(f'    <testcase name={quoteattr(c["name"])} classname={quoteattr(rel)} file={quoteattr(rel)} '
                     f'time="{c.get("seconds", 0)}">{body}</testcase>')
        x.append("  </testsuite>")
    x.append("</testsuites>")
    print("\n".join(x))
    total = sum(len(c) for c in results.values())
    print(f"{total} tests, {failed} failed, {len(broken)} files did not load", file=sys.stderr)
    for rel, why in broken.items():
        print(f"DID NOT LOAD {rel}\n{why}", file=sys.stderr)
    return 0 if a.list or (failed == 0 and not broken) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tests", default="tests")
    ap.add_argument("--only", default="")
    ap.add_argument("--files", default="")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--one", default="")
    ap.add_argument("--names", default="")
    ap.add_argument("--skip", default="")
    a = ap.parse_args()
    if a.one:
        root = Path.cwd()
        child(root, root / a.one, json.loads(a.names) if a.names else None,
              set(json.loads(a.skip)) if a.skip else set(), a.timeout, a.list)
        return 0
    return parent(a)


if __name__ == "__main__":
    sys.exit(main())
