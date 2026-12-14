"""scripts/lib.sh on its own: the runner's log lines (`log`, `die`) are the ones tak reads back, and sourcing it
changes nothing in the shell but its names (a script may source it only for its log lines)."""
from __future__ import annotations

import contextlib
import json
import os
import shlex
import signal
import subprocess
import time

from conftest import ROOT

from tak.cli import runwait
from tak.core import proc

LIB = f"source {ROOT}/scripts/lib.sh"


def bash(script: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-c", f"set -euo pipefail; {script}"], capture_output=True, text=True, timeout=30,
                          check=False)


def test_the_runners_log_lines_are_the_ones_tak_reads():
    """`tak run wait` finds the runner's last word by the time its lines start with (proc.STAMP) and its FAILED."""
    r = bash(f"{LIB}; log x; die y; echo never")
    said = r.stdout.splitlines()
    assert r.returncode == 1 and len(said) == 2, r.stdout + r.stderr
    assert proc.STAMP.match(said[0]) and said[0].endswith("] x")
    assert proc.STAMP.match(said[1]) and runwait.FAILED.match(said[1]) and said[1].endswith("FAILED: y")


def test_sourcing_lib_sh_sets_no_trap_and_exports_nothing():
    before = bash("env -0 | sort -z | md5sum; trap -p")
    after = bash(f"{LIB}; env -0 | sort -z | md5sum; trap -p")
    assert after.returncode == 0 and after.stdout == before.stdout, after.stdout + after.stderr
    init = bash(f"{LIB}; runner_init; trap -p; echo \"bg=$CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS\"")
    assert "SIGINT" in init.stdout and "SIGTERM" in init.stdout and "bg=0" in init.stdout, init.stdout + init.stderr


ODD = {"q": "it's \"x\" $(touch never) `id` \\ end", "nl": "a\nb\n\n", "t": True, "e": [], "n": 3, "u": "été"}


def test_fields_sets_what_field_prints(tmp_path):
    """Each value as `NAME="$(field <expr>)"` would set it: quotes and `$(...)` kept as text, trailing newlines cut,
    True, [] and numbers as Python prints them."""
    (tmp_path / "d.json").write_text(json.dumps(ODD))
    exprs = {k: f'd["{k}"]' for k in ODD}
    one = " ".join(f"{k}_1=\"$(field '{e}' < d.json)\"; " for k, e in exprs.items())
    many = "fields " + " ".join(f"{k}_2='{e}'" for k, e in exprs.items()) + " < d.json"
    check = " ".join(f'[[ "${k}_1" == "${k}_2" ]] || echo "DIFF {k}";' for k in exprs)
    show = "printf '%s|' \"$q_2\" \"$t_2\" \"$e_2\" \"$n_2\""
    r = subprocess.run(["bash", "-c", f"set -euo pipefail; {LIB}; {one} {many}; {check} {show}"], capture_output=True,
                       text=True, timeout=30, check=False, cwd=tmp_path)
    assert r.returncode == 0 and "DIFF" not in r.stdout, r.stdout + r.stderr
    assert r.stdout == f"{ODD['q']}|True|[]|3|" and not (tmp_path / "never").exists()


def test_fields_sets_nothing_when_one_value_cannot_be_read():
    r = bash(f"""{LIB}; a=old b=old; fields a='d["x"]' b='d["missing"]' <<< '{{"x": 1}}' || echo "rc=$?"; echo "$a $b"
                 fields a='d["x"]' <<< 'not json' 2>/dev/null || echo "bad json"; fields a='d["x"]' <<< '{{"x": 1}}'
                 echo "$a" """)
    assert r.stdout.split("\n")[:4] == ["rc=1", "old old", "bad json", "1"], r.stdout + r.stderr


def test_fields_sets_the_callers_locals_and_fails_under_set_e():
    r = bash(f"""{LIB}; f() {{ local x=0; fields x='d["x"]' <<< '{{"x": 7}}'; echo "in=$x"; }}; x=outside; f; echo "out=$x"
                 fields x='d["nope"]' <<< '{{}}' 2>/dev/null; echo never""")
    assert r.returncode == 1 and r.stdout == "in=7\nout=outside\n", r.stdout + r.stderr


def read_flags(*flags: str) -> dict:
    """What scripts/lib.sh read_flags sets for these flags (the ones translate.sh reads)."""
    show = 'printf "%s\\0" "$PAIR" "$YOLO" "$FG" "$AUTO" "$CHEAP" "$MODEL" "$DOCS_MODEL" "$STOP_AFTER" "${SETS[*]}"'
    r = bash(f"{LIB}; read_flags {' '.join(flags)}; {show}")
    assert r.returncode == 0, r.stdout + r.stderr
    keys = ("pair", "yolo", "fg", "auto", "cheap", "model", "docs_model", "stop_after", "sets")
    return dict(zip(keys, r.stdout.split("\0"), strict=False))


def test_read_flags_gives_the_docs_model_the_last_word_whatever_the_order():
    """--docs-model replaces the CodeWiki models of --cheap, before or after it; --stop-after '' goes on (a set)."""
    cheap = read_flags("--pair", "c-go", "--cheap")
    assert (cheap["pair"], cheap["cheap"], cheap["model"]) == ("c-go", "1", "haiku")
    assert "models.external.codewiki.main_model=claude-haiku-5-5" in cheap["sets"]
    for order in (("--cheap", "--docs-model", "X"), ("--docs-model", "X", "--cheap")):
        got = read_flags(*order, "--stop-after", "''")
        sets = got["sets"].split()
        assert sets[-6:] == ["--set", "models.external.codewiki.main_model=X", "--set",
                             "models.external.codewiki.cluster_model=X", "--set", "stop_after="], order
        assert sum("codewiki" in x for x in sets) == 2 and got["docs_model"] == "X"
    assert read_flags("--fg", "--model", "m")["model"] == "m" and read_flags()["model"] == ""


