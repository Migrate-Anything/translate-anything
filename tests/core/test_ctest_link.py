"""The C and C++ test runner says whose file a failed link is in, in the compiler's own shape: the profile's
`diag_regex`, which reads the build's errors, then reads the test command's too (a linker names an object file,
not the file it was compiled from)."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import tomllib

T = Path(__file__).resolve().parents[2] / "profiles" / "targets"
CASES = {
    "c": ("cc", "c11", ".c", {
        "src/app/run.c": "int missing_thing(int);\nint run(int x) { return missing_thing(x); }\n",
        "src/app/twice.c": "int twice(int x) { return 2 * x; }\n",
        "src/app/again.c": "int twice(int x) { return x + x; }\n",
        "tests/test_a.c": "int twice(int);\nvoid test_ok(void) { twice(1); }\n"}),
    "cpp": ("c++", "c++17", ".cpp", {
        "src/app/run.cpp": "namespace deps { int missing_thing(int); }\nint run(int x) { return deps::missing_thing(x); }\n",
        "src/app/twice.cpp": "int twice(int x) { return 2 * x; }\n",
        "src/app/again.cpp": "int twice(int x) { return x + x; }\n",
        "tests/test_a.cpp": "int twice(int);\nvoid test_ok() { twice(1); }\n"}),
}


@pytest.mark.parametrize("lang", sorted(CASES))
def test_a_failed_link_names_the_files_of_the_objects_the_linker_names(tmp_path, lang):
    cc, std, ext, files = CASES[lang]
    if not shutil.which(cc) or not shutil.which("nm"):
        pytest.skip(f"no {cc}")
    for f, text in files.items():
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text(text)
    r = subprocess.run(["python3", str(T / lang / "runner" / "tak_ctest.py"), "--cc", cc, "--std", std, "--exts", ext,
                        "--tests", "tests"], cwd=tmp_path, capture_output=True, text=True, check=False)
    assert r.returncode == 1 and "DID NOT BUILD tests/test_a" + ext in r.stderr
    rx = re.compile(tomllib.loads((T / lang / "target.toml").read_text())["target"]["diag_regex"], re.MULTILINE)
    got = {m["file"]: m["text"] for m in rx.finditer(r.stderr)}
    assert "missing_thing" in got[f"src/app/run{ext}"]                  # a call to a function no file defines
    assert {f"src/app/twice{ext}", f"src/app/again{ext}"} & set(got)    # a function two files define
    assert f"tests/test_a{ext}" not in got                              # the test's own file is not named
    assert {m["file"] for m in rx.finditer(r.stdout)} == set(got)       # the report tak reads holds the same lines
