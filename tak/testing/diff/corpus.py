"""A big input corpus for the differential test: the old program run on many inputs, with option sets and
byte variants; its answers recorded once, the new program compared with them in every test round.

The format of the corpus in .tak/difftest/config.json is SCHEMA below (`tak schema corpus`): the text for the agent
that writes it. For who changes this code:
- The byte variants are tak/testing/diff/variants.py; the stand-in and `normalize` are tak/testing/standin.py and
  tak/testing/normalize.py; what the runs reach (`fails`, `wrote`) is counted by tak/testing/diff/reach.py.
- What the old program answered is kept raw, by what was run (corpus/raw.jsonl, below `raw_path`): a later
  recording asks it only the runs it does not have (a new input, a new option set) and judges every run again, so a
  changed `normalize` or `compare` runs nothing; a run the time cap cut stays cut until the run or the cap changes;
  a change of the old side (difftest.side_key) empties the store.
- Silent runs are judged only for a source side written for the measure (tak/testing/diff/sourceside.py `glue`):
  such a program with a silent run goes back with the inputs, in the tries (`problems`), then a warning line
  (`tests.source_side_silent`) and REPORT. Not covered there: a source side that answers some of the requests of one
  input (188 lines of 192: tak does not know a request from a line); a program that hangs while its input stays
  open (tak closes it).
- Not covered: inputs over MAX_INPUT bytes; inputs a grammar would make (only the repo's own and their byte
  variants); the budget does not cover every combination of a big matrix; a fault only three values together show
  (params come in pairs); a param the agent does not declare; a file written outside the case's folder; a program
  whose output depends on time or place beyond `normalize`.
"""

from __future__ import annotations

import functools
import gzip
import json
import os
import shutil
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tak.boundary import publicapi
from tak.core import checks, logs, octets
from tak.core.util import (
    TakError,
    json_sha,
    now,
    read_json,
    rmtree,
    round_numbers,
    run,
    slug,
    write_json,
)
from tak.run import sandbox, trust
from tak.run.ws import Workspace
from tak.testing import answers, leftout, normalize, standin
from tak.testing.acceptance import base
from tak.testing.diff import difftest, sourceside, variants
from tak.testing.recheck import NO_ANSWER

# The format, as the agent that writes these files reads it: `tak schema <name>` prints this text (tak/testing/schemas.py).
# It names no file and no function of the kit. It is one of the words an agent reads: a change to it is measured
# first (the step run again 5 times, before and after). Notes for who changes the code are in the module docstring.
SCHEMA = r"""A big input corpus for the differential test: the old program run on many inputs, with option sets and
byte variants; its answers recorded once, the new program compared with them in every test round.

Hand-written cases cover a limited set of inputs. The corpus broadens that coverage using source behavior.
The old program is the measure for any language; what
inputs it reads and which options matter is the repo's own (the config declares them).

.tak/difftest/config.json (next to `programs`: `tak schema difftest`):
  "corpus": [{
     "id": "spec",                                 # a slug
     "program": "calc",                            # a key of `programs`
     "inputs": {"glob": "tests/**/*.txt"},         # files of the built source copy, or
               {"cmd": "tools/split tests/spec.txt"}
                                                   #   a command run in the built source copy that writes one file per
                                                   #   input into $TAK_CORPUS_OUT (e.g. examples cut out of a spec)
     "feed": "stdin",                              # or "file:<name>": the input is the file <name> in the case's folder
                                                   #   (write {file} in args where the program takes it)
     "args": [[], ["--smart"], ["-t", "xml"]],     # the option sets: each input runs with each of them
     "params": {"encoding": [[], ["--encoding", "cp1251"], ["--encoding", "nope"]],
                "output": [[], ["-o", "out.txt"]]},
                                                   # optional: each param's values, each an argument list ([]: not
                                                   #   given; a wrong value is welcome). tak runs an all-pairs set of
                                                   #   rows over the option sets and the params (every pair of values
                                                   #   of two of them is in some row); a row's params stand where an
                                                   #   option set has "{params}", else in front of it
     "expect_files": ["out.txt"],                  # optional: files a run writes in the case's folder, compared like
                                                   #   stdout (field `file:<path>`; a folder ends in `/`)
     "compare": ["stdout", "exit_code"], "normalize": [["0x[0-9a-f]+", "0xADDR", "<why>"]], "timeout": 10, "env": {},
     "variants": true,                             # byte variants of each input: default on; off only with
     "variants_off_reason": "..."                  #   this reason. Each input also runs with bytes put in
                                                   #   that are not valid UTF-8 (a lone continuation or lead
                                                   #   byte, an overlong form, a surrogate, a code point too
                                                   #   big, FE FF), with a NUL, with a BOM in front, cut in a
                                                   #   character, and empty; where a byte goes in is fixed
                                                   #   by a hash, the same every run
  }],
  "corpus_budget": {"runs": 20000, "seconds": 300},   # optional: at most this many runs, and this long, per round
  "corpus_none_reason": "..."                     # instead of `corpus`: why the program takes no inputs to vary
A program with `"api_dump": true` in `programs` is a driver of a library: it reads an input on stdin, builds it
through the public API and prints everything the API can read back (every reader function of every object, in walk
order, each as it returns: a driver that writes a value itself hides the library's answer). A library must have one, used by a corpus entry (or `api_dump_none_reason`): the program level may not show
what the API returns.

Pairwise parameter combinations exercise interactions that single-option cases can miss.
A param's values are yours; tak makes the pairs, so no pair is left to a choice.

Runs: every input x (as it is, and each byte variant; the empty input once per entry) x each option set (each row,
with params). Over the budget, a sample fixed by a hash, where each (entry, option set, variant) comes first, so it
is the same set in each round and covers each of them; rows that never ran inside the budget fail the
check (`combos` of expected.json). The old program runs each twice at `verify harness` (a run whose two answers differ
is flaky, one that cannot start is left out); a test round runs only the new program, in parallel.
A later recording asks the old program only the runs it does not have (a new input, a new option set) and judges
every run again, so a changed `normalize` or `compare` runs nothing; a run the time cap cut stays cut until the
run or the cap changes. An entry a
stand-in passes on a sample is weak (as a case), and so is one whose `normalize` rules erase the output of every run.
The answers: .tak/difftest/corpus/expected.json holds each run's hash, whole and per field (and its key in the
store, `rk`; the runs cut by time, `cut`); the whole normalized
answers are in corpus/<entry>/outputs.jsonl.gz, read back only for the runs that differ. expected.json also counts,
per program, the runs with an answer (`ran`) and those where the old code failed (`fails`: an exit code other than
0; a program it never fails on has its error side never compared: `tak schema reach`), the files the old code
wrote in the case's folder that the entry does not compare (`wrote`), and per entry how many runs wrote
each of its `expect_files` (`written`: one no run writes comes back, a wrong path), and the runs where a source
side written for the measure said nothing (`silent`, below).

Failures are grouped, not sent one by one: a group is (entry, option set,
the first compared field that differs, what changed: after the common start and end are cut off, bytes that are
not UTF-8 turned into U+FFFD, text lost, text added, bytes changed, text changed; for a file: not written, or written
where the old program wrote none).
"What changed" is only a draft that sorts runs; an agent reads the two whole outputs of each example (its log). Each
group is one failure (count, variants, the two shortest inputs saved as files, with the command that runs them).

Silent runs: a recorded run is silent when its input is not empty, the old side exits 0 and
every compared text is empty: a program that does nothing passes it, and a caller that waits for an answer there
gets none. For a program that is the old code itself, that is the old code's answer (a `--silent` flag, a checker
with nothing to say). For a source side written for the measure (a twin, a driver)
it most often means the input never reached the old code: discarded or misparsed requests can produce matching empty outputs on both sides.
Such a program with any silent run
fails the check, which names the inputs; `"silent_reason": {"<program>": "<why>"}` in config.json answers it.
"""

