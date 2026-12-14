"""Reads `go test` for tak, through the recipe's reader contract (tak/run/recipe.py: the tool's stdout on stdin, one
JSON object printed). Run in the module's root (the target's, or the copy of the source's: the Go source profile
uses it too).

  gotest.py results      `go test -json` (test2json events): {"tests": [{name, path, status, output}],
                         "build_error"?}. A test is a top-level `func TestX`; a subtest (`TestX/case`) is part of it,
                         its output and failure go to TestX. A package that does not build runs none of its tests
                         while the others go on: the compiler's lines are the build_error. A test that started and
                         never ended (a timeout or a crash ends the package) did not pass. The path is the package's
                         import path.
  gotest.py scope F...   the packages that hold the files F (`./dir`); none given: ./...
  gotest.py list         `go test -json -list`: {"tests": [{name, path, file, line}], "failed_files": {file: why}}:
                         each test placed in the _test.go file of its package's folder that declares it (`go list`
                         gives the folders); a package that did not build names its _test.go files as not loaded.

"""
import json
import re
import subprocess
import sys
from pathlib import Path


def results(stream: str) -> dict:
    tests: dict[tuple[str, str], dict] = {}
    build_out: dict[str, list[str]] = {}
    failed_builds = []
    for line in stream.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        act = o.get("Action")
        if act == "build-output":
            build_out.setdefault(o.get("ImportPath", ""), []).append(o.get("Output", ""))
            continue
        pkg, name = o.get("Package", ""), o.get("Test") or ""
        if not name:
            if act == "fail" and o.get("FailedBuild"):
                failed_builds.append(o["FailedBuild"])
            if act in ("fail", "pass") and pkg:         # the package ended: tests still running did not pass
                for (p, _), t in tests.items():
                    if p == pkg and t["status"] == "run":
                        t["status"] = "fail"
            if act == "output" and pkg:                  # a panic or timeout prints at package level
                for (p, _), t in tests.items():
                    if p == pkg and t["status"] == "run":
                        t["out"].append(o.get("Output", ""))
            continue
        top, sub = name.split("/", 1)[0], "/" in name
        t = tests.setdefault((pkg, top), {"status": "run", "out": []})
        if act == "output":
            t["out"].append(o.get("Output", ""))
        elif act in ("pass", "fail", "skip") and not sub:
            t["status"] = act
    out = [{"name": name, "path": pkg, "status": {"pass": "pass", "skip": "skip"}.get(t["status"], "fail"),
            "output": "".join(t["out"])} for (pkg, name), t in tests.items()]
    data: dict = {"tests": out}
    if failed_builds:
        data["build_error"] = "".join(x for b in failed_builds for x in build_out.get(b, [f"{b}: build failed\n"]))
    return data


def scope(files: list[str]) -> str:
    dirs = sorted({Path(f).parent.as_posix() for f in files})
    return " ".join("." if d == "." else f"./{d}" for d in dirs) or "./..."


def names(out: str) -> tuple[dict[str, list[str]], list[str]]:
    """`go test -json -list`: ({package: [test names]}, [packages that failed to build])."""
    got: dict[str, list[str]] = {}
    failed: list[str] = []
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        pkg = o.get("Package") or o.get("ImportPath") or ""
        if o.get("Action") == "output" and o.get("Package") and not o.get("Test"):
            w = (o.get("Output") or "").strip()
            if re.fullmatch(r"[A-Za-z_]\w*", w) and w not in ("PASS", "FAIL"):
                got.setdefault(pkg, []).append(w)
        elif o.get("Action") == "fail" and not o.get("Test") and pkg:
            failed.append(pkg)
    return got, failed


def _folders(lines: str | None = None) -> dict[str, str]:
    """import path -> its folder, relative to the current one (`go list`)."""
    if lines is None:
        try:
            lines = subprocess.run(["go", "list", "-e", "-f", "{{.ImportPath}}\t{{.Dir}}", "./..."],
                                   capture_output=True, text=True, timeout=600, check=False).stdout
        except (OSError, subprocess.SubprocessError):
            lines = ""
    root, out = Path.cwd().resolve(), {}
    for line in lines.splitlines():
        if "\t" in line:
            imp, d = line.split("\t", 1)
            try:
                out[imp.strip()] = Path(d.strip()).resolve().relative_to(root).as_posix()
            except ValueError:
                pass
    return out


def listing(out: str, folders: dict[str, str]) -> dict:
    got, failed = names(out)
    tests, failed_files = [], {}

    def test_files(pkg: str) -> list[Path]:
        d = folders.get(pkg)
        return sorted(Path(d).glob("*_test.go")) if d is not None else []

    for pkg in failed:
        for f in test_files(pkg):
            failed_files[f.as_posix()] = f"the package {pkg} did not build when its tests were listed"
    for pkg, ns in got.items():
        texts = {f.as_posix(): f.read_text(errors="replace").splitlines() for f in test_files(pkg)}
        for n in ns:
            rx = re.compile(rf"^func\s+{re.escape(n)}\s*\(")
            at = next(((f, i) for f, lines in texts.items() for i, ln in enumerate(lines, 1) if rx.match(ln)), None)
            tests.append({"name": n, "path": pkg, "file": at[0] if at else "", **({"line": at[1]} if at else {})})
    return {"tests": tests, "failed_files": failed_files}


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else ""
    if mode == "results":
        print(json.dumps(results(sys.stdin.read())))
    elif mode == "scope":
        print(scope(argv[2:]))
    elif mode == "list":
        given = argv[argv.index("--folders") + 1] if "--folders" in argv else None     # a recorded `go list`
        print(json.dumps(listing(sys.stdin.read(), _folders(Path(given).read_text() if given else None))))
    else:
        print("usage: gotest.py results | scope <files...> | list", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
