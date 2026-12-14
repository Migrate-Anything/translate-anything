"""The C side of a boundary asks the compiler instead of guessing (tak/boundary/probe.py, objsyms.py): the
alignment of a basic type in a struct and the platform's symbol prefix come from compiling the boundary's probe.c,
and every nm listing is read in one way (nm -P). Real cc, nm, ar and llvm-dwarfdump; no LLM."""

import dataclasses
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import profiles_at

from tak.boundary import exportlayer, layout, objsyms, probe
from tak.profiles.cards import load_boundary

pytestmark = pytest.mark.skipif(not all(shutil.which(t) for t in ("cc", "nm", "ar", "llvm-dwarfdump")),
                                reason="needs cc, nm, ar and llvm-dwarfdump")

COMPLEX = """struct cz { char c; double _Complex z; };
struct ld { char c; long double x; };
struct dd { char c; double d; long long q; };
struct pp { char c; void *p; void (*f)(void); };
enum e { E_A, E_B };
struct en { char c; enum e k; };
struct cz g_cz; struct ld g_ld; struct dd g_dd; struct pp g_pp; struct en g_en;
"""


def c_abi(**over):
    return dataclasses.replace(load_boundary("c-abi"), **over)


def compile_dump(tmp: Path, src: str, *flags: str) -> str:
    (tmp / "t.c").write_text(src)
    subprocess.run(["cc", "-g", *flags, "-c", "t.c", "-o", "t.o"], cwd=tmp, check=True)
    return subprocess.run(["llvm-dwarfdump", "--debug-info", "--show-children", str(tmp / "t.o")],
                          capture_output=True, text=True, check=True).stdout


def by_name(parsed: dict) -> dict:
    return {t["name"]: t for t in parsed["types"].values()}


def m32_works(tmp: Path) -> bool:
    (tmp / "m.c").write_text("int x;\n")
    return subprocess.run(["cc", "-m32", "-c", "m.c", "-o", "m.o"], cwd=tmp, capture_output=True,
                          check=False).returncode == 0


def test_the_probe_answers_this_machine(tmp_path):
    p = probe.run(c_abi(), tmp_path / "w")
    assert "error" not in p, p
    assert p["prefix"] == "" and p["format"].startswith("elf64")
    a = p["align"]
    assert a["by_name"]["double"] == 8 and a["by_name"]["long double"] == 16
    assert a["by_kind"]["DW_ATE_complex_float/16"] == 8            # 16 bytes, aligned to 8: "its size" was wrong
    assert a["by_kind"]["pointer/8"] == 8 and a["by_kind"]["enum/4"] == 4


def test_the_debug_flags_of_the_probe_are_the_cards(tmp_path):
    """tak holds no compiler flag: the card says what puts debug info in the probe's object. Another spelling of
    it works as well, and a card that gives none gets no alignment (and says which commands gave none)."""
    assert load_boundary("c-abi").debug_flags == "-g"
    p = probe.run(c_abi(debug_flags="-gdwarf-4 -DTAK_SEEN"), tmp_path / "a")
    assert "error" not in p and p["align"]["by_name"]["double"] == 8
    none = probe.run(c_abi(debug_flags=""), tmp_path / "b")
    assert "gave no alignment" in none["error"]
    assert probe._key(c_abi()) != probe._key(c_abi(debug_flags=""))             # another flag, another answer


def test_double_complex_is_aligned_to_8_not_called_packed(tmp_path):
    """Use compiler-reported complex-type alignment when checking struct layouts."""
    pr = probe.run(c_abi(), tmp_path / "w")
    t = by_name(layout.read(c_abi(), compile_dump(tmp_path, COMPLEX), pr))
    assert t["cz"]["align"] == 8 and not t["cz"].get("packed") and t["cz"]["size"] == 24
    assert t["ld"]["align"] == 16 and t["dd"]["align"] == 8 and t["pp"]["align"] == 8 and t["en"]["align"] == 4
    assert not any(w["type"] == "cz" for w in t["cz"]["warnings"])


def test_no_probe_no_alignment_no_guess(tmp_path):
    t = by_name(layout.read(c_abi(), compile_dump(tmp_path, COMPLEX)))
    assert all("align" not in x for x in t.values()) and not t["cz"].get("packed")


def test_another_machine_s_objects_get_no_alignment(tmp_path):
    """An old build with -m32 lays out otherwise than a 64-bit probe: its types get no `align`, rather than a
    wrong one."""
    if not m32_works(tmp_path):
        pytest.skip("cc -m32 does not work here")
    pr = probe.run(c_abi(), tmp_path / "w")
    g = layout.read(c_abi(), compile_dump(tmp_path, COMPLEX, "-m32"), pr)
    assert g["format"] == "elf32-i386" and not g["aligned"]
    assert all("align" not in x for x in by_name(g).values())