# Default corpus budget: maximum runs and elapsed seconds. Measured on one repo (cmark C -> Rust):
# 20,000 of 304,084 runs recorded in 23 s, a round in 17 s, and a 5,000-run sample already found all four byte bugs.
# 300 s is a budget, not calibrated: it is a cap on a slow program, not a measured need.
DEFAULT_BUDGET = {"runs": 20000, "seconds": 300}
MAX_INPUT = 1 << 20        # bytes of one input
MAX_OUTPUT = 256 << 20    # Maximum bytes per output stream; up to jobs() runs execute concurrently (util.CASE_OUTPUT_MAX).
WEAK_SAMPLE = 20           # recorded runs a stand-in is tried on, per entry
SILENT_SHOWN = 3           # silent runs named to the harness builder, per program
SHOW = 1500
FORMAT = 3                 # how a recording is kept (1: each field's first 4,000 characters in expected.json;
                           # 3: each run's key `rk`, the runs cut by time `cut`)


def corpus_dir(ws: Workspace) -> Path:
    return difftest.dt_dir(ws) / "corpus"


def expected_path(ws: Workspace) -> Path:
    return corpus_dir(ws) / "expected.json"


def entries(cfg: dict) -> list[dict]:
    es = cfg.get("corpus") or []
    return [e for e in es if isinstance(e, dict)] if isinstance(es, list) else []


def budget(cfg: dict) -> dict:
    b = cfg.get("corpus_budget") if isinstance(cfg.get("corpus_budget"), dict) else {}
    return {k: int(b.get(k) or v) for k, v in DEFAULT_BUDGET.items()}


PARAMS = "{params}"        # where an option set takes the params of its row (else they go in front)


def _all_pairs(sizes: list[int]) -> list[tuple[int, ...]]:
    """Rows of value indexes, one per dimension, in which every pair of values of two dimensions is in some row (a
    greedy builder, the same rows every time: start from the first pair no row has yet, fill each other dimension
    with the value that gives the most new pairs, the lowest index on a tie)."""
    n = len(sizes)
    if n < 2:
        return [(i,) for i in range(sizes[0])] if n else [()]
    left = {(a, i, b, j) for a in range(n) for b in range(a + 1, n) for i in range(sizes[a]) for j in range(sizes[b])}
    rows = []
    while left:
        a, i, b, j = min(left)
        row: list = [None] * n
        row[a], row[b] = i, j
        for d in range(n):
            if row[d] is not None:
                continue

            def gain(v, d=d, row=row, left=left):
                return sum(((d, v, e, row[e]) if d < e else (e, row[e], d, v)) in left
                           for e in range(n) if row[e] is not None)
            row[d] = max(range(sizes[d]), key=lambda v: (gain(v), -v))
        rows.append(tuple(row))
        left -= {(x, row[x], y, row[y]) for x in range(n) for y in range(x + 1, n)}
    return rows


@functools.lru_cache(maxsize=256)
def _option_sets(key: str) -> tuple[tuple[str, ...], ...]:
    args, params = json.loads(key)
    names = list(params)
    if not names:
        return tuple(tuple(x for x in a if x != PARAMS) for a in args)
    out = []
    for row in _all_pairs([len(args), *(len(params[n]) for n in names)]):
        base, extra = args[row[0]], [x for d, n in enumerate(names) for x in params[n][row[d + 1]]]
        if PARAMS in base:
            k = base.index(PARAMS)
            out.append((*base[:k], *extra, *base[k + 1:]))
        else:
            out.append((*extra, *base))
    return tuple(out)


def option_sets(e: dict) -> list[list[str]]:
    """The entry's option sets as run: its `args`, or, with `params`, every row of an all-pairs set over the option
    sets and each param's values (each value an argument list, [] for "not given"). Without `params` it is `args`
    as it is: the same runs and run ids as before params existed."""
    ps = e.get("params") if isinstance(e.get("params"), dict) else {}
    return [list(a) for a in _option_sets(json.dumps([e.get("args", [[]]), ps]))]


def jobs(ws: Workspace | None = None) -> int:
    """Runs at the same time: TAK_CORPUS_JOBS, else the config's tests.jobs as a kept suite reads it, else one per
    CPU."""
    if env := os.environ.get("TAK_CORPUS_JOBS"):
        return max(1, int(env))
    if ws is not None:
        return sandbox.jobs(ws)
    return max(1, os.cpu_count() or 1)


# ---------------------------------------------------------------- the config
def config_problems(ws: Workspace, cfg: dict) -> list[str]:
    progs = difftest.programs(cfg)
    es = entries(cfg)
    if not es:
        if str(cfg.get("corpus_none_reason") or "").strip():
            return []
        return [("no `corpus` in config.json: declare the inputs to run the old and the new program on, at scale "
                "(a glob of input files in the repo, or a command that cuts them out of a spec or a test file), the "
                "option sets, and tak adds byte variants and compares every run with the old program (the format: "
                "`tak schema corpus`); or, when the program reads no input to vary, say why in "
                "`corpus_none_reason`")]
    probs, seen = [], set()
    for n, e in enumerate(es):
        eid = str(e.get("id") or "")
        where = f"corpus[{n}] `{eid}`"
        if not eid or slug(eid) != eid:
            probs.append(f"{where}: id must be a slug")
        if eid in seen:
            probs.append(f"{where}: duplicate id")
        seen.add(eid)
        if difftest.program_of(e, progs) not in progs:
            probs.append(f"{where}: program `{e.get('program')}` is not in programs {sorted(progs)}")
        inp = e.get("inputs")
        if not (isinstance(inp, dict) and len(inp) == 1 and isinstance(inp.get("glob", inp.get("cmd")), str)
                and str(inp.get("glob", inp.get("cmd"))).strip()):
            probs.append(f'{where}: inputs must be {{"glob": "<files of the source copy>"}} or {{"cmd": "<writes '
                         'one file per input into $TAK_CORPUS_OUT>"}}')
        feed = e.get("feed", "stdin")
        if not (feed == "stdin" or (isinstance(feed, str) and feed.startswith("file:") and feed[5:].strip())):
            probs.append(f'{where}: feed must be "stdin" or "file:<name>"')
        args = e.get("args", [[]])
        if not (isinstance(args, list) and args and all(isinstance(a, list) and all(isinstance(x, str) for x in a)
                                                        for a in args)):
            probs.append(f"{where}: args must be a list of option sets, each a list of strings ([[]] for none)")
        elif any(a.count(PARAMS) > 1 for a in args):
            probs.append(f"{where}: `{PARAMS}` may stand at most once in an option set")
        probs += _params_problems(e.get("params"), where)
        probs += difftest.expect_files_problems(e, where)
        probs += normalize.rule_problems(e.get("normalize"), where, need_why=False)
        probs += difftest.compare_problems(e, where)
        if e.get("variants", True) is False and not str(e.get("variants_off_reason") or "").strip():
            probs.append(f"{where}: byte variants are off: say why in `variants_off_reason` (the old program's "
                         "handling of bytes that are not UTF-8 is behaviour too)")
    return probs


def _params_problems(ps, where: str) -> list[str]:
    if ps is None:
        return []
    ok = isinstance(ps, dict) and ps and all(
        isinstance(n, str) and n.strip() and isinstance(vs, list) and len(vs) >= 2
        and all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in vs) for n, vs in ps.items())
    return [] if ok else [(f'{where}: params must be {{"<name>": [<values>, ...]}}, each value a list of arguments '
                           '([] for "not given"), at least 2 values a param (e.g. {"encoding": [[], ["--encoding", '
                           '"cp1251"], ["--encoding", "nope"]]})')]


