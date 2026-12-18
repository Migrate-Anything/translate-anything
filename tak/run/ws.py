"""Workspace layout, state.json, receipts and dispatch attempts.

<out>/
  target/                      migrated repo (git)
  .tak/state.json              phase machine state (driver is the only writer)
  .tak/analyze/                 source facts, every file's role, test strategies, ANALYSIS.md (see tak/source/analyze/)
  .tak/source_docs/            CodeWiki output for the source repo
  .tak/plan/                   ROOT.md|json, <node>.md, <node>.json (sidecar), contracts/<node>.md
  .tak/owners/<unit>.json      extra files a unit registered after planning
  .tak/receipts/<phase>/<id>.json   mechanical proof a unit is done (written by `tak verify`)
  .tak/attempts/<phase>/<id>        tries: the agent really returned (retry accounting)
  .tak/interrupts/<phase>/<id>      runs cut short (killed, stuck, session limit, crash); not tries
  .tak/dispatch/<phase>/<label>.json   one record per workflow sent out (see tak/driver/dispatch.py)
  .tak/deps/                   third-party dependency decisions, lock, DEPS.md (see tak/source/deps.py)
  .tak/materials/              README, docs and other non-code files: verdicts, rewrite groups, reviews (see tak/source/materials.py)
  .tak/acceptance/             acceptance tests: features, cases, recorded outputs (see tak/testing/acceptance/)
  .tak/rules/SPEC.md           the run's own spec (`tak init --spec`), read after the language rules
  .tak/rules/DELIVER.toml      the run's delivery contract (`tak init --deliver`; see tak/testing/deliver/)
  .tak/deliver/                the delivery's records; the delivered repo itself is <out>/delivered/
  .tak/secrets.env             keys for live acceptance cases (human-filled; never printed or committed)
  .tak/warnings.jsonl          what the run took although a check failed, measures that did not run, and the advice of
                               lint checks left at submit (tak/run/trust.py)
  .tak/hints/<phase>/<id>.json the kit's hints (rules, drafts) a unit's brief offers; hints/ignored.jsonl: the ones
                               agents set aside, with why (tak/run/hints.py)
  .tak/runlog/kit.jsonl        the kit's version at the run's start and at each resume (tak/driver/journal.py)
  .tak/runlog/stopped.jsonl    each time a job that held the run was run again: since when the run stood still
                               (tak/driver/job.py `run`, tak/driver/journal.py `stopped_spans`)
  .tak/runlog/locks.jsonl      each wait for a workspace lock and each hold of it, a second or longer (Workspace.lock;
                               `<name>.place`: one of the places of that lock, Workspace.place)
  .tak/tests/ .tak/difftest/ .tak/wf/ .tak/logs/
  .tak/modules/<id>/           a repo split into modules (.tak/analyze/modules.json): each module's own state.json,
                               receipts, dispatch, docs, deps, plan, tests... (the same layout, see ModuleWorkspace);
                               the config, the analysis, the target repo and the run log stay shared at the top

The run's config (its defaults and the checks of `--set`) is tak/run/config.py, a workspace's locks are
tak/core/locks.py (a class Workspace inherits), the machine's list of runs is tak/run/registry.py and the run's
clock (`now`) is tak/core/util.py.

The workspace asks nothing of a package above it: the module tree is tak/source/moduletree.py, the paths where the
target's forbidden patterns are allowed are tak/boundary/design.py `forbidden_allowed_in`, the dispatch that sent a
unit is read from tak/run/dispatched.py. (tests/test_import_shape.py holds the layers, and counts the imports of the
kit that still go up one.)
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import ClassVar

from tak.core.checks import named, take_advice
from tak.core.locks import Locks
from tak.core.util import (
    NotJson,
    TakError,
    merge,
    now,
    read_json,
    slug,
    write_json,
)
from tak.profiles.pairs import (
    Profile,
    lang_folders,
    load_profile,
    pending_profile,
)
from tak.run import recipe
from tak.run.config import DEFAULT_CONFIG, SIZE_UNCOUNTED, size_by_lines
from tak.run.dispatched import unit_model
from tak.run.modulesjson import BINARY, NO_EXT, modules

_NOTED: set[tuple] = set()      # the profile notes this process has written to a run's warnings (profile_hints)

# One module (a small repo): analyze -> docs ... testfix -> materials -> deliver -> report -> done.
# A repo split into modules: analyze -> modules (each module: docs ... testfix -> integrate) -> wire -> materials ...
# (deliver does something only when the run has a delivery contract: tak/testing/deliver/)
PHASES = ["analyze", "gen", "docs", "deps", "plan", "scaffold", "implement", "tests", "testfix", "integrate", "resplit",
          "modules", "wire", "materials", "deliver", "report", "done"]


class Workspace(Locks):
    module: str | None = None           # a ModuleWorkspace's module id
    dry: ClassVar[bool] = False         # `tak lint` of a fast check: no receipt, no lint line (its other files: tak/phases/table.py lint)


    def __init__(self, root: Path):
        self.root = root.resolve()
        self.tak = self.root / ".tak"
        self.target = self.root / "target"
        self._state = None

    @property
    def top(self) -> Workspace:
        return self

    def current(self) -> Workspace:
        """Where the work is now: the module being migrated while the phase is `modules`, else this workspace."""
        mid = self.state.get("module")
        return ModuleWorkspace(self, mid) if self.state["phase"] == "modules" and mid else self

    def tag(self, name: str) -> str:
        """A git tag of the target repo (test rounds; per module in a repo split into modules)."""
        return f"tak/{name}"

    @property
    def after_testfix(self) -> str:
        return "materials"

    # ---------- discovery ----------
    @classmethod
    def locate(cls, explicit: str | None = None) -> Workspace:
        cand = explicit or os.environ.get("TAK_WS")
        if cand:
            ws = cls(Path(cand))
            if not (ws.tak / "state.json").exists():
                raise TakError(f"not a tak workspace (no .tak/state.json): {ws.root}")
            return ws
        p = Path.cwd().resolve()
        for d in [p, *p.parents]:
            if (d / ".tak" / "state.json").exists():
                return cls(d)
        raise TakError("no tak workspace found; pass --ws <dir> or run `tak init`")

    # ---------- state ----------
    @property
    def state_path(self) -> Path:
        return self.tak / "state.json"

    @property
    def state(self) -> dict:
        if self._state is None:
            self._state = read_json(self.state_path)
        return self._state

    def save(self) -> None:
        with self.lock("state"):
            write_json(self.state_path, self.state)

    def reload(self) -> None:
        """Read state.json from the disk again at the next `state`: another process may have written it."""
        self._state = None

    def note(self, msg: str, level: str = "info", once: bool = False, save: bool = True) -> None:
        """A line in this workspace's `notes`; `once`: not when a note says the same already. `save=False`: the
        caller changes more of the state and saves it itself."""
        notes = self.state.setdefault("notes", [])
        if once and any(n.get("msg") == msg for n in notes):
            return
        notes.append({"at": now(), "level": level, "msg": msg})
        if save:
            self.save()

    # ---------- the workspaces of the run ----------
    def module_spaces(self) -> list[ModuleWorkspace]:
        """The module workspaces under the top's .tak/modules/, by name: the folders that have a state.json. A folder
        with none is no module of the run (`ModuleWorkspace.create` writes the state as it makes the folder; reading
        such a folder's state would stop the step with "missing file")."""
        top = self.top
        d = top.tak / "modules"
        if not d.is_dir():
            return []
        return [ModuleWorkspace(top, p.name) for p in sorted(d.iterdir()) if p.is_dir() and (p / "state.json").exists()]

    def whole_run(self) -> list[Workspace]:
        """The top, then every module workspace (`module_spaces`): they share the target and the scratch folder."""
        return [self.top, *self.top.module_spaces()]

    def both(self) -> list[Workspace]:
        """This workspace, then the top when this is a module: a unit of the whole repo (a recipe written again,
        tak/phases/analyze/step_recipes.py) is sent out on the top while a module is the one at work."""
        return [self, self.top] if self.module else [self]

    @property
    def modules_done(self) -> list[str]:
        """The modules migrated to their end, in the order they ended (the top's state)."""
        return self.top.state.get("modules_done", [])

    def done_spaces(self) -> list[ModuleWorkspace]:
        """The workspaces of `modules_done`, in that order."""
        return [ModuleWorkspace(self.top, m) for m in self.modules_done]

    @property
    def config(self) -> dict:
        return merge(DEFAULT_CONFIG, self.state.get("config", {}))

    def auto_size(self) -> int | None:
        """What `auto` stands for in config leaf_token_budget and leaf_min_tokens: a size in tokens of code picked
        from the project's lines of code (tak/run/config.py SIZE_STEPS), so that a project ten times larger is not
        cut into ten times the pieces. None while nobody counted the lines (no line counter on the machine).
        The lines are those of the top's state `loc` (code lines, no comments). They are counted when the run begins
        and again once the analysis says which files are the project's, so the size is kept in the state the first
        time it is asked for (`auto_size`): the docs' tree, the plans and the review then all cut by one number."""
        st = self.top.state
        if not st.get("auto_size"):
            lines = ((st.get("loc") or {}).get("source") or {}).get("code")
            if not lines:
                return None
            st["auto_size"] = size_by_lines(lines)
            self.top.save()
        return st["auto_size"]

    @property
    def unit_budget(self) -> int:
        """Tokens of source code one unit may be (config leaf_token_budget): what a planner is told to cut a leaf
        by, the size of a review batch, the size from which CodeWiki may cut a module again. A unit costs about the
        same whatever its size (each agent first reads the run's shared files), so the default, `auto`, lets the
        budget grow with the project (auto_size); with no lines counted it is SIZE_UNCOUNTED."""
        v = self.config["leaf_token_budget"]
        return int(v) if v != "auto" else self.auto_size() or SIZE_UNCOUNTED

    @property
    def source(self) -> Path:
        return Path(self.state["source"])

    @property
    def langs(self) -> tuple[str, str]:
        """(source language, target language)."""
        return self.state["source_lang"], self.state["target_lang"]

    @property
    def spec_path(self) -> Path:
        return self.tak / "rules" / "SPEC.md"

    @property
    def drafts(self) -> Path:
        """Where the run drafts language profiles the kit lacks (tak/phases/analyze/drafts.py)."""
        return self.top.tak / "rules"

    @property
    def profile(self) -> Profile:
        """The run's languages, with each side's commands from its recipe (tak/run/recipe.py) when the recipe is
        frozen: every command tak runs is the recipe's, the profile only drafts it."""
        return recipe.overlay(self, self.profile_hints)

    @property
    def profile_hints(self) -> Profile:
        """The run's languages as the kit's profiles say (hints); the code to migrate in more source languages adds
        theirs (a mixed module). A language the kit has no profile for loads with none: its name, and the endings
        of its files the analysis gives it; the main one is drafted in
        the run when it can be (tak/phases/analyze/drafts.py). What the loader left out of a profile is a line of the
        run's warnings."""
        spec = self.spec_path
        src, tgt = self.langs
        force = (self.config.get("rules") or {}).get("draft") == "force"
        if force and not self.top.is_done("analyze", f"profile.{src}"):
            return pending_profile(src, tgt, self.drafts, spec=spec if spec.exists() else None)
        prof = load_profile(src, tgt, spec=spec if spec.exists() else None, also=self.code_langs(),
                            drafts=self.drafts, prefer_draft=force,
                            endings=modules(self.top).get("lang_endings") or {})
        if prof.notes and (key := (str(self.top.root), tuple(prof.notes))) not in _NOTED:
            _NOTED.add(key)
            # not at the top: tak.run.trust imports this file
            from tak.run import trust
            trust.record(self.top, "analyze", "profile", prof.notes,
                         next="each field named is read as empty (a hint the run goes without)",
                         kind="analyze.profile_fields_unread")
        return prof

    def code_langs(self) -> list[str]:
        """The source languages of this workspace's code to migrate besides the run's own (from the analysis), each
        loaded with its profile and bridge when the kit has them, else with none."""
        folders = lang_folders(self.drafts)
        main = next((lang for lang, d in folders.items() if d == self.langs[0]), self.langs[0])
        mods = modules(self.top).get("modules", [])
        ms = [m for m in mods if m["id"] == self.module] if self.module else mods if len(mods) == 1 else []
        return sorted({folders.get(lang, lang) for m in ms for lang in m.get("langs", [])
                       if lang != main and lang not in (NO_EXT, BINARY) and not lang.startswith(".")})

    def set_phase(self, phase: str) -> None:
        assert phase in PHASES, phase
        st = self.state
        if st["phase"] != phase:
            st.setdefault("history", []).append({"phase": phase, "at": now()})
            st["phase"] = phase
            self.save()

    # ---------- paths ----------
    @property
    def source_docs(self) -> Path:
        return self.tak / "source_docs"

    @property
    def plan_dir(self) -> Path:
        return self.tak / "plan"

    @property
    def contracts_dir(self) -> Path:
        return self.plan_dir / "contracts"

    def plan_md(self, node: str) -> Path:
        return self.plan_dir / f"{slug(node)}.md"

    def plan_json(self, node: str) -> Path:
        return self.plan_dir / f"{slug(node)}.json"

    def contract_md(self, node: str) -> Path:
        return self.contracts_dir / f"{slug(node)}.md"

    # ---------- receipts / attempts ----------
    def receipt_path(self, phase: str, uid: str) -> Path:
        return self.tak / "receipts" / phase / f"{slug(uid)}.json"

    def receipt(self, phase: str, uid: str) -> dict | None:
        p = self.receipt_path(phase, uid)
        return read_json(p, default=None)

    def receipts(self, phase: str) -> list[dict]:
        """Every receipt of a phase, in the order its folder lists them (`tak status` counts them in that order)."""
        d = self.tak / "receipts" / phase
        return [read_json(p) for p in d.glob("*.json")] if d.exists() else []

    def receipt_phases(self) -> list[str]:
        """The phases that have receipts, by name."""
        d = self.tak / "receipts"
        return [p.name for p in sorted(d.iterdir()) if p.is_dir()] if d.exists() else []

    def said_path(self, phase: str, uid: str) -> Path:
        """What the unit's agent handed in with `tak say` in its try now (tak/driver/dispatch.py `say`)."""
        return self.tak / "said" / phase / f"{slug(uid)}.json"

    def is_done(self, phase: str, uid: str) -> bool:
        r = self.receipt(phase, uid)
        return bool(r and r.get("ok"))

    def fail_receipt(self, phase: str, uid: str, msg: str) -> None:
        """A check after the unit's own found a fault in its work: its receipt fails with `msg` among its errors (one
        is written when it has none), so the phase sends it again within its tries."""
        rc = self.receipt(phase, uid) or {"phase": phase, "unit": uid}
        if msg in (rc.get("errors") or []) and not rc.get("ok"):
            return
        write_json(self.receipt_path(phase, uid),
                   {**rc, "ok": False, "state": "failed", "errors": [*(rc.get("errors") or []), msg]})

    def receipt_state(self, phase: str, uid: str) -> str | None:
        """ok | failed (a try that did not pass, tries may be left) | warned (taken after the tries with what its
        check still says: ok is true) | unreadable (the next step cannot read it after the tries: ok is false);
        None: no receipt. tak/run/trust.py settles a unit out of tries into warned or unreadable."""
        r = self.receipt(phase, uid)
        if r is None:
            return None
        st = r.get("state")
        if st is None or (st in ("ok", "warned")) != bool(r.get("ok")):    # an old receipt, or one rewritten by hand
            return "ok" if r.get("ok") else "failed"
        return st

    def write_receipt(self, phase: str, uid: str, ok: bool, details: dict, advice: bool = True) -> dict:
        """The receipt of a unit's check. `ok` is the caller's word on its errors; a `lint` check never puts one there
        (tak/core/checks.py): what they found is the receipt's `lint`, and one line of the warnings book. A helper's
        receipt written in the middle of a unit's check (`advice=False`: the difftest build) leaves the advice found
        so far to the unit's own receipt."""
        # not at the top: tak.run.trust imports this file
        from tak.run import trust
        rec = {"phase": phase, "unit": uid, "ok": ok, "state": "ok" if ok else "failed", "at": now(),
               **unit_model(self, phase, uid), **details}
        if got := named(details.get("errors")):     # the errors of named checks (tak/core/checks.py)
            rec["checks"] = got
        if advice and (advice := take_advice()):    # what the lint checks found: never errors
            rec["lint"] = advice
        if self.dry:
            return rec
        write_json(self.receipt_path(phase, uid), rec)
        trust.lints(self, phase, uid, advice or [])
        return rec

    def read_answer(self, phase: str, uid: str, path: Path) -> tuple[object, dict | None]:
        """(the JSON of an agent's answer file, None), or (None, the failed receipt) when the file is not there or
        is no JSON."""
        if not path.exists():
            return None, self.write_receipt(phase, uid, False, {"errors": [f"write your answer to {path}"]})
        try:
            return read_json(path), None
        except NotJson as e:
            return None, self.write_receipt(phase, uid, False, {"errors": [str(e)]})

    def _count(self, kind: str, phase: str, uid: str) -> int:
        p = self.tak / kind / phase / slug(uid)
        return int(p.read_text()) if p.exists() else 0

    def _bump(self, kind: str, phase: str, uid: str) -> int:
        p = self.tak / kind / phase / slug(uid)
        p.parent.mkdir(parents=True, exist_ok=True)
        n = self._count(kind, phase, uid) + 1
        p.write_text(str(n))
        return n

    def reset_tries(self, phase: str, uid: str) -> None:
        for kind in ("attempts", "interrupts"):
            (self.tak / kind / phase / slug(uid)).unlink(missing_ok=True)

    def attempts(self, phase: str, uid: str) -> int:
        return self._count("attempts", phase, uid)

    def bump_attempt(self, phase: str, uid: str) -> int:
        return self._bump("attempts", phase, uid)

    def interrupts(self, phase: str, uid: str) -> int:
        return self._count("interrupts", phase, uid)

    def bump_interrupt(self, phase: str, uid: str) -> int:
        return self._bump("interrupts", phase, uid)

    def tries(self, phase: str, uid: str) -> int:
        """Every time the unit was sent: the tries that returned and the runs cut short."""
        return self.attempts(phase, uid) + self.interrupts(phase, uid)

    def retries(self) -> int:
        """The tries past the first of every unit of every phase (an empty count file is no try)."""
        d = self.tak / "attempts"
        return sum(max(0, int(p.read_text() or 0) - 1) for p in d.glob("*/*")) if d.exists() else 0

    def is_failed(self, phase: str, uid: str) -> bool:
        cfg = self.config
        return not self.is_done(phase, uid) and (self.attempts(phase, uid) >= cfg["max_attempts"]
                                                 or self.interrupts(phase, uid) >= cfg["max_interrupts"])


class ModuleWorkspace(Workspace):
    """One module of a repo split into modules: its own state and records under .tak/modules/<id>/, with the
    top workspace's config, source, analysis and target repo. `tak` commands reach it through Workspace.current()."""

    def __init__(self, top: Workspace, module: str):
        self._top = top
        self.module = module
        self.root = top.root
        self.tak = top.tak / "modules" / module
        self.target = top.target
        self._state = None

    @property
    def top(self) -> Workspace:
        return self._top

    def current(self) -> Workspace:
        return self

    @property
    def config(self) -> dict:
        # acceptance cases are end-user use of the whole program: not per module
        return merge(self.top.config, {"acceptance": {"kind": "off"}})

    @property
    def spec_path(self) -> Path:
        return self.top.spec_path

    @property
    def source(self) -> Path:
        return self.top.source

    @property
    def langs(self) -> tuple[str, str]:
        return self.top.langs

    def tag(self, name: str) -> str:
        return f"tak/{self.module}/{name}"

    @property
    def after_testfix(self) -> str:
        return "integrate"

    def create(self) -> None:
        if self.state_path.exists():
            return
        st = self.top.state
        self.tak.mkdir(parents=True, exist_ok=True)
        write_json(self.state_path, {"version": 1, "module": self.module, "source": st["source"], "pair": st["pair"],
                                     **{k: st[k] for k in ("source_lang", "target_lang") if k in st},
                                     "phase": "docs", "created": now(), "config": {},
                                     "testfix": {"round": 0, "history": []}, "deps": {}})