def test_a_probe_built_for_i386_says_double_is_aligned_to_4(tmp_path):
    """Respect i386 alignment of double and long long fields at byte offset 4."""
    if not m32_works(tmp_path):
        pytest.skip("cc -m32 does not work here")
    pr = probe.run(c_abi(snippet_compile="cc -m32 -c {file} {flags}"), tmp_path / "w")
    assert pr["format"] == "elf32-i386" and pr["align"]["by_name"]["double"] == 4
    t = by_name(layout.read(c_abi(), compile_dump(tmp_path, COMPLEX, "-m32"), pr))
    assert t["dd"]["align"] == 4 and not t["dd"].get("packed") and t["dd"]["size"] == 20   # c 0, d 4, q 12
    assert t["cz"]["align"] == 4 and t["ld"]["align"] == 4


def test_a_type_the_probe_does_not_know_gets_no_alignment_and_says_so(tmp_path):
    pr = probe.run(c_abi(), tmp_path / "w")
    pr = {**pr, "align": {"by_name": {k: v for k, v in pr["align"]["by_name"].items() if k != "double"},
                          "by_kind": {k: v for k, v in pr["align"]["by_kind"].items() if k != "DW_ATE_float/8"}}}
    t = by_name(layout.read(c_abi(), compile_dump(tmp_path, COMPLEX), pr))
    assert "align" not in t["dd"] and t["ld"]["align"] == 16
    assert any("probe has no answer for double" in w["why"] for w in t["dd"]["warnings"])


def test_a_probe_that_does_not_compile_says_why(tmp_path):
    pdir = tmp_path / "prof"
    pdir.mkdir()
    (pdir / "probe.c").write_text("this is not C;\n")
    pr = probe.run(c_abi(dir=pdir), tmp_path / "w")
    assert "failed" in pr["error"] and "probe.c" in pr["error"] and "align" not in pr


def test_nm_posix_lines_are_read_whole():
    names, bad = objsyms.parse(
        "lib.a[x.o]:\n"
        "_efree T 0 10\n"
        "tak_v_ushort B a 4\n"                       # nm -P does not pad the value
        "abort@GLIBC_2.2.5 U         \n"             # a symbol version: left out
        "malloc@@GLIBC_2.2.5 U\n"
        "INIReader::Get(std::string const&, std::string const&) const T 1f20 64\n"   # nm -C: a name with spaces
        "\n"
        "0000000000000000 T old_bsd_line\n"           # the BSD format: no name first
        "0000000000000000 T y\n"
        "                 U z\n")
    assert names == ["_efree", "tak_v_ushort", "abort", "malloc",
                     "INIReader::Get(std::string const&, std::string const&) const"]
    assert bad == ["0000000000000000 T old_bsd_line", "0000000000000000 T y", "                 U z"]


def test_a_leading_underscore_is_part_of_the_name(tmp_path):
    """Preserve symbol underscores when checking for missing exports."""
    (tmp_path / "a.c").write_text("int _efree(void) { return 0; }\nint __x(void) { return 1; }\n")
    subprocess.run(["cc", "-c", "a.c", "-o", "a.o"], cwd=tmp_path, check=True)
    subprocess.run(["ar", "rcs", "liba.a", "a.o"], cwd=tmp_path, check=True)
    names, err = exportlayer._export_check(c_abi(), tmp_path / "liba.a")
    assert names == {"_efree", "__x"} and err == ""


def test_the_platform_prefix_is_the_compiler_s_answer_taken_off_once(tmp_path):
    """A platform that puts `_` before every C name (Mach-O): the probe's tak_probe_symbol shows it, and a name
    `__x` of the code is `_x`, not `x`."""
    nm = "nm -g -P --defined-only {obj} | sed 's/^/_/'"
    b = c_abi(link_defined=nm)
    pr = probe.run(b, tmp_path / "w")
    assert pr["prefix"] == "_"
    (tmp_path / "a.c").write_text("int _x(void) { return 0; }\nint y(void) { return 1; }\n")
    subprocess.run(["cc", "-c", "a.c", "-o", "a.o"], cwd=tmp_path, check=True)
    assert objsyms.read(nm.format(obj=tmp_path / "a.o"), pr["prefix"])["names"] == {"_x", "y"}


def test_a_command_that_is_not_nm_posix_is_an_error_not_an_empty_list(tmp_path):
    (tmp_path / "a.c").write_text("int y(void) { return 1; }\n")
    subprocess.run(["cc", "-c", "a.c", "-o", "a.o"], cwd=tmp_path, check=True)
    r = objsyms.read(f"nm -g {tmp_path / 'a.o'}")
    assert r["ok"] and "nm -P" in r["error"]


def test_a_boundary_s_probe_must_be_a_file_of_its_folder(tmp_path):
    from tak.core.util import TakError
    from tak.profiles import cards
    d = tmp_path / "boundaries" / "x"
    d.mkdir(parents=True)
    (d / "boundary.toml").write_text('[boundary]\nprobe = "nope.c"\n')
    profiles_at(tmp_path)
    with pytest.raises(TakError, match="probe 'nope.c' is no file"):
        cards.load_boundary("x")