def api_dump_problems(ws: Workspace, cfg: dict) -> list[str]:
    """A library (the acceptance agent's kind, or a public API the run keeps) has an api_dump driver in a corpus."""
    if str(cfg.get("api_dump_none_reason") or "").strip() or not _is_library(ws):
        return []
    progs = difftest.programs(cfg)
    dumps = [n for n, p in progs.items() if isinstance(p, dict) and p.get("api_dump")]
    used = {difftest.program_of(e, progs) for e in entries(cfg)}
    if dumps and used & set(dumps):
        return []
    return [("this is a library: add a driver program with \"api_dump\": true in `programs`" if not dumps else
             f"the api_dump driver {dumps} is in no corpus entry: add one that runs it") +
            " (built on both sides by source_build and target_build: it reads an input on stdin, builds it with the "
            "public API and prints everything the API reads back, every reader function of every object in walk "
            "order, with no condition and exactly what it returns, never a value the driver writes itself; it says "
            "where its code is on each side in \"driver\"; where the old API is kept through an export layer, the same source file linked to the old and "
            "to the new library), and a corpus entry that runs it on the inputs; or say why it cannot be done in "
            "`api_dump_none_reason`"]


def _is_library(ws: Workspace) -> bool:
    kind = base.features(ws).get("kind")
    if kind:
        return base.has_api(kind)
    try:
        return bool(publicapi.entries(ws))
    except (TakError, OSError, ValueError, KeyError):       # no analysis or delivery yet: not known as a library
        return False


# ---------------------------------------------------------------- inputs and the runs
def _inputs(ws: Workspace, e: dict, copy: Path) -> tuple[list[tuple[str, Path]], str]:
    """The entry's input files, put in .tak/difftest/corpus/<id>/inputs/ from the built source copy; '' or why not."""
    d = corpus_dir(ws) / slug(str(e["id"])) / "inputs"
    if d.exists():
        rmtree(d)
    d.mkdir(parents=True)
    inp = e["inputs"]
    if "glob" in inp:
        for p in sorted(copy.glob(inp["glob"])):
            if p.is_file() and ".git" not in p.parts:
                dst = d / p.relative_to(copy)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst)
    else:
        r = run(inp["cmd"], cwd=copy, shell=True, timeout=600, env={"TAK_CORPUS_OUT": str(d)})
        if r.returncode != 0:
            rec = logs.save(ws, "corpus", f"corpus:{e['id']}:inputs", cmd=inp["cmd"], exit=r.returncode,
                            stdout=r.stdout, stderr=r.stderr)
            return [], f"`{inp['cmd']}` failed (exit {r.returncode}): {logs.excerpt(r.stderr + r.stdout, 800, rec, ws)}"
    files = [(str(p.relative_to(d)), p) for p in sorted(d.rglob("*")) if p.is_file()]
    big = [n for n, p in files if p.stat().st_size > MAX_INPUT]
    files = [(n, p) for n, p in files if p.stat().st_size <= MAX_INPUT]
    if not files:
        return [], (f"no input: {inp} gave no file" + (f" (over {MAX_INPUT} bytes, left out: {big[:5]})" if big else ""))
    return files, ""


def _h(*parts) -> int:
    return int(json_sha(parts), 16)


def plan(cfg: dict, inputs: dict[str, list[str]]) -> tuple[list[dict], int]:
    """The runs, in order (each entry x option set x variant first, then by a hash), cut to the run budget; and how
    many there are in all. `inputs`: entry id -> its input names."""
    allr = []
    for e in entries(cfg):
        eid = e["id"]
        names = inputs.get(eid) or []
        kinds = ["orig"] + ([v for v in variants.KINDS if v != "empty"] if e.get("variants", True) is not False else [])
        for k in range(len(option_sets(e))):
            for _i, name in enumerate(names):
                for v in kinds:
                    allr.append({"e": eid, "input": name, "v": v, "k": k})
            if names and e.get("variants", True) is not False:
                allr.append({"e": eid, "input": names[0], "v": "empty", "k": k})
    for r in allr:
        r["id"] = f"{r['e']}:{r['input']}:{r['v']}:{r['k']}"
    allr.sort(key=lambda r: _h(r["id"]))
    first, rest, seen = [], [], set()
    for r in allr:
        key = (r["e"], r["k"], r["v"])
        (rest if key in seen else first).append(r)
        seen.add(key)
    return (first + rest)[:budget(cfg)["runs"]], len(allr)


def _case(e: dict, data: bytes, args: list[str]) -> dict:
    feed = e.get("feed", "stdin")
    s = octets.decode(data)
    more = {"expect_files": fs} if (fs := difftest.expect_files(e)) else {}
    if feed == "stdin":
        return {"args": args, "stdin": s, "timeout": e.get("timeout", 10), "env": e.get("env") or {}, **more}
    name = feed[5:]
    return {"args": [a.replace("{file}", name) for a in args], "files": {name: s}, "timeout": e.get("timeout", 10),
            "env": e.get("env") or {}, **more}


def input_path(ws: Workspace, eid: str, name: str) -> Path:
    """An input file of entry `eid`, as `_inputs` put it."""
    return corpus_dir(ws) / slug(eid) / "inputs" / name


def run_case(ws: Workspace, e: dict, r: dict, raw: bytes | None = None) -> tuple[bytes, dict]:
    """(the input as run `r` of entry `e` is fed it, the case tak runs). `raw`: the bytes of the run's input file
    when the caller holds them (a recording reads each file once for all its variants and option sets)."""
    if raw is None:
        raw = input_path(ws, e["id"], r["input"]).read_bytes()
    data = variants.make(raw, r["v"])
    return data, _case(e, data, option_sets(e)[r["k"]])


def _fields(e: dict, out: dict) -> dict:
    return {f: normalize.apply(out.get(f), e.get("normalize")) for f in difftest.compared(e)}


def _hash(fields: dict) -> str:
    return json_sha(fields, 24, ensure_ascii=False)


def _field_hashes(fields: dict) -> dict[str, str]:
    """Each compared field's own hash: which field a new run differs in is known from the whole output."""
    return {f: _hash({f: v}) for f, v in fields.items()}


def _cfg_key(ws: Workspace, cfg: dict) -> str:
    """Fingerprint of a whole recording: the corpus, its budget, and the old side its answers come from
    (difftest.side_key: the source build, each program's source, the source side's files; no key of the target
    side)."""
    return json_sha([cfg.get("corpus"), budget(cfg), variants.KINDS, FORMAT, difftest.side_key(ws, cfg)], 16)


# ---------------------------------------------------------------- the old program's raw answers, kept by run
# Running the old program is the dear part of a recording, judging its answers (the entry's `normalize` and
# `compare`, the two runs against each other, the counts) is cheap. So what is kept is what the old program gave, as
# it gave it, by what was run: the next recording runs only what it does not have and judges everything again.
# A recording kept only whole is made whole again for any change: one `normalize` rule an agent adds to one entry
# then asks every planned run of the old program again (2,451 runs, up to the time cap).
KEY_AT, KEY_LEN = len('{"k": "'), 24


