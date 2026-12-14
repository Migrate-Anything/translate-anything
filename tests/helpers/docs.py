"""CodeWiki's docs of a small repo, written by code: what a run needs of them and no more (tak/driver/docs.py
`finished`, tak/source/tree.py). CodeWiki itself needs a model; a test that must cost nothing writes the three files
a run reads: the module tree, the overview page, and one dependency graph."""
from __future__ import annotations

from pathlib import Path

from tak.core.util import write_json


def component(f: str) -> str:
    """The one component of a code file: `<file>::<its name without the ending>`."""
    return f"{f}::{Path(f).name.split('.')[0]}"


def write_docs(folder: Path, modules: dict[str, list[str]], title: str = "the repo") -> None:
    """One leaf module for each name, holding its code files, each file one component. The graph gives a component
    its file and no kind (`component_type`), as the docs of tiny-c and tiny-py: the code review then reads whole
    files. Every code file must be in a module: a file of no module is the root's own code, and the root's plan
    must then give it a unit (tak/phases/build/plancheck.py)."""
    folder.mkdir(parents=True, exist_ok=True)
    write_json(folder / "module_tree.json",
               {name: {"path": str(Path(files[0]).parent), "components": [component(f) for f in files],
                       "children": {}} for name, files in modules.items()})
    write_json(folder / "temp" / "dependency_graphs" / "graph.json",
               {component(f): {"relative_path": f, "source_code": f"the code of {f}", "depends_on": []}
                for files in modules.values() for f in files})
    (folder / "overview.md").write_text(f"# {title}\n\nA small calculator.\n")
    for name in modules:
        (folder / f"{name}.md").write_text(f"# {name}\n\nOne part of the calculator.\n")
