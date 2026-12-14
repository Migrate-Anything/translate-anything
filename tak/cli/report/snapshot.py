"""A snapshot of the words a run hands out: every brief its dispatch records name, REPORT.md, ANALYSIS.md and DEPS.md,
word for word.

A change that only moves code must not change one byte of what an agent or a person reads. A test that looks for a
sentence in a brief does not see a block that fell out, moved or was said twice; a snapshot does. `take` writes:

  <out>/REPORT.md                          the report, as `tak report` writes it (on the copy; no step of its own)
  <out>/<top|module>/<phase>/<unit>.md      each brief, as `tak brief` prints it (tak/phases/table.py `shown`)
  <out>/ANALYSIS.md                        the analysis, made again (tak/phases/analyze/analysismd.py `render`), when the
                                           run has one
  <out>/<top|module>/DEPS.md               each workspace's dependency decisions, made again from its lock (as
                                           `tak deps` freezes them: tak/phases/deps/depsmd.py), when it has a lock

Each (phase, unit) comes from the run's own dispatch records, of the top workspace and of each module's, so no
phase, role, language or repo is named here. The run's own paths become fixed words (`<ws>`, `<source>`, `<kit>`,
`<profiles>`), so two copies of a run, or two kits, give the same bytes. In REPORT.md, what the clock or the machine
makes also becomes a fixed word (`report_masks`). A brief or a report that cannot be built is written as
`ERROR: <kind>: <message>`: an old run can name a phase the kit has dropped, and two kits must then fail alike.

Building a brief writes files (its hints, its scratch folder, the book of brief sizes): take a snapshot of a copy
of a run, never of the run itself. The report is taken first: `tak brief`
books each brief's size, and the report counts them. ANALYSIS.md and DEPS.md are made again, not read from the
copy: the two copies of a comparison hold the same files, written by the run's own kit.

Not covered: text the masks hide (times, hours, the line counter's version and counts); the error words of
`tak verify`; the JSON of `tak next`.
"""

from __future__ import annotations

import re
from pathlib import Path

from tak.cli.report import runlog
from tak.cli.report.reportmd import write_report
from tak.core.util import PLUGIN_ROOT, slug
from tak.phases.analyze import analysismd
from tak.phases.deps import depsmd
from tak.phases.table import shown
from tak.profiles import folder
from tak.run import dispatched, env, runcopy
from tak.run.ws import Workspace
from tak.source import analyze, deps

TOP = "top"         # the folder of the top workspace's briefs (a module's folder is the module's name)


def fixed(text: str, paths: dict[str, str]) -> str:
    """`text` with each path of `paths` (path -> word) written as its word, the longest path first: a folder inside
    another keeps its own word."""
    for p, word in sorted(paths.items(), key=lambda kv: -len(kv[0])):
        if p:
            text = text.replace(p, word)
    return text


def run_paths(ws, extra: dict[str, str] | None = None) -> dict[str, str]:
    """The paths of a run that differ from one copy, or one kit, to the next."""
    root = ws.top.root
    out = {str(root): "<ws>", str(ws.top.source): "<source>", str(PLUGIN_ROOT): "<kit>"}
    # the profiles read: the run's own copy (under <ws>, left as it is, so a brief that names the kit's folder
    # instead shows), else a folder outside the run (TAK_PROFILES_DIR); the kit's, while the run's copy is read
    dirs = [(folder.profiles_dir(), "<profiles>")]
    dirs += [(folder.kit_profiles_dir(), "<kit-profiles>")] if folder.reads_copy() else []
    for d, word in dirs:
        if root not in Path(d).parents and Path(d) != root:
            out[str(d)] = word
    return {**out, **(extra or {})}