def raw_path(ws: Workspace) -> Path:
    """The store: a first line {"side": <difftest.side_key>}, then one line per run key, each whole in itself:
    {"k": <key>, "z": <base64 of zlib of [first run, second run or null when it equals the first]>}, or
    {"k": <key>, "drop": 1} (the answer kept under that key is not to be used: the old program answered otherwise
    when asked again). The last line of a key counts. Lines are only added, each batch at once, so a recording
    stopped midway (an agent's `timeout 600 tak verify harness` lost 10 minutes of runs) keeps what it ran; a line
    cut short by the stop is skipped. A store of another old side starts again."""
    return corpus_dir(ws) / "raw.jsonl"


def _run_key(source: str, case: dict) -> str:
    """What one run of the old program is: the program's source path and the case as it is run (its arguments, its
    input bytes, env, timeout, the files it is asked for). Not the entry's `normalize` or `compare` (they judge an
    answer, they do not make it), nor the row's number (it shifts when a param is added)."""
    return json_sha([source, case], KEY_LEN)


def _raw_start(ws: Workspace, side: str) -> None:
    """The store ready to be added to: of this old side (else emptied), its last line ended."""
    p = raw_path(ws)
    head = ""
    if p.is_file():
        with open(p, errors="replace") as f:
            head = f.readline()
    try:
        same = json.loads(head).get("side") == side
    except (ValueError, AttributeError):
        same = False
    if not same:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"side": side}) + "\n")
        return
    with open(p, "rb+") as f:
        f.seek(-1, os.SEEK_END)
        if f.read(1) != b"\n":            # the line being written when a recording was stopped
            f.write(b"\n")


def _raw_each(ws: Workspace, wanted: set[str]):
    """(key, first run, second run) of the kept answers among `wanted`, read line by line (never all in memory)."""
    p = raw_path(ws)
    if not p.is_file():
        return
    last: dict[str, int] = {}
    with open(p, errors="replace") as f:
        for n, line in enumerate(f):
            if line.startswith('{"k": "') and line.endswith("}\n"):
                last[line[KEY_AT:KEY_AT + KEY_LEN]] = n
    with open(p, errors="replace") as f:
        for n, line in enumerate(f):
            k = line[KEY_AT:KEY_AT + KEY_LEN]
            if k not in wanted or last.get(k) != n:
                continue
            try:
                o = json.loads(line)
                if "z" not in o:               # dropped
                    continue
                a, b = difftest.inflate(o["z"])
            except (ValueError, zlib.error, TypeError):
                continue
            yield k, a, a if b is None else b


def _raw_line(k: str, a: dict, b: dict) -> str:
    return '{"k": "' + k + '", "z": "' + difftest.deflate(json.dumps([a, None if b == a else b])) + '"}\n'


def outputs_path(ws: Workspace, eid: str) -> Path:
    """The old program's whole answers of one entry's runs (normalized, as compared): one JSON line per run."""
    return corpus_dir(ws) / slug(eid) / "outputs.jsonl.gz"


def _each_output(ws: Workspace, eid: str, ids):
    """(run id, the old program's whole answer) for the runs `ids` of the entry, read line by line. A file that cannot
    be read stops the reading: the runs not read yet have no answer kept (what the readers already say of a run
    missing from the file), and never crash a round. A broken file (bad gzip, a cut or bad line) is moved aside to
    `<name>.unreadable`, with a line of the warnings book, so the next harness check records the corpus again
    (record); an error of the disk alone moves nothing. Two writers once mixed one such file and the round crashed
    twice until a person moved it by hand."""
    p, left = outputs_path(ws, eid), set(ids)
    if not left or not p.exists():
        return
    try:
        with gzip.open(p, "rt", encoding="ascii") as f:
            for line in f:
                cand = line[8:line.find('"', 8)]                    # {"id": "<id>", ...}: skip without parsing,
                if cand not in left and "\\" not in cand:          # unless the id is written with an escape
                    continue
                o = json.loads(line)
                rid, out = o["id"], o["out"]
                left.discard(rid)
                yield rid, out
                if not left:
                    return
    except (gzip.BadGzipFile, EOFError, zlib.error, ValueError, KeyError, TypeError) as e:
        _unreadable(ws, eid, p, e)
    except OSError:
        return


def _unreadable(ws: Workspace, eid: str, p: Path, e: Exception) -> None:
    """The answers file of an entry is broken: moved aside, and one line of the warnings book."""
    try:
        p.replace(p.with_name(p.name + ".unreadable"))
    except FileNotFoundError:             # another reader moved it first
        pass
    why = (f"the old program's answers of corpus entry `{eid}` cannot be read ({type(e).__name__}: {str(e)[:200]}): "
           f"moved to {p.name}.unreadable")
    trust.record(ws, ws.state.get("phase") or "testfix", f"corpus.{slug(eid)}.unreadable", [why],
                 next="its runs have no old answer until the next harness check records the corpus again",
                 kind="testfix.corpus_unreadable")


def outputs(ws: Workspace, eid: str, ids: set[str]) -> dict[str, dict]:
    """run id -> the old program's whole answer, for the runs `ids` of the entry (only these kept)."""
    return dict(_each_output(ws, eid, ids))


def _pool(fn, items: list, seconds: float, sink=None, ws: Workspace | None = None) -> tuple[list, int]:
    """fn over items in parallel, in order, in batches: stops starting batches once `seconds` passed. (results of
    the items run, how many were not run). `sink`: called with each batch's results, in this thread."""
    k = jobs(ws)
    out, t0, n = [], time.monotonic(), max(8, k * 8)
    with ThreadPoolExecutor(k) as ex:
        for i in range(0, len(items), n):
            if time.monotonic() - t0 > seconds:
                return out, len(items) - i
            batch = list(ex.map(fn, items[i:i + n]))
            if sink:
                sink(batch)
            out += batch
    return out, 0


# ---------------------------------------------------------------- recording the old program's answers
def recorded(ws: Workspace, cfg: dict) -> dict | None:
    rec = read_json(expected_path(ws), default={})
    return rec if rec and rec.get("cfg_key") == _cfg_key(ws, cfg) else None


def _files_kept(ws: Workspace, rec: dict) -> bool:
    """Every entry with a recorded run still has its answers file (a broken one is moved aside: _each_output)."""
    return all(outputs_path(ws, e).exists() for e in {r["e"] for r in rec.get("runs") or []})


