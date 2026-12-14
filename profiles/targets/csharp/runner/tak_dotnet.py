"""The kit's test command for the C# target, the .NET SDK alone: the shape every target's runner gives tak (JUnit XML
with each test under its file's path, a file that does not compile reported as not loaded, `--only <file>#<name>`,
`--list --files`), with no package to fetch, so a std_only run uses it too (xUnit, NUnit and MSTest are NuGet
packages). Run by the profile's `test` command, in the target root:

    python3 tak_dotnet.py [--tests tests] [--only <ids>] [--files <paths>] [--timeout 600] [--list]

Writes a throwaway console project in .tak-test/TakTests/ that compiles the test files under --tests (every `*.cs`,
--files: only these, the others left out) with the kit's runner (TakTest.cs next to this file) and references every
project under src/ (the program), then builds and runs it: the runner prints JUnit XML. When the build fails, the test
files its errors name are left out and reported as files that did not load, and the build runs again; an error in the
program stops the round (every test file is reported, with the compiler's words). The kit's tool: never part of the
translation or its delivery.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

HERE = Path(__file__).resolve().parent
ERR = re.compile(r"^\s*(?P<file>[^\s(][^(\n]*\.cs)\(\d+,\d+\): error (?P<text>.*?)(?: \[[^\]]*\])?$", re.MULTILINE)


def project(root: Path, tests: list[str], tf: str) -> Path:
    d = root / ".tak-test" / "TakTests"
    d.mkdir(parents=True, exist_ok=True)
    refs = "".join(f'    <ProjectReference Include="{p.resolve()}" />\n'
                   for p in sorted((root / "src").rglob("*.csproj")) if ".tak-" not in str(p))
    comp = "".join(f'    <Compile Include="{(root / t).resolve()}" />\n' for t in tests)
    (d / "TakTests.csproj").write_text(f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>{tf}</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <EnableDefaultCompileItems>false</EnableDefaultCompileItems>
    <StartupObject>TakTestRunner</StartupObject>
    <NoWarn>$(NoWarn);CS1591;CS8618;CS8602;CS8604</NoWarn>
    <NuGetAudit>false</NuGetAudit>
  </PropertyGroup>
  <ItemGroup>
{comp}    <Compile Include="{HERE / 'TakTest.cs'}" />
  </ItemGroup>
  <ItemGroup>
{refs}  </ItemGroup>
</Project>
""")
    return d / "TakTests.csproj"


def framework(root: Path) -> str:
    for p in sorted((root / "src").rglob("*.csproj")) if (root / "src").is_dir() else []:
        if m := re.search(r"<TargetFrameworks?>\s*([\w.]+)", p.read_text()):
            return m.group(1)
    return "net8.0"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tests", default="tests")
    ap.add_argument("--only", default="")
    ap.add_argument("--files", default="")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    root = Path.cwd()
    want = {x.strip() for x in a.files.split(",") if x.strip()}
    files = sorted(p.relative_to(root).as_posix() for p in (root / a.tests).rglob("*.cs")) if (root / a.tests).is_dir() else []
    # a file the unit does not own still compiles with it (it may hold helpers); --files only narrows the report
    broken: dict[str, str] = {}
    tf = framework(root)
    keep = list(files)
    out = None
    for _ in range(3):
        proj = project(root, keep, tf)
        b = subprocess.run(["dotnet", "build", str(proj), "-nologo", "-v", "q", "-clp:NoSummary", "--tl:off",
                            "-o", str(root / ".tak-test" / "bin")], capture_output=True, text=True, check=False)
        if b.returncode == 0:
            out = root / ".tak-test" / "bin" / "TakTests.dll"
            break
        errs = [(Path(m.group("file")).resolve(), m.group(0).strip()) for m in ERR.finditer(b.stdout + b.stderr)]
        bad = {f for f in keep if any(p == (root / f).resolve() for p, _ in errs)}
        if not bad:                     # the program does not compile (or the build failed outside the tests)
            why = (b.stdout + b.stderr)[-6000:]
            broken.update({f: "the program does not build:\n" + why for f in keep})
            keep = []
            break
        for f in bad:
            broken[f] = "\n".join(t for p, t in errs if p == (root / f).resolve())[-6000:]
        keep = [f for f in keep if f not in bad]
    xml = ""
    rc = 0
    if out is not None and keep:
        cmd = ["dotnet", str(out), "--tests", a.tests, "--timeout", str(a.timeout)]
        if a.only:
            cmd += ["--only", a.only]
        if a.list:
            cmd.append("--list")
        r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, check=False)
        xml, rc = r.stdout, r.returncode
        sys.stderr.write(r.stderr)
    body = xml[xml.find("<testsuites>") + len("<testsuites>"):xml.rfind("</testsuites>")] if "<testsuites>" in xml else ""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<testsuites>"]
    for f, why in broken.items():
        if want and f not in want:
            continue
        lines.append(f'  <testcase name={quoteattr(f)} file={quoteattr(f)}><failure message="the test file does not '
                     f'compile">{escape(why)}</failure></testcase>')
        print(f"DID NOT COMPILE {f}\n{why}", file=sys.stderr)
    lines.append(body.strip("\n"))
    lines.append("</testsuites>")
    print("\n".join(x for x in lines if x))
    return 0 if a.list or (rc == 0 and not broken) else 1


if __name__ == "__main__":
    sys.exit(main())