# REPORT.md only: what the clock or the machine writes. A brief needs none of these: it holds no time and no count of
# the machine's tools, and a mask there would hide a real change
REPORT_MASKS = [
    (re.compile(r"^- Generated: .*$", re.MULTILINE), "- Generated: <t>"),              # when the report was written
    (re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?"), "<t>"),            # an interruption's or a death's time
    (re.compile(r"\d{4}-\d\d-\d\dT\d{6}(-\d+)?"), "<t>"),        # a dispatch label's (a folder of strays is named so)
    # hours: a fake run's are seconds of the test machine; a copy of a run not done counts its hours to now
    (re.compile(r"\b\d+(\.\d+)? h\b"), "<n> h"),
    # a module's hours, in its row of the Modules table: a bare number there (0.0, or 0.01 on a busy test machine)
    (re.compile(r"^(\| `[^`|\n]+` \| [^|\n]* \| [^|\n]* \| [^|\n]* \| )\d+(?:\.\d+)?( \| [^|\n]* \| \d+ \(\d+\) \|)$",
                re.MULTILINE), r"\1<n>\2"),
    (re.compile(r"^(\| Wall time per phase \| ).*$", re.MULTILINE), r"\1<hours> |"),      # which phases took a second or more
    (re.compile(r"^(\| Lines of code \(source → target\) \| ).*$", re.MULTILINE), r"\1<loc> |"),     # the line counter's
    # version, or "missing", and its counts: a tool of the machine
]


def report_masks(text: str) -> str:
    for rx, word in REPORT_MASKS:
        text = rx.sub(word, text)
    return text


def pairs_of(top) -> list[tuple]:
    """(workspace, phase, unit) of every unit the run's dispatch records name, the top workspace's first, then each
    module's; each once, in order of phase and unit."""
    out = []
    for w in top.whole_run():
        seen = sorted({(r["phase"], u) for r in dispatched.all_dispatches(w) for u in r.get("units") or []})
        out += [(w, p, u) for p, u in seen]
    return out


def _error(e: BaseException) -> str:
    return f"ERROR: {type(e).__name__}: {e}\n"


def take(root: Path | str, out: Path, extra: dict[str, str] | None = None, report: bool = True,
         units: list[tuple[str, str]] | None = None) -> list[Path]:
    """The snapshot of the run at `root` (a copy: building a brief writes files), written under `out`; the files
    written. `extra`: more paths to write as fixed words (path -> word). `units`: these (phase, unit) of the top
    workspace instead of those of the dispatch records (a fake run made without dispatching). As every `tak`
    command, it reads the run's own copy of the profiles, and puts the run's book of installed tools on the
    environment."""
    out = Path(out)
    files = []

    def put(rel: str, text: str) -> None:
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        files.append(p)
    with runcopy.active(str(root)):
        top = Workspace(Path(root))
        paths = run_paths(top, extra)
        env.apply(top)
        if report:
            try:
                text = report_masks(fixed(write_report(top, runlog.build(top)), paths))
            except Exception as e:  # noqa: BLE001  (a report that cannot be built is part of the snapshot)
                text = fixed(_error(e), paths)
            put("REPORT.md", text)
        names: set[str] = set()
        for w, phase, uid in pairs_of(top) if units is None else [(top, p, u) for p, u in units]:
            env.apply(w)
            try:
                text = fixed(shown(w, phase, uid), paths)
            except Exception as e:  # noqa: BLE001  (a brief that cannot be built is part of the snapshot)
                text = fixed(_error(e), paths)
            rel = f"{w.module or TOP}/{slug(phase)}/{slug(uid)}"
            n = 1
            while rel + (f".{n}" if n > 1 else "") in names:       # two units whose names slug alike
                n += 1
            rel += f".{n}" if n > 1 else ""
            names.add(rel)
            put(rel + ".md", text)
        if analyze.base.md_path(top).is_file():
            try:
                text = fixed(analysismd.render(top).read_text(), paths)
            except Exception as e:  # noqa: BLE001  (an analysis that cannot be made is part of the snapshot)
                text = fixed(_error(e), paths)
            put("ANALYSIS.md", text)
        for w in top.whole_run():
            try:
                lock = deps.load_lock(w)
                text = None if lock is None else fixed(depsmd.render(w, lock, draft=False), paths)
            except Exception as e:  # noqa: BLE001  (a DEPS.md that cannot be made is part of the snapshot)
                text = fixed(_error(e), paths)
            if text is not None:
                put(f"{w.module or TOP}/DEPS.md", text)
    return files