class _Plan:
    """The plan of one recording and what asks the old program for it: the planned runs (`runs`, of `total`), each
    entry's input names (`names`) and input errors, each run's key in the store (`key_of`; `by_key`: the runs one
    key answers) and whether its input is not empty (`fed`). `_planned` fills it."""

    def __init__(self, ws: Workspace, cfg: dict, env: dict | None):
        self.ws, self.env = ws, env
        self.copy = difftest.source_copy(ws)
        self.progs = difftest.programs(cfg)
        self.byid, self.errors, self.names = {e["id"]: e for e in entries(cfg)}, {}, {}
        self.runs, self.total = [], 0
        self.side, self.cap = "", 0
        self.data_of = {}
        # run id -> key; key -> its runs; run id -> its input is not empty
        self.key_of, self.by_key, self.fed = {}, {}, {}

    def made(self, r) -> tuple[bytes, dict]:
        """(the input as this run is fed it, the case tak runs)"""
        e = self.byid[r["e"]]
        key = (r["e"], r["input"])
        if key not in self.data_of:
            self.data_of[key] = input_path(self.ws, r["e"], r["input"]).read_bytes()
        return run_case(self.ws, e, r, raw=self.data_of[key])

    def source_of(self, r) -> str:
        return self.progs[difftest.program_of(self.byid[r["e"]], self.progs)]["source"]

    def ask(self, k) -> dict:
        """One run of the old program, twice, as it answers (what the store keeps)."""
        r = self.by_key[k][0]
        prog = self.copy / self.source_of(r)
        difftest.present(prog)
        case = self.made(r)[1]
        a, b = (difftest.exec_case(prog, case, self.env, MAX_OUTPUT),
                difftest.exec_case(prog, case, self.env, MAX_OUTPUT))
        if answers.no_run(a) and answers.no_run(b):
            difftest.present(prog)
        return {"k": k, "a": a, "b": b}

    def judge(self, r, a, b) -> dict:
        """What the entry makes of the two answers: the run's row."""
        e = self.byid[r["e"]]
        r = {**r, "rk": self.key_of[r["id"]]}
        fa, fb = _fields(e, a), _fields(e, b)
        state = answers.state_of(a, b, lambda o: _fields(e, o))
        if state == "did_not_run":
            return {**r, "no_start": f"{a['exit_code']}: {octets.show(a['stderr'])[-300:]}"}
        if state == "flaky":                  # A pair with only one completed run is flaky.
            return {**r, "flaky": [f for f in fa if fa[f] != fb[f]]}
        fields = list(fa)
        erased = (bool(normalize.erased(a, e.get("normalize"), fields)) if e.get("normalize") and
                  any(isinstance(a[f], str) and a[f].strip() for f in fields) else None)
        failed = isinstance(a["exit_code"], int) and a["exit_code"] != 0      # the old code's error side (reach.py)
        written = [f for f in fields if f.startswith(difftest.FILE) and a.get(f) is not None]
        # nothing said on an input that is not empty (`silent`): what a program that does nothing would answer
        quiet = (self.fed[r["id"]] and a["exit_code"] == 0
                 and not any(v.strip() if isinstance(v, str) else v for f in fields if f != "exit_code"
                             for v in [a.get(f)]))
        return {**r, "h": _hash(fa), "hf": _field_hashes(fa), "_out": fa, "_erased": erased, **({"x": 1} if failed else {}),
                **({"s": 1} if quiet else {}),
                "_wrote": a.get("wrote") or [], "_written": written}


def _planned(ws: Workspace, cfg: dict, env: dict | None) -> _Plan:
    """A recording's first part: each entry's inputs put in place, the runs planned, and each run's key in the
    store (the old program's path and the case it is fed)."""
    pl = _Plan(ws, cfg, env)
    for e in entries(cfg):
        files, why = _inputs(ws, e, pl.copy)
        if why:
            pl.errors[e["id"]] = why
        pl.names[e["id"]] = [n for n, _ in files]
    pl.runs, pl.total = plan(cfg, pl.names)
    pl.side, pl.cap = difftest.side_key(ws, cfg), 2 * budget(cfg)["seconds"]
    for r in pl.runs:
        data, case = pl.made(r)
        pl.key_of[r["id"]] = k = _run_key(pl.source_of(r), case)
        pl.by_key.setdefault(k, []).append(r)
        pl.fed[r["id"]] = bool(data.strip())
    return pl


def _answered(ws: Workspace, cfg: dict, pl: _Plan, was_cut: set) -> tuple[dict[str, dict], set, set, list]:
    """A recording's answers: the runs whose raw answers are kept are judged from them, the others (but those a
    time cap cut before, `was_cut`) are asked of the old program, into the store first; each entry's whole answers
    go to its file, put in place when all are written. (run id -> its row, the keys taken from the store, the keys
    cut, the answers asked now)"""
    rows: dict[str, dict] = {}
    files: dict[str, object] = {}
    # a temp file of this file's own, not util.write_atomic's: the answers are written to it one batch at a time as
    # the old program gives them (never all in memory), and it is renamed into place only when the last is in
    tmp = {e["id"]: outputs_path(ws, e["id"]).with_name(f"outputs.jsonl.gz.{os.getpid()}.tmp") for e in entries(cfg)}
    try:
        with ExitStack() as stack:

            def keep(batch):                      # the whole answers go to the entry's file, not into memory
                for x in batch:
                    rows[x["id"]] = x
                    if "_out" in x:
                        if x["e"] not in files:
                            tmp[x["e"]].parent.mkdir(parents=True, exist_ok=True)
                            files[x["e"]] = stack.enter_context(gzip.open(tmp[x["e"]], "wt", encoding="ascii"))
                        files[x["e"]].write(json.dumps({"id": x["id"], "out": x.pop("_out")}) + "\n")
            have = set()
            for k, a, b in _raw_each(ws, set(pl.by_key)):
                have.add(k)
                keep([pl.judge(r, a, b) for r in pl.by_key[k]])
            cut = {k for k in pl.by_key if k not in have and k in was_cut}
            todo = [k for k in pl.by_key if k not in have and k not in cut]         # in the plan's order
            raw = stack.enter_context(open(raw_path(ws), "a", encoding="ascii"))

            def sink(batch):                      # into the store first: a stop after this keeps the batch
                raw.write("".join(_raw_line(x["k"], x["a"], x["b"]) for x in batch))
                raw.flush()
                for x in batch:
                    a, b = x.pop("a"), x.pop("b")
                    keep([pl.judge(r, a, b) for r in pl.by_key[x["k"]]])
            asked, late = _pool(pl.ask, todo, pl.cap, sink=sink, ws=ws)
            cut |= set(todo[len(todo) - late:]) if late else set()
        for eid, t in tmp.items():                # all written: each in place at once (an entry with none: no file)
            if eid in files:
                os.replace(t, outputs_path(ws, eid))
            else:
                outputs_path(ws, eid).unlink(missing_ok=True)
    finally:
        for t in tmp.values():
            t.unlink(missing_ok=True)
    return rows, have, cut, asked


def _counted(ws: Workspace, cfg: dict, pl: _Plan, rows: dict[str, dict], cut: set, t0: float) -> dict:
    """What a recording writes (expected.json): the rows in the plan's order, the runs cut, and the counts per
    program and per entry; `t0`: when the recording began to answer."""
    done = [rows[r["id"]] for r in pl.runs if r["id"] in rows]                    # in the plan's order
    seen: dict[str, set] = {}
    wrote: dict[str, dict[str, int]] = {}        # per program: files the old code wrote that the entry does not compare
    written: dict[str, dict[str, int]] = {}      # per entry: runs where each of its expect_files was written
    for x in done:
        if (v := x.pop("_erased", None)) is not None:
            seen.setdefault(x["e"], set()).add(v)
        p = difftest.program_of(pl.byid[x["e"]], pl.progs)
        for w in x.pop("_wrote", None) or []:
            wrote.setdefault(p, {})[w] = wrote.get(p, {}).get(w, 0) + 1
        for f in x.pop("_written", None) or []:
            written.setdefault(x["e"], {})[f] = written.get(x["e"], {}).get(f, 0) + 1
    combos = {e["id"]: {"planned": len(option_sets(e)), "ran": len({x["k"] for x in done if x["e"] == e["id"]})}
              for e in entries(cfg) if e.get("params")}
    cut_runs = {r["id"]: pl.key_of[r["id"]] for r in pl.runs if pl.key_of[r["id"]] in cut}
    rec = {"cfg_key": _cfg_key(ws, cfg), "at": now(), "sampled_of": pl.total, "planned": len(pl.runs),
           "cut_by_time": len(cut_runs), "seconds": round(time.monotonic() - t0, 1), "input_errors": pl.errors,
           "inputs": {k: len(v) for k, v in pl.names.items()},
           "runs": [r for r in done if "h" in r],
           "flaky": [r["id"] for r in done if "flaky" in r],
           "no_start": {r["id"]: r["no_start"] for r in done if "no_start" in r},
           "side": pl.side, "cut": cut_runs, "cut_seconds": pl.cap}   # what a later recording keeps cut (see record)
    ran, fails, quiet = {}, {}, {}            # per program: runs with an answer, those where the old code failed,
    for r in rec["runs"]:                     # and those where it said nothing on an input that is not empty
        p = difftest.program_of(pl.byid[r["e"]], pl.progs)
        ran[p] = ran.get(p, 0) + 1
        fails[p] = fails.get(p, 0) + r.get("x", 0)
        quiet[p] = quiet.get(p, 0) + r.get("s", 0)
    rec |= {"ran": ran, "fails": fails, "silent": quiet, "wrote": wrote,
            "written": {e["id"]: {f: written.get(e["id"], {}).get(difftest.FILE + f, 0)
                                  for f in difftest.expect_files(e)}
                        for e in entries(cfg) if difftest.expect_files(e) and pl.names.get(e["id"])},
            **({"combos": combos} if combos else {})}
    erased = {e: normalize.ERASED for e, vs in seen.items() if vs == {True}}   # every run with text in it
    rec["weak"] = {**_weak(ws, cfg, rec, pl.env, skip=set(erased)), **erased}
    return rec