def test_detach_starts_a_session_of_its_own_that_outlives_the_callers_group(tmp_path):
    """What `detach` starts leads a session of its own, so it stays when whoever ran the script stops everything the
    command left in its process group (an agent program does, when its shell command ends). Its output is added to
    the log, the caller's variables reach it, and `$!` is its pid (the scripts print it as the one to kill)."""
    log = tmp_path / "d.log"
    log.write_text("before\n")
    child = 'echo "pid=$$ sid=$(ps -o sid= -p $$ | tr -d [:space:]) mark=$MARK"; exec sleep 60'
    p = subprocess.Popen(["bash", "-c", f"set -euo pipefail; {LIB}; MARK=m detach {log} bash -c '{child}'; echo $!"],
                         stdout=subprocess.PIPE, text=True, start_new_session=True)
    pid = int(p.communicate(timeout=30)[0])
    try:
        assert p.returncode == 0
        end = time.time() + 10
        while "pid=" not in log.read_text() and time.time() < end:
            time.sleep(0.05)
        with contextlib.suppress(ProcessLookupError):       # no one left in the caller's group: as it should be
            os.killpg(p.pid, signal.SIGKILL)
        time.sleep(0.2)                                       # a killed child would be gone by now
        assert log.read_text() == f"before\npid={pid} sid={pid} mark=m\n"
        assert proc.alive(pid)
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


def test_the_scripts_that_go_to_the_background_do_it_through_detach():
    """translate.sh starts its background copy through `detach`: it has no `nohup` line of its own."""
    for name in ("translate.sh",):
        text = (ROOT / "scripts" / name).read_text()
        assert " detach " in text and "nohup" not in text and "setsid" not in text, name


def sweep_left(tmp_path, tak: str, *args: str) -> list[str]:
    """What `sweep_left <args>` logs with this script as `tak` (the time stamp of each line cut)."""
    fake = tmp_path / "tak"
    fake.write_text(f"#!/usr/bin/env bash\n{tak}\n")
    fake.chmod(0o755)
    r = bash(f"{LIB}; TAK={fake}; sweep_left {' '.join(args)}")
    assert r.returncode == 0, r.stdout + r.stderr
    return [line.split("] ", 1)[1] for line in r.stdout.splitlines()]


SWEPT = '{"killed": [{"pid": 7, "cmd": "sleep 60"}], "marks_read": true}'


def test_a_warning_tak_prints_beside_its_answer_does_not_hide_what_the_sweep_stopped(tmp_path):
    """`tak procs sweep` answers on stdout; a line on stderr (a warning of the interpreter) is no part of the answer:
    the runner still says what was stopped, and does not say the machine has no /proc."""
    noisy = f"echo 'warning: something deprecated' >&2; echo '{SWEPT}'"
    assert sweep_left(tmp_path, noisy, '""', "/w/out.run", '"the job"') == \
        ["stopped 1 processes left by the job: sleep 60"]


def test_a_sweep_that_fails_says_tak_s_own_words(tmp_path):
    """tak prints its error on stdout (`{"ok": false, "error": ...}`): that is what the runner's line gives."""
    refused = '{"ok": false, "error": "no such run"}'
    said = sweep_left(tmp_path, f"echo '{refused}'; echo 'a traceback' >&2; exit 2", '""', "/w/out.run", '"the job"')
    assert said == [f"could not look for processes left by the job: {refused}"]


def driver_on(out: str) -> bool:
    r = bash(f"{LIB}; if driver_on {shlex.quote(out)}; then echo yes; else echo no; fi")
    assert r.returncode == 0 and r.stdout.strip() in ("yes", "no"), r.stdout + r.stderr
    return r.stdout.strip() == "yes"


def test_a_driver_on_the_run_is_found_by_its_out_folder_read_as_text(tmp_path):
    """The runner refuses to start beside a `claude -p` driver that works on the same out folder. The folder's path
    is text, as the runner wrote it into that driver's prompt (shell-quoted): a `[`, a `.` or a blank in it is that
    character, and a folder whose name only starts the same is another run."""
    fake = tmp_path / "claude"
    fake.write_text("#!/usr/bin/env bash\nsleep 60\n")
    fake.chmod(0o755)
    out = f"{tmp_path}/run[1].x y"
    quoted = bash(f"printf '%q ' {shlex.quote(out)}").stdout          # translate.sh: ARGS="$(printf '%q ' ...)"
    p = subprocess.Popen([str(fake), "-p", f"/translate-anything:translate /src --pair c-go --out {quoted}--headless"],
                         start_new_session=True)
    try:
        end = time.time() + 10
        while not (found := driver_on(out)) and time.time() < end:
            time.sleep(0.1)
        assert found
        assert not driver_on(f"{tmp_path}/run[1]_x y")                # `.` is a dot
        assert not driver_on(f"{tmp_path}/run[1].x") and not driver_on(f"{tmp_path}/run")
    finally:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
