"""The c-abi card's reader of llvm-dwarfdump's text (profiles/boundaries/c-abi/dwarf.py), on dumps kept in
tests/fixtures/dwarf/, so it is checked where cc and llvm-dwarfdump are missing too (test_layout.py and
test_c_probe.py run the real tools). The dumps: tests/fixtures/dwarf/types.c built with `cc -g -c` (its header
types.h), and the card's probe.c, the build folder written as /build."""
from __future__ import annotations

import json

from conftest import FIX

from tak.boundary import layout
from tak.profiles.cards import load_boundary
from tak.run.recipe import run_reader

D = FIX / "dwarf"


def card():
    return load_boundary("c-abi")


def test_the_probe_s_dump_gives_each_basic_type_s_alignment():
    got, why = run_reader(card().probe_reader.removeprefix("cmd:"), (D / "probe.layout").read_text())
    assert got is not None, why
    assert got["format"] == "elf64-x86-64"
    assert got["align"]["by_kind"]["pointer/8"] == 8 and got["align"]["by_kind"]["DW_ATE_float/8"] == 8
    assert got["align"]["by_kind"]["DW_ATE_complex_float/16"] == 8          # 16 bytes, aligned to 8


def test_a_dump_gives_the_types_fields_and_variables_c_code_reads():
    pr, _ = run_reader(card().probe_reader.removeprefix("cmd:"), (D / "probe.layout").read_text())
    g = layout.read(card(), (D / "types.layout").read_text(), pr, frozenset({"value"}))
    assert g["debug_info"] and g["aligned"] and g["format"] == "elf64-x86-64"
    by = {t["name"]: t for t in g["types"].values()}
    node = by["node"]
    assert (node["size"], node["align"], node["header"], node["line"]) == (32, 8, "/build/src/types.h", 1)
    assert [(f["name"], f["offset"]) for f in node["fields"]] == [
        ("kind", 0), ("next", 16), ("u", 24), ("u.i", 24), ("u.c", 24), ("tail", 32)]   # into the anonymous union
    assert node["trailing_array"] and node["fields"][-1]["trailing"]
    assert {w["field"]: w["why"] for w in node["warnings"]}["value"] == "a name the target cannot use even quoted"
    assert by["color"]["enumerators"] == {"RED": 1, "BLUE": 4}
    flags = by["flags"]
    assert [f["name"] for f in flags["fields"]] == ["type"]
    assert any(w["field"] == "a" and w["why"].startswith("bitfield") for w in flags["warnings"])
    assert g["vars"] == {"root_node": "node"}
    assert ("/build/src/types.h", 1, "struct") in g["types"]               # keyed as the scan joins objects


def test_no_probe_no_alignment_and_a_failed_reader_reads_nothing():
    g = layout.read(card(), (D / "types.layout").read_text())
    assert not g["aligned"] and "align" not in {t["name"]: t for t in g["types"].values()}["color"]
    import dataclasses
    bad = dataclasses.replace(card(), layout_reader="cmd:false")
    g = layout.read(bad, "x")
    assert g["types"] == {} and not g["debug_info"] and "failed" in g["error"]


def test_an_object_s_sources_are_its_compile_unit_s_files_under_the_copy_s_root(tmp_path):
    (tmp_path / "src").mkdir()
    for f in ("types.c", "types.h"):
        (tmp_path / "src" / f).write_text("")
    text = (D / "types.sources").read_text().replace("/build", str(tmp_path))
    got, why = run_reader(card().object_info_reader.removeprefix("cmd:"), text, cwd=tmp_path)
    assert got == {"source": "src/types.c", "files": ["src/types.c", "src/types.h"]}, why
    assert json.loads(json.dumps(got)) == got
