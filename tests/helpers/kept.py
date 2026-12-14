"""Helpers of test_kept.py that other test files use too."""

import os
import stat

from helpers.flow import write

ROLES = [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"}, {"path": "Makefile", "role": "build"}]


# a split command `sh run.sh` that prints `ok cI` (or `FAIL cI`) per case (test_kept_stopped, test_kept_not_built)
SPLIT_REGEX = "^(?P<status>ok|FAIL) (?P<id>\\S+)$"
SPLIT_CFG = {"split": [{"id": "all", "cmd": "sh run.sh", "regex": SPLIT_REGEX, "pass": "ok"}]}


def split_answers(n=50):
    """The answers of the old code to the split command's cases c1..c`n`: each passes."""
    return {f"all:c{i}": {"check": "exit", "case": "all", "cmd": "sh run.sh", "files": [], "stdout": f"ok c{i}",
                          "exit_code": 0} for i in range(1, n + 1)}


def no_results():
    """What a run of the kept suite has counted before it starts."""
    return {"total": 0, "passed": 0, "failures": [], "build_errors": [], "suites": {}}


SUITE = {"path": "tests/", "lang": "c", "drives": "api", "strategy": "keep", "runner": ["cc", "make"],
         "reason": "drives the calculator from outside", "confidence": "high"}


EXPRS = ["1+2*3", "7", "3+4", "14/2", "2*3", "(1+2)*3", "-4+1", "1/0"]


CALC = "#!/bin/sh\ncase \"$1\" in {cases} *) echo 0;; esac\n"


ANSWERS = {"1+2*3": "7", "7": "7", "3+4": "7", "14/2": "7", "2*3": "6", "(1+2)*3": "9", "-4+1": "-3"}


def config(extra_cases=(), main="src/main.c"):
    return {"suite": "tests/", "needs": ["cc", "make"],
            "source_build": "make -s test_eval tinycalc",
            "programs": ["tinycalc"],              # test_eval is built from the old tests: not replaced, not probed
            "target_prebuild": "",
            "target_build": 'cp "$TAK_TARGET/bin/test_eval" ./test_eval && cp "$TAK_TARGET/bin/tinycalc" ./tinycalc',
            "cases": [{"id": "eval", "cmd": "./test_eval", "check": "exit", "files": ["tests/test_eval.c"]},
                      *[{"id": f"calc{i}", "cmd": f"./tinycalc '{e}'", "check": "same", "files": [main]}
                        for i, e in enumerate(EXPRS)],
                      *extra_cases]}


def source_half(cfg):
    """The source half of a kept suite's config (what config.json holds): `cfg` without the target's keys."""
    from tak.testing import kept
    return {k: v for k, v in cfg.items() if k not in kept.TARGET_KEYS}


def write_config(ws, cfg, s=SUITE):
    """A kept suite as its two units write it: the source half in config.json; the target half (`target_prebuild`,
    `target_build`, when `cfg` has them) in target.json, its unit passed."""
    from tak.core.util import write_json
    from tak.source.analyze import keptbook
    from tak.testing import kept
    write_json(keptbook.config_path(ws, s), source_half(cfg))
    if tgt := {k: cfg[k] for k in kept.TARGET_KEYS if k in cfg}:
        write_json(keptbook.target_path(ws, s), tgt)
        ws.write_receipt("tests", keptbook.target_uid(s), True, {})


def target_programs(ws, answers):
    cases = " ".join(f"'{e}') echo {v};;" for e, v in answers.items())
    write(ws, "bin/tinycalc", CALC.format(cases=cases + " *'/0'*) echo 'error: division by zero'; exit 1;;"))
    write(ws, "bin/test_eval", "#!/bin/sh\necho ok\n")
    for p in ("bin/tinycalc", "bin/test_eval"):
        os.chmod(ws.target / p, stat.S_IRWXU)