def record(ws: Workspace, env: dict | None = None, stats: dict | None = None) -> dict:
    """The old program's answers to the planned runs (twice each), unless recorded for this config already (and
    every answers file still there). A run whose raw answers are kept (raw_path) is not run: it is judged again
    from them, so a change of `normalize` or `compare` runs nothing, a new input or option set runs its own runs,
    and a recording stopped midway goes on. A run cut by the time cap stays cut while it and the cap are the same
    (else every later check would spend the whole cap on the runs left). Each entry's answers are written to a file
    of their own, put in place only when all are written: a reader never sees half a file, and two writers never
    mix one. Called under the copy's lock (difftest.LOCK, the harness check). A program gone from the copy raises
    difftest.CopyGone and writes no answers file.
    `stats`: filled with the runs asked of the old program now (`run`), taken from the store (`kept`), and `cut`."""
    cfg = difftest.config(ws)
    if not entries(cfg) or config_problems(ws, cfg):
        return {}
    if (rec := recorded(ws, cfg)) and _files_kept(ws, rec):
        if stats is not None:
            stats.update(run=0, kept=len(rec.get("runs") or []) + len(rec.get("flaky") or [])
                         + len(rec.get("no_start") or {}), cut=rec.get("cut_by_time") or 0)
        return rec
    pl = _planned(ws, cfg, env)
    prior = read_json(expected_path(ws), default={}) or {}
    was_cut = set((prior.get("cut") or {}).values()) if prior.get("side") == pl.side \
        and prior.get("cut_seconds") == pl.cap and isinstance(prior.get("cut"), dict) else set()
    _raw_start(ws, pl.side)
    t0 = time.monotonic()
    rows, have, cut, asked = _answered(ws, cfg, pl, was_cut)
    rec = _counted(ws, cfg, pl, rows, cut, t0)
    write_json(expected_path(ws), rec)
    if stats is not None:
        stats.update(run=len(asked), kept=sum(len(pl.by_key[k]) for k in have), cut=rec["cut_by_time"])
    return rec


def _weak(ws: Workspace, cfg: dict, rec: dict, env: dict | None, skip: set = frozenset()) -> dict[str, str]:
    """entry -> the stand-in it passes with on WEAK_SAMPLE of its recorded runs."""
    out = {}
    byid = {e["id"]: e for e in entries(cfg) if e["id"] not in skip}
    for eid, e in byid.items():
        sample = [r for r in rec["runs"] if r["e"] == eid][:WEAK_SAMPLE]
        if not sample:
            continue

        def passes(prog: Path, e: dict = e, sample: list = sample) -> bool:
            return all(_hash(_fields(e, difftest.exec_case(prog, run_case(ws, e, r)[1], env, MAX_OUTPUT))) == r["h"]
                       for r in sample)
        if kind := standin.first(passes):
            out[eid] = kind
    return out


def silent(ws: Workspace, rec: dict) -> dict[str, dict]:
    """program -> {"runs", "of", "inputs": [(entry, input, variant)...], "answered"?: why}: the programs whose source
    side is written for the measure (a twin, a driver) and that said nothing on recorded runs with an input that is
    not empty (the module's docstring). A program that is the old code itself is not here: its silence is the old
    code's answer."""
    cfg = difftest.config(ws)
    glue, progs = sourceside.glue(ws, cfg), difftest.programs(cfg)
    byid = {e["id"]: difftest.program_of(e, progs) for e in entries(cfg)}
    why = cfg.get("silent_reason") if isinstance(cfg.get("silent_reason"), dict) else {}
    out: dict[str, dict] = {}
    for p, n in (rec.get("silent") or {}).items():
        if not n or p not in glue:
            continue
        rs = sorted((r for r in rec.get("runs") or [] if r.get("s") and byid.get(r["e"]) == p),
                    key=lambda r: (r["v"] != "orig", r["id"]))               # an input as it is shows it best
        out[p] = {"runs": n, "of": (rec.get("ran") or {}).get(p, n),
                  "inputs": [(r["e"], r["input"], r["v"]) for r in rs[:SILENT_SHOWN]],
                  **({"answered": str(why[p]).strip()} if str(why.get(p) or "").strip() else {})}
    return out


def silent_left(ws: Workspace, rec: dict) -> list[str]:
    """One line per program of `silent` that no "silent_reason" answers."""
    return [f"program `{p}`: on {s['runs']} of its {s['of']} corpus runs the source side printed nothing and exited 0 "
            "on an input that is not empty (e.g. "
            + "; ".join(f"`{input_path(ws, e, i)}`, {variants.WHAT.get(v, v)}"
                        for e, i, v in s["inputs"])
            + "): a program that does nothing passes these runs, and a caller that waits for an answer there gets "
            "none. Run one of them. If the input never reached the old code (a reader that split or dropped it, an "
            "error caught and not printed), make the source side pass it on, and print what the old code says, or "
            "that the input could not be read; if nothing is what the old code itself answers there, say why in "
            f'config.json `"silent_reason": {{"{p}": "<why>"}}`'
            for p, s in silent(ws, rec).items() if not s.get("answered")]


def problems(ws: Workspace, rec: dict, weak_too: bool) -> list[str]:
    """What a recording says is wrong with the corpus (verify harness)."""
    probs = [f"corpus `{e}`: {why}" for e, why in (rec.get("input_errors") or {}).items()]
    by_e: dict[str, list] = {}
    for r in rec.get("runs") or []:
        by_e.setdefault(r["e"], []).append(r)
    for e, n in (rec.get("inputs") or {}).items():
        if n and not by_e.get(e):
            bad = [(i, w) for i, w in (rec.get("no_start") or {}).items() if i.startswith(f"{e}:")]
            probs.append(f"corpus `{e}`: no run of the old program gave an answer to compare ("
                         + (f"{len(bad)} did not run, e.g. {bad[0][0]}: {bad[0][1]}" if bad else
                            f"{len([i for i in rec.get('flaky') or [] if i.startswith(e + ':')])} gave two different "
                            "answers: normalize what differs between runs") + ")")
    if weak_too:
        probs += [checks.fail(ws, "diff.normalize", f"corpus:{e}", f"corpus `{e}`: weak: on every run with an output, "
                              + normalize.erased_why(["output"])) if k == normalize.ERASED else
                  f"corpus `{e}`: weak: on {WEAK_SAMPLE} of its runs the old program's answers equal those of "
                  f"{standin.WHAT[k]}; compare what the program prints (stdout, and stderr for error cases)"
                  for e, k in (rec.get("weak") or {}).items()]
        probs += [f"corpus `{e}`: expect_files `{f}`: the old program wrote no such file in any of its runs (a wrong "
                  "path? list what a run writes, in the case's folder, e.g. the file an output option names)"
                  for e, fs in (rec.get("written") or {}).items() for f, n in fs.items() if not n]
        probs += [f"corpus `{e}`: {c['planned'] - c['ran']} of the {c['planned']} rows of option sets x params never "
                  f"ran inside the budget ({rec.get('planned')} runs planned, {rec.get('cut_by_time') or 0} cut by "
                  "time): raise `corpus_budget`, or give fewer values"
                  for e, c in (rec.get("combos") or {}).items() if c["ran"] < c["planned"]]
        probs += silent_left(ws, rec)
    return probs


