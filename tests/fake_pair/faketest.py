"""Fake nextest: tests listed in target/.fake_tests.json as {name: pass_bool}.

`--list [--files a,b]`: the fake runner's list mode (the target profile's `test_list`, read as `junit_list`): each
`#[test] fn NAME` (other attributes between) of the given files (none: every .rs file under the current folder) as a JUnit test case of its
file, without running anything. A run where an .rs file in a `tests` folder holds COMPILE_ERROR builds no test: the
compiler's words for a person on stderr (no JSON), exit 101."""
import json
import pathlib
import re
import sys
from xml.sax.saxutils import quoteattr

if sys.argv[1:2] == ["--list"]:
    args = sys.argv[2:]
    root = pathlib.Path.cwd()
    if "--files" in args:
        files = [f for f in args[args.index("--files") + 1].split(",") if f]
    else:
        files = sorted(r.as_posix() for p in root.rglob("*.rs") if "target" not in (r := p.relative_to(root)).parts)
    suites = []
    for f in files:                     # one suite per file, named as the file (the name is not part of a test's)
        p = root / f
        text = p.read_text(errors="replace") if p.is_file() else ""
        cases = [f'<testcase name={quoteattr(n)} file={quoteattr(f)} classname={quoteattr(f)}/>'
                 for n in re.findall(r"#\[test\](?:\s*#\[[^\]]*\])*\s*fn\s+(\w+)", text)]
        suites.append(f'<testsuite name={quoteattr(f)} tests="{len(cases)}">{"".join(cases)}</testsuite>')
    print(f'<testsuites>{"".join(suites)}</testsuites>')
    sys.exit(0)

broken = [r for p in sorted(pathlib.Path.cwd().rglob("*.rs"))
          if "tests" in (r := p.relative_to(pathlib.Path.cwd())).parts[:-1] and "COMPILE_ERROR" in p.read_text()]
if broken:
    for r in broken:
        print(f"error[E0308]: mismatched types\n --> {r.as_posix()}:1:1", file=sys.stderr)
    print("error: could not compile `calc` (test) due to 1 previous error", file=sys.stderr)
    sys.exit(101)
spec = json.loads((pathlib.Path.cwd() / ".fake_tests.json").read_text())
print(json.dumps({"type": "suite", "event": "started", "test_count": len(spec)}))
for name, ok in spec.items():
    print(json.dumps({"type": "test", "event": "started", "name": f"calc::eval_tests${name}"}))
    print(json.dumps({"type": "test", "event": "ok" if ok else "failed", "name": f"calc::eval_tests${name}",
                      "stdout": "" if ok else "assertion failed: left == right"}))
