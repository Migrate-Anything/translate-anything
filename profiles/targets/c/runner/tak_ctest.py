"""The kit's test runner for the C and C++ targets, the compiler, `nm` and Python's standard library: the shape every
target's runner gives tak (JUnit XML with each test under its file's path, a file that does not compile reported as not
loaded, `--only <file>#<name>`, `--list --files`), with no library to fetch, so a std_only run uses it too (C has no
test framework in its standard library). Run by the profile's `test` command, in the target root:

    python3 tak_ctest.py [--cc cc] [--std c11] [--exts .c] [--tests tests] [--only <ids>] [--files <paths>]
                         [--timeout 600] [--list]

1. Compiles every program file (an ending of --exts, outside the tests, examples/ and the build folders) into an
   object with -Iinclude -Isrc (and $CPPFLAGS, $CFLAGS or $CXXFLAGS); a file that defines `main` is a program's, left
   out of the tests' link. A program file that does not compile stops the round (every test file is reported as not
   loaded, with the compiler's words).
2. Each test file under --tests (every file of an ending of --exts there, a file that defines no test is a helper,
   linked into every test) is compiled; its tests are its functions named `test_*` (found with nm); a generated main
   calls one of them by name. Linked with the program's objects, the helpers and $LDLIBS (default -lm). A test file that
   does not compile or link is reported as a file that did not load; the others still run. A linker names an
   object, not the file it was compiled from: for each object of this runner its words name, a line in the
   compiler's own shape (`<file>:1:1: error: <the linker's words>`) is put before them, so what reads the compiler's
   errors reads whose file a failed link is in (a call to a function no file defines, a function defined twice).
3. Each test runs in its own process: it passes when it returns and the process exits 0; a failed `assert`, an
   `abort()`, `exit(1)`, a crash or a test running longer than --timeout seconds fails it alone (its stderr is the
   message).
4. Prints JUnit XML on stdout (a suite per test file, a test named by its function) and a line per failure on stderr;
   exits 0 when every test passed.

--only takes `<file>#<name>` ids joined by commas (to run those tests only). --list: the tests, none
run; with --files only those test files are compiled (a list links nothing). The kit's tool: never part of the
translation or its delivery.

Each object is kept in .tak-test/c/obj/ (named by its file's path) with what it was made from, and compiled again only
when that changed: the compiler, its flags, the file's content, the content of every header the compiler said it read
(-MD), or the names in the folders those come from (a new header that would shadow one). Each agent that translates a
test file lists it, one at a time behind the build lock, and a compile of every file per list made each wait for all
the others' builds. TAK_FRESH=1 (a test round) or TAK_ONCE=off compiles every file again. Objects are compiled
$TAK_JOBS at a time (default: half the CPUs, at most 8).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tak_once  # beside this file, in the kit and in a run's copy of the profiles

SKIP = {".git", ".tak-build", ".tak-test", "build", "examples", "tests", "test", "node_modules"}


def _sh(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"}, check=False)


def _defined(cc: str, obj: Path, cwd: Path) -> list[str]:
    """The functions an object defines, in its order (nm -C reads C++ names back: `test_add()`)."""
    out = _sh(["nm", "-C", "--defined-only", "-n", str(obj)], cwd).stdout
    names = []
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[1] in ("T", "t"):
            names.append(re.sub(r"\(.*$", "", parts[2]))
    return names


class Objects:
    """The objects of one call: compiled, or kept from an earlier call when nothing they were made from changed."""

    def __init__(self, root: Path, obj: Path, cmd: list[str]):
        self.root, self.obj, self.cmd = root, obj, cmd
        self.base = json.dumps([tak_once.VERSION, cmd, tak_once.tool_id(cmd[0])])
        self.fresh = tak_once.fresh()
        self._seen: dict[str, str] = {}
        self.compiled = self.kept = 0

    def _sum(self, f: str) -> str:
        """A file the object read: inside the target by content; outside it (system headers) by size and time (the
        compiler's identity covers an upgrade)."""
        if f not in self._seen:
            p = Path(f) if os.path.isabs(f) else self.root / f
            try:
                inside = p.resolve().is_relative_to(self.root.resolve())
                st = p.stat()
                self._seen[f] = tak_once.content_hash(p) if inside else f"{st.st_size}:{st.st_mtime_ns}"
            except OSError:
                self._seen[f] = "missing"
        return self._seen[f]

    def _key(self, src: str, deps: list[str]) -> str:
        dirs = {os.path.dirname(src) or ".", *(x[2:] for x in self.cmd if x.startswith("-I")),
                *(os.path.dirname(d) or "." for d in deps if not os.path.isabs(d))}
        names = []
        for d in sorted(dirs):
            try:
                names.append([d, sorted(os.listdir(self.root / d))])
            except OSError:
                names.append([d, None])
        return hashlib.sha256(json.dumps([self.base, src, [[d, self._sum(d)] for d in deps], names]).encode()) \
            .hexdigest()

    def get(self, src: str) -> tuple[str, list[str], str]:
        """(object, the functions it defines, "") or ("", [], the compiler's errors)."""
        stem = re.sub(r"[^A-Za-z0-9_.-]", "_", src)[-80:]
        o = self.obj / f"{stem}-{hashlib.sha256(src.encode()).hexdigest()[:8]}.o"
        meta = o.with_suffix(".json")
        if not self.fresh:
            try:
                m = json.loads(meta.read_text())
                if o.is_file() and m["key"] == self._key(src, m["deps"]):
                    self.kept += 1
                    return str(o), m["defined"], ""
            except (OSError, ValueError, KeyError, TypeError):
                pass
        tmp, dep = o.with_suffix(f".{os.getpid()}.o"), o.with_suffix(f".{os.getpid()}.d")
        t0 = time.time()
        c = _sh([*self.cmd, "-c", src, "-o", str(tmp), "-MD", "-MF", str(dep)], self.root)
        self.compiled += 1
        if c.returncode != 0:
            tmp.unlink(missing_ok=True)
            dep.unlink(missing_ok=True)
            meta.unlink(missing_ok=True)
            return "", [], c.stderr
        try:
            deps = _depfile(dep.read_text())
        except OSError:
            deps = []
        dep.unlink(missing_ok=True)
        defined = _defined(self.cmd[0], tmp, self.root)
        os.replace(tmp, o)
        changed = any((self.root / d).stat().st_mtime > t0 for d in deps if (self.root / d).exists())
        if changed:                    # edited while it compiled: this object serves this call only
            meta.unlink(missing_ok=True)
        else:
            mt = meta.with_suffix(f".{os.getpid()}.json")
            mt.write_text(json.dumps({"key": self._key(src, deps), "deps": deps, "defined": defined}))
            os.replace(mt, meta)
        return str(o), defined, ""


def _placed(err: str, src_of: dict[str, str]) -> str:
    """The linker's words `err` with, before them, one line in the compiler's shape for each (file, message) of an
    object in `src_of` (object file name -> the file it was compiled from) that they name. The message is the line
    that names the object, with the next one when it ends in a colon (GNU ld: "x.o: in function `f':" and then
    "x.c:(.text+0x15): undefined reference to `g'")."""
    lines, out = err.splitlines(), []
    for i, line in enumerate(lines):
        for name in dict.fromkeys(re.findall(r"[^\s:;'`\"()]+\.o\b", line)):
            src = src_of.get(os.path.basename(name))
            if not src:
                continue
            msg = line.strip()
            if msg.endswith(":") and i + 1 < len(lines):
                msg += " " + lines[i + 1].strip()
            row = f"{src}:1:1: error: the link fails at this file's object: {msg[:500]}"
            if row not in out and len(out) < 40:
                out.append(row)
    return "\n".join([*out, err]) if out else err


def _depfile(text: str) -> list[str]:
    """The prerequisites of a make rule written by -MD (`x.o: a.c b.h \\` lines; a space in a name is `\\ `)."""
    body = text.replace("\\\n", " ").split(":", 1)[-1]
    names = re.findall(r"(?:\\ |[^\s])+", body)
    return list(dict.fromkeys(n.replace("\\ ", " ") for n in names))


def _jobs() -> int:
    try:
        return max(1, int(os.environ.get("TAK_JOBS", "")))
    except ValueError:
        return max(1, min(8, (os.cpu_count() or 2) // 2))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default=os.environ.get("CC", "cc"))
    ap.add_argument("--std", default="")
    ap.add_argument("--exts", default=".c")
    ap.add_argument("--tests", default="tests")
    ap.add_argument("--only", default="")
    ap.add_argument("--files", default="")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    root = Path.cwd()
    exts = tuple(x for x in a.exts.split(",") if x)
    cpp = exts != (".c",)
    flags = shlex.split(os.environ.get("CPPFLAGS", "")) + shlex.split(os.environ.get("CXXFLAGS" if cpp else "CFLAGS", ""))
    std = [f"-std={a.std}"] if a.std else []
    inc = [f"-I{d}" for d in ("include", "src") if (root / d).is_dir()]
    out = root / ".tak-test" / "c"
    (out / "obj").mkdir(parents=True, exist_ok=True)
    only = {x.strip() for x in a.only.split(",") if x.strip()}
    want = {x.strip() for x in a.files.split(",") if x.strip()}

    prog = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p.name.endswith(exts)
                  and not (SKIP & set(p.relative_to(root).parts[:-1])) and not any(x.startswith(".") for x in p.relative_to(root).parts[:-1]))
    made = Objects(root, out / "obj", [a.cc, *std, *inc, *flags])
    pool = ThreadPoolExecutor(_jobs())
    objs, why = [], ""
    src_of: dict[str, str] = {}             # an object's file name -> the file it was compiled from
    for f, (o, names, err) in zip(prog, pool.map(made.get, prog)):
        if err:
            why += err
        elif "main" not in names:
            objs.append(o)
            src_of[os.path.basename(o)] = f
    tdir = root / a.tests
    tests = sorted(p.relative_to(root).as_posix() for p in tdir.rglob("*") if p.is_file() and p.name.endswith(exts)) \
        if tdir.is_dir() else []
    if a.list and want:                # a list links nothing: the other test files are not needed
        tests = [t for t in tests if t in want]
    broken: dict[str, str] = {}
    results: dict[str, list[dict]] = {}
    if why:
        broken = {t: "the program does not compile:\n" + why[-6000:] for t in tests if not want or t in want}
        tests = []
    tobjs: dict[str, tuple[str, list[str]]] = {}
    for t, (o, names, err) in zip(tests, pool.map(made.get, tests)):
        if err:
            broken[t] = err[-6000:]
            continue
        tobjs[t] = (o, [n for n in names if n.startswith("test_")])
        src_of[os.path.basename(o)] = t
    pool.shutdown()
    tak_once._log(out / "obj", {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "out": str(out / "obj"),
                                "compiled": made.compiled, "kept": made.kept})
    helpers = [o for o, names in tobjs.values() if not names]
    libs = shlex.split(os.environ.get("LDLIBS", "-lm"))
    for i, (t, (o, names)) in enumerate(tobjs.items()):
        if not names or (want and t not in want):
            continue
        ids = None if not only else [x.split("#", 1)[1] for x in only if x.split("#", 1)[0] == t]
        if ids == []:
            continue
        names = [n for n in names if ids is None or n in ids]
        if a.list:
            results[t] = [{"name": n, "status": "pass", "message": "", "detail": "", "seconds": 0} for n in names]
            continue
        m = out / f"main{i}{'.cpp' if cpp else '.c'}"
        decl = "".join(f"void {n}({'' if cpp else 'void'});\n" for n in names)
        calls = "".join(f'    if (!strcmp(argv[1], "{n}")) {{ {n}(); return 0; }}\n' for n in names)
        m.write_text(f"#include <string.h>\n{decl}int main(int argc, char **argv) {{\n    if (argc < 2) return 2;\n"
                     f"{calls}    return 3;\n}}\n")
        exe = out / f"t{i}"
        c = _sh([a.cc, *std, *flags, str(m), o, *helpers, *objs, "-o", str(exe), *libs], root)
        if c.returncode != 0:
            broken[t] = "the test file does not link:\n" + _placed(c.stderr, src_of)[:6000]
            continue
        done = []
        for n in names:
            t0 = time.monotonic()
            try:
                r = subprocess.run([str(exe), n], cwd=root, capture_output=True, text=True, timeout=a.timeout,
                                   errors="replace", check=False)
                if r.returncode == 0:
                    st, msg = "pass", ""
                else:
                    sig = f"signal {-r.returncode}" if r.returncode < 0 else f"exit {r.returncode}"
                    last = (r.stderr.strip().splitlines() or [""])[-1]
                    st, msg = "failure", f"{last} ({sig})" if last else f"the test failed ({sig})"
                detail = (r.stderr + r.stdout)[-4000:]
            except subprocess.TimeoutExpired:
                st, msg, detail = "error", f"the test ran longer than {a.timeout} s (stopped)", ""
            done.append({"name": n, "status": st, "message": msg, "detail": detail,
                         "seconds": round(time.monotonic() - t0, 3)})
        results[t] = done
    x = ['<?xml version="1.0" encoding="UTF-8"?>', "<testsuites>"]
    for t, w in broken.items():
        x.append(f'  <testcase name={quoteattr(t)} file={quoteattr(t)}><failure message="the test file did not '
                 f'build">{escape(w)}</failure></testcase>')
    failed = 0
    for t, cases in results.items():
        x.append(f'  <testsuite name={quoteattr(t)} tests="{len(cases)}">')
        for c in cases:
            body = ""
            if c["status"] != "pass":
                failed += 1
                body = f'<{c["status"]} message={quoteattr(c["message"][:2000])}>{escape(c["detail"])}</{c["status"]}>'
                print(f"FAIL {t} {c['name']}: {c['message']}", file=sys.stderr)
            x.append(f'    <testcase name={quoteattr(c["name"])} classname={quoteattr(t)} file={quoteattr(t)} '
                     f'time="{c["seconds"]}">{body}</testcase>')
        x.append("  </testsuite>")
    x.append("</testsuites>")
    print("\n".join(x))
    print(f"{sum(len(c) for c in results.values())} tests, {failed} failed, {len(broken)} files did not build",
          file=sys.stderr)
    for t, w in broken.items():
        print(f"DID NOT BUILD {t}\n{w}", file=sys.stderr)
    return 0 if a.list or (failed == 0 and not broken) else 1


if __name__ == "__main__":
    sys.exit(main())