# ---------------------------------------------------------------- a test round
def run_round(ws: Workspace, env: dict, examples: Path) -> dict | None:
    """The new program on the recorded runs: the summary and the failure groups (None: no corpus)."""
    cfg = difftest.config(ws)
    if not entries(cfg):
        return None
    rec = recorded(ws, cfg) or record(ws, env)
    if not rec:
        return {"runs": 0, "matched": 0, "groups": [], "error": "corpus not recorded (config problems)"}
    progs = difftest.programs(cfg)
    byid = {e["id"]: e for e in entries(cfg)}
    weak = rec.get("weak") or {}
    todo = [r for r in rec["runs"] if r["e"] in byid and r["e"] not in weak]
    res, not_run = _pool(lambda r: _target_run(ws, byid[r["e"]], progs, r, env), todo, budget(cfg)["seconds"], ws=ws)
    failed = [x for x in res if x]
    _classify(ws, failed)
    groups = _groups(ws, cfg, failed, examples)
    return {"runs": len(res), "matched": len(res) - len(failed), "failed": len(failed), "groups": groups,
            "not_run": not_run, "sampled_of": rec.get("sampled_of"), "flaky": len(rec.get("flaky") or []),
            "source_did_not_run": len(rec.get("no_start") or {}), "weak": weak}

def _target_run(ws: Workspace, e: dict, progs: dict, r: dict, env: dict) -> dict | None:
    """One recorded run on the new program: None when it gives the old answer, else what differs."""
    data, case = run_case(ws, e, r)
    t = difftest.exec_case(ws.target / progs[difftest.program_of(e, progs)]["target"], case, env, MAX_OUTPUT)
    ft = _fields(e, t)
    if _hash(ft) == r["h"]:
        return None
    hf = r.get("hf") or {}
    field = next((f for f in ft if _hash({f: ft[f]}) != hf.get(f)), next(iter(ft)))   # by the whole of each field
    return {"r": r, "field": field, "actual": ft[field], "stderr": t["stderr"],
            "no_start": answers.no_run(t), "size": len(data), "data": data}


def _classify(ws: Workspace, failed: list[dict]) -> None:
    """Each differing run's class (`cls`), from the whole old answer (read from its entry's file and let go)."""
    by: dict[str, list[dict]] = {}
    for x in failed:
        by.setdefault(x["r"]["e"], []).append(x)
    for eid, xs in by.items():
        of = {}
        for x in xs:
            of.setdefault(x["r"]["id"], []).append(x)
            x["cls"] = "did not run" if x["no_start"] else "the old answer is not kept (record the corpus again)"
        for i, o in _each_output(ws, eid, {i for i, ys in of.items() if not ys[0]["no_start"]}):
            for x in of[i]:                        # one answer at a time: thousands of long ones never all at once
                x["cls"] = what_changed(o.get(x["field"]), x["actual"])


def _gid(r: dict, field: str) -> str:
    """A group's id: the entry, the option set and the field. Not the kind of change: a fix that turns "text lost" into
    "text changed" leaves the same case failing, so it must keep its key (the kind is only a label)."""
    return json_sha((r["e"], r["k"], field), 10, alg="sha1", sort_keys=False)


def what_changed(exp, act) -> str:
    """How the new output differs from the old one, once their common start and end are cut off."""
    if exp is None and act is not None:
        return "a file the old program did not write"
    if act is None and exp is not None:
        return "file not written"
    if not (isinstance(exp, str) and isinstance(act, str)):
        return f"{exp} -> {act}"
    p = 0
    while p < min(len(exp), len(act)) and exp[p] == act[p]:
        p += 1
    s = 0
    while s < min(len(exp), len(act)) - p and exp[-1 - s] == act[-1 - s]:
        s += 1
    e, a = exp[p:len(exp) - s], act[p:len(act) - s]
    bad = bool(octets.SURR.search(e))
    if bad and "�" in a:
        return "bytes that are not UTF-8 turned into U+FFFD"
    if not a:
        return "text with bytes that are not UTF-8 lost" if bad else "text lost"
    if not e:
        return "text added"
    return "bytes that are not UTF-8 changed" if bad else "text changed"


def window(exp, act) -> tuple[str, str, int | None]:
    """The two outputs shown from a little before their first difference (a long output may differ only at its end),
    and the character where it is."""
    if exp is None or act is None:
        return difftest.show(exp)[:SHOW], difftest.show(act)[:SHOW], None
    if not (isinstance(exp, str) and isinstance(act, str)):
        return str(exp), str(act), None
    p = next((i for i, (a, b) in enumerate(zip(exp, act)) if a != b), min(len(exp), len(act)))
    start = max(0, p - 200)
    cut = "…" if start else ""
    return (cut + octets.show(exp[start:start + SHOW]), cut + octets.show(act[start:start + SHOW]), p)


def _groups(ws: Workspace, cfg: dict, failed: list[dict], examples: Path) -> list[dict]:
    progs = difftest.programs(cfg)
    byid = {e["id"]: e for e in entries(cfg)}
    gs: dict[tuple, dict] = {}
    for x in failed:
        r = x["r"]
        e = byid[r["e"]]
        key = (r["e"], r["k"], x["field"])
        g = gs.setdefault(key, {"entry": r["e"], "program": difftest.program_of(e, progs),
                                "args": option_sets(e)[r["k"]], "field": x["field"], "kinds": {}, "count": 0,
                                "variants": {}, "_ex": []})
        g["kinds"][x["cls"]] = g["kinds"].get(x["cls"], 0) + 1
        g["count"] += 1
        g["variants"][r["v"]] = g["variants"].get(r["v"], 0) + 1
        g["_ex"].append(x)
    if examples.exists():
        rmtree(examples)
    for g in gs.values():
        g["_ex"] = sorted(g["_ex"], key=lambda x: (x["size"], x["r"]["id"]))[:2]
    want: dict[str, set] = {}
    for g in gs.values():
        want.setdefault(g["entry"], set()).update(x["r"]["id"] for x in g["_ex"])
    old = {eid: outputs(ws, eid, ids) for eid, ids in want.items()}       # the whole old answers of the examples
    out = []
    for key, g in sorted(gs.items(), key=lambda kv: -kv[1]["count"]):
        g["gid"] = _gid({"e": key[0], "k": key[1]}, key[2])
        g["src_h"] = _hash({x["r"]["id"]: x["r"].get("h") for x in g["_ex"]})     # its examples' recorded answers
        g["what"] = max(g["kinds"], key=lambda c: (g["kinds"][c], c))      # the most common kind names the group
        e = byid[g["entry"]]
        feed = e.get("feed", "stdin")
        g["examples"] = []
        for n, x in enumerate(g.pop("_ex")):
            r = x["r"]
            f = examples / g["gid"] / f"{slug(r['input'])}.{r['v']}.in"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(x["data"])
            prog = progs[g["program"]]["target"]
            case = _case(e, b"", g["args"])
            cmd = " ".join([prog, *case["args"]]) + (f" < {f}" if feed == "stdin" else
                                                     f"   (with {f} copied to ./{feed[5:]})")
            exp = (old[g["entry"]].get(r["id"]) or {}).get(x["field"])
            exp_w, act_w, at = window(exp, x["actual"])
            act, err = x["actual"], octets.show(x["stderr"])
            rec = logs.save(ws, "corpus", f"corpus:{g['entry']}:{g['gid']}" + (f":{n + 1}" if n else ""), cmd=cmd,
                            text=(f"--- expected {x['field']} (the old program's whole answer, normalized) ---\n"
                                  f"{difftest.show(exp) if isinstance(exp, str | None) else exp}\n"
                                  f"--- actual {x['field']} (normalized) ---\n"
                                  f"{difftest.show(act) if isinstance(act, str | None) else act}\n"
                                  f"--- actual stderr ---\n{err}\n"))
            g["examples"].append({"run": r["id"], "variant": variants.WHAT.get(r["v"], r["v"]),
                                  "input_file": str(f), "input": octets.show(octets.decode(x["data"]))[:600],
                                  "cmd": cmd, "first_difference_at": at, "expected": exp_w, "actual": act_w,
                                  **({"stderr": logs.excerpt(err, 800, rec, ws)} if x["field"] != "stderr" else {}),
                                  **({"log": rec["id"]} if rec and rec.get("id") else {})})
        out.append(g)
    return out


def failures(data: dict, router) -> list[dict]:
    """A round's corpus groups as failures, each with its draft of where its cause may be. All of them."""
    items = []
    for g in (data.get("corpus") or {}).get("groups") or []:
        key = f"corpus:{g['entry']}:{g['gid']}"
        ex = g["examples"][0] if g["examples"] else {}
        text = f"{g['program']} {' '.join(g['args'])} {ex.get('expected', '')} {ex.get('actual', '')}"
        items.append({"key": key, "kind": "corpus", "id": key, "program": g["program"], "args": g["args"],
                      "fields": [g["field"]], "what": g["what"], "kinds": g.get("kinds") or {g["what"]: g["count"]},
                      "count": g["count"], "variants": g["variants"],
                      **({"src_h": g["src_h"]} if g.get("src_h") else {}),
                      "examples": g["examples"], "candidates": router.rank(text, key=key)})
    return items


def section(ws: Workspace) -> list[str]:
    """REPORT.md: the corpus of the last test round (runs, matched, the groups still failing)."""
    ns = round_numbers(difftest.dt_dir(ws), "results")
    data = (read_json(difftest.results_path(ws, ns[-1])).get("corpus") if ns else None) or None
    if not data:
        return []
    out = ["## Input corpus (differential test)", "",
           f"Last round (results_{ns[-1]}): {data.get('matched', 0)} of {data.get('runs', 0)} runs gave the old program's "
           f"output (planned from {data.get('sampled_of')} combinations of inputs, byte variants and option sets"
           + (f"; {data['not_run']} not run, over the time budget" if data.get("not_run") else "")
           + (f"; {data['flaky']} flaky and {data['source_did_not_run']} where the old program did not run, left out"
              if data.get("flaky") or data.get("source_did_not_run") else "")
           + (f"; weak entries left out: {data['weak']}" if data.get("weak") else "") + ").", ""]
    if quiet := silent(ws, recorded(ws, difftest.config(ws)) or {}):
        out += [("Source sides written for the measure (a twin, a driver) that said nothing on an input that is not "
                 "empty (the new program is made to say nothing there too; a caller that waits gets no answer):"), ""]
        out += [f"- {'' if s.get('answered') else '[warn] '}`{p}`: {s['runs']} of {s['of']} runs"
                + (f" (the harness builder: {s['answered']})" if s.get("answered") else "") for p, s in quiet.items()]
        out.append("")
    gs = data.get("groups") or []
    if gs:
        out += [f"{len(gs)} groups of differing runs (entry, option set, field, what changed):", "",
                "| runs | entry | options | field | what changed | variants |", "|---|---|---|---|---|---|"]
        out += [f"| {g['count']} | `{g['entry']}` | `{' '.join(g['args'])}` | {g['field']} | {g['what']} | "
                + ", ".join(f"{v} {n}" for v, n in sorted(g["variants"].items(), key=lambda kv: -kv[1])[:5]) + " |"
                for g in gs[:30]]
        if len(gs) > 30:
            out.append(f"| … | {len(gs) - 30} more groups | | | | |")
        out.append("")
    return out


def exclusions(ws: Workspace) -> list[dict]:
    """The corpus left out, as rows of tak/testing/leftout.py: weak entries, and the recorded runs tak left out by its
    own rule (their two runs on the old program differ, or did not run)."""
    if not difftest.active(ws):
        return []
    rec = recorded(ws, difftest.config(ws)) or {}
    out = [leftout.row(e, "corpus", "weak", f"weak: {standin.WHAT.get(k, k)}", "tak", "corpus")
           for e, k in (rec.get("weak") or {}).items()]
    out += [leftout.row(i, "corpus", "flaky", "its two runs on the old program differ", "tak", "corpus", rule=True)
            for i in rec.get("flaky") or []]
    out += [leftout.row(i, "corpus", "did_not_run", "the old program did not run on it", "tak", "corpus", rule=True)
            for i in rec.get("no_start") or {}]
    return out


# ---------------------------------------------------------------- the old program asked once more (recheck.py)
def source_recheck(ws: Workspace, items: list[dict], seen=None) -> dict[str, dict | str | None]:
    """A failing group's first example run on the old program once more, against the recorded answer. {key: None |
    NO_ANSWER | found}: a group whose example the old program now answers differently is not a fault of the new
    program; a run that gives nothing to compare is no verdict.
    `seen(key, verdict)` as each is known. It only runs the old programs from the copy: the copy's lock, shared."""
    with ws.lock(difftest.LOCK, shared=True):
        return _source_recheck(ws, items, seen)


def _source_recheck(ws: Workspace, items: list[dict], seen) -> dict[str, dict | str | None]:
    cfg = difftest.config(ws)
    rec = recorded(ws, cfg)
    out: dict[str, dict | str | None] = {it["key"]: None for it in items}
    copy = difftest.source_copy(ws)
    if not rec or not copy.exists():
        return out
    progs = difftest.programs(cfg)
    byid = {e["id"]: e for e in entries(cfg)}
    runs = {r["id"]: r for r in rec["runs"]}

    def go(env):
        for it in items:
            entry = it["key"].split(":", 2)[1]
            ex = (it.get("examples") or [{}])[0]
            r, e = runs.get(ex.get("run")), byid.get(entry)
            if r is None or e is None:
                continue
            case = run_case(ws, e, r)[1]
            a = difftest.exec_case(copy / progs[difftest.program_of(e, progs)]["source"], case, env, MAX_OUTPUT)
            if answers.no_run(a):
                out[it["key"]] = NO_ANSWER
            elif _hash(_fields(e, a)) != r["h"]:
                out[it["key"]] = _answered_otherwise(ws, entry, r, a)
            if seen:
                seen(it["key"], out[it["key"]])
    difftest.with_stubs(ws, go)
    return out


def _answered_otherwise(ws: Workspace, entry: str, r: dict, a: dict) -> dict:
    """What a corpus group's run gave when recorded and now, for its harness-builder."""
    old = (outputs(ws, entry, {r["id"]}).get(r["id"]) or {})
    return {"why": f"the old program answered run {r['id']} differently when asked again",
            "old": {"stdout": octets.show(old.get("stdout", "")), "exit_code": old.get("exit_code", ""), "stderr": ""},
            "new": {"stdout": a["stdout"], "exit_code": a["exit_code"], "stderr": a["stderr"]}}
