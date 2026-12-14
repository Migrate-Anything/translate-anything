"""Model and effort per agent (config `models`)."""

import re

from conftest import ROOT, configure, report_open
from helpers.actions import units_of
from helpers.shell import lib_sh
from helpers.survive import plan_root, to_plan_root

from tak.cli import main
from tak.cli.setup import parse_sets
from tak.core import util
from tak.driver import dispatch, modeltable
from tak.driver.programs import harness
from tak.run import dispatched, models
from tak.run.config import config_errors

M = {
    "default": {"model": "opus", "effort": "high"},
    "agent": {"integrator": {"model": "haiku", "effort": "low"}, "scaffolder": {"model": "sonnet"}},
}


def for_unit(ws, *a) -> dict:
    """The model and effort of a unit as a step names them: for the run's agent program."""
    return models.for_unit(ws, *a, card=harness.of(ws))


def test_most_specific_wins_field_by_field():
    assert models.resolve(M, "plan", "planner") == {"model": "opus", "effort": "high"}
    assert models.resolve(M, "scaffold", "scaffolder") == {"model": "sonnet", "effort": "high"}
    assert models.resolve(M, "scaffold", "integrator") == {"model": "haiku", "effort": "low"}
    assert models.resolve(M, "implement", "integrator") == {"model": "haiku", "effort": "low"}   # the same in every phase
    assert models.resolve({}, "plan", "planner") == {}            # inherit the driver's


def test_user_config_beats_builtin_defaults():
    # the built-in block names the agents off its default; a user's default still wins over it
    r = models.resolve({"default": {"model": "haiku"}}, "scaffold", "scaffolder", base=models.DEFAULT_MODELS)
    assert r == {"model": "haiku", "effort": "medium"}
    r = models.resolve({}, "testfix3", "test-fixer", base=models.DEFAULT_MODELS)
    assert r == {"model": "strong", "effort": "high"}                 # a tier: the agent program's card names it
    # the built-in block lists only the agents that do not run on its default
    d = models.DEFAULT_MODELS
    assert all(models.pick(s) != models.pick(d["default"]) for s in d["agent"].values())


def test_escalate_after_failed_tries():
    m = {"agent": {"scaffolder": {"model": "sonnet", "effort": "medium"}},
         "escalate": {"after_attempts": 2, "model": "opus", "effort": "high"}}
    assert models.resolve(m, "scaffold", "scaffolder", attempts=1)["model"] == "sonnet"
    assert models.resolve(m, "scaffold", "scaffolder", attempts=2) == {"model": "opus", "effort": "high"}
    # a user's escalate block is merged into the built-in one field by field (as `tak models` shows it)
    r = models.resolve({"escalate": {"model": "haiku"}}, "plan", "planner", attempts=1, base=models.DEFAULT_MODELS)
    assert r == {"model": "haiku", "effort": "high"}
    assert models.resolve({"escalate": None}, "plan", "planner", attempts=1,
                          base={"default": {"model": "sonnet"}, "escalate": {"model": "opus"}}) == {"model": "sonnet"}


def test_validate():
    assert models.validate(models.DEFAULT_MODELS) == []
    assert models.validate(M) == []
    errs = models.validate({"agent": {"nope": {"model": "gpt 5"}, "planner": {"effort": "huge"},
                                      "plan.planner": {}}, "extra": 1, "escalate": {"after_attempts": 0}})
    text = " ".join(errs)
    for want in ("unknown agent 'nope'", "model 'gpt 5' is not a name", "unknown effort 'huge'", "unknown agent 'plan.planner'",
                 "unknown models key 'extra'", "after_attempts"):
        assert want in text, want
    # a model per phase or per unit is not a key: refused, never dropped in silence
    errs = " ".join(models.validate({"phase": {"scaffold": {}}, "unit": {"implement/x": {}}}))
    assert "unknown models key 'phase'" in errs and "unknown models key 'unit'" in errs


def test_dotted_set():
    cfg = parse_sets(['models.agent.planner={"model": "sonnet"}', 'models.agent.planner.effort="low"', "max_attempts=3"])
    assert cfg == {"models": {"agent": {"planner": {"model": "sonnet", "effort": "low"}}}, "max_attempts": 3}


def test_a_set_key_the_kit_does_not_have_is_refused(ws, capsys):
    # Reject unknown configuration fields instead of silently keeping defaults.
    init = ["init", ws.state["source"], "--pair", "fake-rust", "--out", str(ws.root)]
    assert main([*init, "--set", "module_budget=10000"]) == 2
    assert "unknown config key 'module_budget' (did you mean analyze.module_budget?)" in capsys.readouterr().out
    for bad, want in (("acceptance.kindd=app", "acceptance.kind"), ("analyze=5", "is a section"),
                      ("max_attempts.x=1", "is a value, not a section"),
                      ("k_test=1", "config key 'k_test' is gone"),         # the fix rounds tak counted
                      ("rules.trial=false", "unknown config key 'rules.trial'")):    # gone
        assert main([*init, "--set", bad]) == 2
        assert want in capsys.readouterr().out, bad
    ws._state = None
    assert "module_budget" not in ws.state["config"]                       # nothing was written
    assert main([*init, "--set", "analyze.module_budget=10000", "--set", 'prices.gpt-5.2-codex={"in": 1, "out": 2}',
                 "--set", "prices.gpt-5.2-codex.cache_read=0.1", "--set", "stop_after="]) == 0
    ws._state = None
    assert ws.config["analyze"]["module_budget"] == 10000
    assert ws.config["prices"]["gpt-5.2-codex"] == {"in": 1, "out": 2, "cache_read": 0.1}    # one name, dots and all


def test_a_resumed_init_keeps_the_nested_keys_set_before(ws):
    init = ["init", ws.state["source"], "--pair", "fake-rust", "--out", str(ws.root)]
    assert main([*init, "--set", "analyze.module_budget=10000"]) == 0
    assert main([*init, "--set", "analyze.max_deferred_names=50"]) == 0         # fewer --set than the first time
    ws._state = None
    assert (ws.config["analyze"]["module_budget"], ws.config["analyze"]["max_deferred_names"]) == (10000, 50)


def test_init_check_shows_the_models_the_run_will_use_and_writes_nothing(ws, tmp_path, capsys):
    out = tmp_path / "new"
    check = ["init", "--check", ws.state["source"], "--pair", "fake-rust", "--out", str(out)]
    assert main([*check, "--set", "models.external.codewiki.main_model=X"]) == 0
    row = [x for x in capsys.readouterr().out.splitlines() if " codewiki " in x]
    assert len(row) == 1 and " X " in row[0] and "provider:" in row[0]
    assert not out.exists()
    assert main([*check, "--set", "module_budget=1"]) == 2
    # a resumed run: its stored config, with the new --set on top
    assert main(["init", ws.state["source"], "--pair", "fake-rust", "--out", str(ws.root),
                 "--set", 'models.agent.planner={"model": "sonnet"}']) == 0
    capsys.readouterr()
    assert main(["init", "--check", ws.state["source"], "--pair", "fake-rust", "--out", str(ws.root),
                 "--set", "max_attempts=2"]) == 0
    assert any(" planner " in x and "sonnet" in x for x in capsys.readouterr().out.splitlines())


def test_every_set_the_docs_show_is_a_real_key():
    """The README, scripts, skills and tak's own messages teach --set keys: each must exist (the open-issues
    note once taught `--set module_budget=` and a run kept the default)."""
    seen, bad = set(), []
    files = [*ROOT.glob("README.md"), *ROOT.glob("scripts/*.sh"), *ROOT.glob("skills/**/*.md"),
             *ROOT.glob("tak/**/*.py")]
    for f in files:
        for k in re.findall(r"--set[ =]['\"]?([A-Za-z_][\w.-]*)=", f.read_text()):
            if k in ("k", "key") or k in seen:                        # placeholders
                continue
            seen.add(k)
            bad += [f"{f.name}: {e}" for e in config_errors(parse_sets([f"{k}=1"]))]
    assert len(seen) > 5 and bad == []


def test_init_rejects_bad_models(ws, capsys):
    assert main(["init", ws.state["source"], "--pair", "fake-rust", "--out", str(ws.root),
                 "--set", 'models.agent.nope={"model": "sonnet"}']) == 2
    assert "unknown agent 'nope'" in capsys.readouterr().out


def test_config_deep_merges_defaults(ws):
    assert main(["init", ws.state["source"], "--pair", "fake-rust", "--out", str(ws.root),
                 "--set", 'models.agent.planner={"model": "sonnet"}']) == 0
    ws._state = None
    m = ws.config["models"]
    assert m["agent"]["planner"] == {"model": "sonnet"} and m["default"]["effort"] == "high"
    assert m["agent"]["scaffolder"]["model"] == "mid"                   # other defaults kept
    assert for_unit(ws, "plan", "ROOT", "planner") == {"model": "sonnet", "effort": "high"}


def test_dispatch_carries_model_and_receipt_records_it(ws):
    assert main(["init", ws.state["source"], "--pair", "fake-rust", "--out", str(ws.root),
                 "--set", 'models.agent.planner={"model": "sonnet", "effort": "low"}']) == 0
    ws._state = None
    a = to_plan_root(ws)
    units = units_of(a)
    assert units[0]["model"] == "sonnet" and units[0]["effort"] == "low"
    rec = dispatch.load(ws, a["label"])
    assert rec["models"]["ROOT"] == {"agent": "planner", "model": "sonnet", "effort": "low", "try": 1}
    plan_root(ws)
    report_open(ws)
    from tak.phases.build.verify import verify_plan
    r = verify_plan(ws, "ROOT")
    assert r["model"] == "sonnet" and r["effort"] == "low" and r["agent"] == "planner"


def test_models_table(ws):
    rows = modeltable.table(ws)
    assert {"phase": "scaffold", "agent": "scaffolder", "model": "claude-sonnet-5-5", "effort": "medium"} in rows
    assert any(r["agent"].startswith("retry after 1") for r in rows)


def _fake_codewiki(tmp_path, help_text):
    b = tmp_path / "codewiki"
    b.write_text(f"#!/bin/sh\necho '{help_text}'\n")
    b.chmod(0o755)
    return str(b)


def test_external_codewiki_models(ws, tmp_path):
    from tak.driver import docs
    assert models.validate({"external": {"codewiki": {"main_model": "claude-haiku-5-5"}}}) == []
    errs = " ".join(models.validate({"external": {"codewiki": {"model": "x", "main_model": ""}, "other": {}}}))
    for want in ("unknown field 'model'", "main_model must be a model name", "unknown tool 'other'"):
        assert want in errs, want
    assert docs.model_flags(ws) == []                                       # nothing set: CodeWiki's own config
    ws.state["config"]["models"] = {"external": {"codewiki": {"main_model": "m", "cluster_model": "c"}}}
    ws.state["config"]["codewiki_bin"] = _fake_codewiki(tmp_path, "--main-model TEXT --cluster-model TEXT")
    assert docs.model_flags(ws) == ["--main-model", "m", "--cluster-model", "c"]
    assert docs.codewiki_models(ws)["main_model"] == "m"
    row = [r for r in modeltable.table(ws) if r["agent"] == "codewiki"]
    assert [{k: r[k] for k in ("phase", "model", "cluster_model")} for r in row] == [
        {"phase": "docs", "model": "m", "cluster_model": "c"}]


def test_old_codewiki_without_model_flags_still_runs(ws, tmp_path):
    from tak.driver import docs
    ws.state["config"]["models"] = {"external": {"codewiki": {"main_model": "m"}}}
    ws.state["config"]["codewiki_bin"] = _fake_codewiki(tmp_path, "--max-tokens INTEGER")
    log = tmp_path / "cw.log"
    assert docs.model_flags(ws, log) == []
    assert "no --main-model flag" in log.read_text()


def test_every_question_to_codewiki_is_asked_from_the_root_folder(ws, tmp_path, monkeypatch):
    """A question to CodeWiki (its version, its config, its flags) has nothing to do with the folder tak was started
    in, and a CodeWiki checkout or a config file there must not answer in its place: every one runs in `/`. The
    question for the model flags ran where tak stood."""
    from tak.driver import docs
    seen = tmp_path / "seen"
    b = tmp_path / "codewiki"
    b.write_text(f'#!/bin/sh\necho "$PWD" >> {seen}\necho "--main-model 1.0"\n')
    b.chmod(0o755)
    monkeypatch.setattr(docs, "_FLAGS", {})
    monkeypatch.setattr(docs, "_CONFIG", {})
    monkeypatch.chdir(tmp_path)
    ws.state["config"]["models"] = {"external": {"codewiki": {"main_model": "m"}}}
    ws.state["config"]["codewiki_bin"] = str(b)
    assert docs.model_flags(ws) == ["--main-model", "m"] and docs.codewiki_version(str(b)) == "1.0"
    docs.codewiki_config(str(b))
    assert seen.read_text().split() == ["/", "/", "/"]


def _codewiki_with_config(tmp_path, answer: dict | None):
    """A CodeWiki whose `config show --json` prints `answer` (None: no config yet, exit 2 as CodeWiki does)."""
    import json
    b = tmp_path / "wrapper" / "codewiki"
    b.parent.mkdir(parents=True, exist_ok=True)
    show = f"echo '{json.dumps(answer)}'" if answer is not None else "echo \"Please run 'codewiki config set'\"; exit 2"
    b.write_text(f'#!/bin/sh\nif [ "$1 $2 $3" = "config show --json" ]; then {show}; fi\n')
    b.chmod(0o755)
    return str(b)


def _home_config(tmp_path, monkeypatch, provider="codex"):
    """A ~/.codewiki/config.json that the run's CodeWiki does not read."""
    import json
    home = tmp_path / "home"
    (home / ".codewiki").mkdir(parents=True)
    (home / ".codewiki" / "config.json").write_text(json.dumps({"provider": provider, "main_model": "home-m"}))
    monkeypatch.setenv("HOME", str(home))


def test_the_codewiki_provider_is_the_one_codewiki_bin_reads(ws, tmp_path, monkeypatch, capsys):
    """A `codewiki_bin` wrapper reading its own config: the models table, `tak init --check` and the run's state name
    its provider and config file, not those of ~/.codewiki."""
    from tak.driver import docs
    _home_config(tmp_path, monkeypatch)
    b = _codewiki_with_config(tmp_path, {"provider": "openai-compatible", "main_model": "ds", "cluster_model": "ds",
                                         "api_key": "sk-1...2", "config_file": "/x/config.json"})
    configure(ws, codewiki_bin=b)
    got = docs.codewiki_models(ws)
    assert got == {"provider": "openai-compatible", "main_model": "ds", "cluster_model": "ds",
                   "config_file": "/x/config.json"}
    assert "api_key" not in docs.codewiki_config(b)
    row = [r for r in modeltable.table(ws) if r["agent"] == "codewiki"]
    assert row[0]["provider"] == "openai-compatible" and row[0]["config_file"] == "/x/config.json"
    out = tmp_path / "new"
    assert main(["init", "--check", ws.state["source"], "--pair", "fake-rust", "--out", str(out),
                 "--set", f'codewiki_bin="{b}"']) == 0
    line = [x for x in capsys.readouterr().out.splitlines() if " codewiki " in x]
    assert len(line) == 1 and "provider: openai-compatible, config: /x/config.json" in line[0], line
    # doctor's warning: the same answer
    assert main(["doctor", "--pair", "fake-rust", "--ws", str(ws.root)]) in (0, 1, 2)
    import json
    warn = json.loads(capsys.readouterr().out)["warnings"]
    assert warn.get("codewiki provider set (is 'openai-compatible')") is True


def test_a_codewiki_that_cannot_tell_its_config_has_no_provider(ws, tmp_path, monkeypatch, capsys):
    """No answer from the run's CodeWiki (no config yet): no provider, never the one of ~/.codewiki."""
    from tak.driver import docs
    _home_config(tmp_path, monkeypatch)
    configure(ws, codewiki_bin=_codewiki_with_config(tmp_path, None),
              models={"external": {"codewiki": {"main_model": "m"}}})
    assert docs.codewiki_models(ws) == {"main_model": "m"}
    assert main(["doctor", "--pair", "fake-rust", "--ws", str(ws.root)]) in (0, 1, 2)
    import json
    warn = json.loads(capsys.readouterr().out)["warnings"]
    assert warn["codewiki configured (codewiki config show)"] is False
    assert not any(k.startswith("codewiki provider set") for k in warn)


def test_small_leaf():
    B = models.DEFAULT_MODELS
    r = lambda m, **k: models.resolve(m, k.pop("phase", "implement"), k.pop("agent", "implementer"), base=B, **k)
    assert r({}, size=500) == {"model": "mid", "effort": "high"}
    assert r({}, size=50_000)["model"] == "strong"
    assert r({}, size=None)["model"] == "strong"                       # size unknown: no rule
    assert r({}, size=500, phase="complete")["model"] == "mid"
    assert r({}, size=500, agent="integrator")["model"] == "mid"  # its own default, not the rule
    assert r({}, size=500, phase="plan", agent="planner")["model"] == "strong"
    assert r({}, size=500, attempts=1)["model"] == "strong"            # retry escalates
    assert r({"small_leaf": None}, size=500)["model"] == "strong"     # turned off
    assert r({"small_leaf": {"max_tokens": 100}}, size=500)["model"] == "strong"
    assert r({"small_leaf": {"model": "haiku"}}, size=500)["model"] == "haiku"
    assert r({"default": {"model": "haiku"}}, size=500)["model"] == "haiku"    # user config beats built-ins
    assert models.validate({"small_leaf": {"max_tokens": -1}}) == ["models.small_leaf.max_tokens must be an integer >= 0"]
    assert models.validate(util.merge(B, {"small_leaf": None})) == []


def test_map_runs_tiers_on_gateway_models(ws, capsys):
    """models.map: units still name tiers (full claude ids become their tier); `tak models env` points each
    tier at its mapped model for Claude Code, by the variables Claude Code's card names. The lines are the ones the
    kit wrote when it named the variables itself, and a program whose card names none gets no line."""
    from tak.driver.programs import harness
    mp = {"opus": "fai/Big-Model", "haiku": "fai/Small"}
    assert models.validate({"map": {"gpt": "x"}}) == ["models.map: unknown tier 'gpt' (use ['opus', 'sonnet', 'haiku'])"]
    assert models.validate({"map": {"opus": "a b"}}) == ["models.map.opus must be a model name (no spaces)"]
    assert models.validate({"map": mp}) == []
    assert for_unit(ws, "plan", "ROOT", "planner")["model"] == "claude-opus-5-5"       # no map: unchanged
    configure(ws, models={"map": mp})
    ws._state = None
    assert for_unit(ws, "plan", "ROOT", "planner")["model"] == "opus"
    assert for_unit(ws, "scaffold", "x", "scaffolder")["model"] == "sonnet"            # unmapped tier: Claude's
    rows = modeltable.table(ws)
    assert {"phase": "plan", "agent": "planner", "model": "opus", "effort": "high", "runs_on": "fai/Big-Model"} in rows
    capsys.readouterr()
    assert main(["models", "env", "--driver", "claude-opus-5-5", "--ws", str(ws.root)]) in (0, None)
    assert capsys.readouterr().out.splitlines() == [
        "export ANTHROPIC_DEFAULT_HAIKU_MODEL=fai/Small", "export ANTHROPIC_DEFAULT_OPUS_MODEL=fai/Big-Model",
        "unset CLAUDE_CODE_SUBAGENT_MODEL", "MODEL=opus", "EFFORT=high"]
    assert main(["models", "env", "--ws", str(ws.root)]) in (0, None)             # no --driver: the run's own card
    assert capsys.readouterr().out.splitlines() == [
        "export ANTHROPIC_DEFAULT_HAIKU_MODEL=fai/Small", "export ANTHROPIC_DEFAULT_OPUS_MODEL=fai/Big-Model",
        "unset CLAUDE_CODE_SUBAGENT_MODEL"]
    configure(ws, models={"map": mp, "compact_window": 350000})
    ws._state = None
    assert len(harness.models_env(harness.load("claude-code"), ws)) == 4
    assert harness.models_env(harness.load("codex"), ws) == [] and harness.models_env(harness.load("fake"), ws) == []
    # a run of another program: its own lines (none), and a driver's are still the driver's program's
    configure(ws, harness="codex")
    ws._state = None
    main(["models", "env", "--ws", str(ws.root)])
    assert capsys.readouterr().out.split() == []
    main(["models", "env", "--driver", "", "--ws", str(ws.root)])
    assert capsys.readouterr().out.splitlines()[-2:] == ["export CLAUDE_CODE_AUTO_COMPACT_WINDOW=350000", "EFFORT=high"]


def test_the_compact_window_reaches_claude_code(ws, capsys):
    """Claude Code guesses the window of a model behind a gateway (1,000,000 tokens in 2.1.330), so a session did not
    compact before the gateway refused it, and the kit had no place to say when to compact. models.compact_window
    becomes CLAUDE_CODE_AUTO_COMPACT_WINDOW (the variable Claude Code's card names) in `tak models env`, which the
    runner evals before the driver and harness.start before each agent; unset, nothing is said, and a value of the
    environment goes through."""
    import subprocess

    from tak.driver.programs import harness
    assert models.validate({"compact_window": 350000}) == []
    for bad in (50000, "350000", True, 1.5, 0):
        assert models.validate({"compact_window": bad}) == [
            ("models.compact_window must be a number of tokens >= 100000 (Claude Code reads a smaller one as 100000 "
             "and does not say so)")], bad
    assert models.validate({"compact_window": None}) == []
    capsys.readouterr()
    main(["models", "env", "--ws", str(ws.root)])
    assert "COMPACT" not in capsys.readouterr().out                             # not set: runs as before
    configure(ws, models={"compact_window": 350000, "map": {"haiku": "fai/Small"}})
    ws._state = None
    assert "export CLAUDE_CODE_AUTO_COMPACT_WINDOW=350000" in harness.models_env(harness.of(ws), ws)
    main(["models", "env", "--driver", "haiku", "--ws", str(ws.root)])
    assert capsys.readouterr().out.splitlines() == [
        "export ANTHROPIC_DEFAULT_HAIKU_MODEL=fai/Small", "unset CLAUDE_CODE_SUBAGENT_MODEL",
        "export CLAUDE_CODE_AUTO_COMPACT_WINDOW=350000", "MODEL=haiku", "EFFORT=high"]
    # the runner's log says the window the run started with, and nothing when there is none
    for env, said in (({"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "350000"}, True), ({}, False)):
        r = subprocess.run(lib_sh("TAK=true; say_models ws", strict=False), env={"PATH": "/usr/bin:/bin", **env},
                           capture_output=True, text=True, timeout=30, check=False)
        assert ("compacts a conversation at 350000 tokens" in r.stdout) == said, r.stdout + r.stderr


def test_the_records_name_the_model_a_mapped_tier_runs_on(ws):
    """A run on a gateway with models.map: the units ask for a tier (haiku), the gateway runs another model. REPORT.md's
    Models table and the dispatch records named the tier alone, so a report read later said `haiku` for a run that
    ran on another model; now they name both."""
    from tak.cli.report import reportmd
    from tak.phases.common.send import _dispatch
    from tak.run import dispatched
    assert models.runs_on(ws, "haiku") is None                                  # no map: nothing to add
    configure(ws, models={"default": {"model": "haiku"}, "map": {"haiku": "fai/Small"}})
    ws._state = None
    assert models.runs_on(ws, "claude-haiku-5-5") == "fai/Small" and models.runs_on(ws, "sonnet") is None
    _dispatch(ws, "plan", [{"id": "ROOT", "agent": "planner"}], "test")
    rec = dispatched.open_dispatches(ws)[-1]
    assert rec["models"]["ROOT"]["model"] == "haiku" and rec["models"]["ROOT"]["runs_on"] == "fai/Small"
    md = "\n".join(reportmd._models_section(ws, {"models": modeltable.table(ws)}))
    assert "| plan | planner | haiku → fai/Small |" in md


def test_the_driver_runs_at_the_configured_effort(ws, capsys, tmp_path):
    """The run scripts started the driver (`claude -p`) with a model and no effort, so it ran at the effortLevel of the
    machine's settings.json (medium in the sandbox) while the agents ran at the config's: the same command, two
    levels on two machines. Now `tak models env --driver` gives EFFORT (models.driver.effort, else
    models.default.effort, else the built-in default) and the scripts pass it as --effort."""
    import subprocess
    assert models.driver_effort(ws) == "high"                                   # nothing set: the built-in default
    assert models.validate({"driver": {"effort": "max"}}) == []
    assert models.validate({"driver": {"effort": "huge"}})[0].startswith("models.driver: unknown effort 'huge'")
    assert "only `effort`" in " ".join(models.validate({"driver": {"model": "opus"}}))
    for cfg, want in (({"default": {"effort": "max"}}, "max"),                   # Apply the reasoning level to both agents and driver.
                      ({"default": {"model": "haiku", "effort": "medium"}}, "medium"),   # --cheap
                      ({"default": {"effort": "max"}, "driver": {"effort": "low"}}, "low")):
        ws.state["config"]["models"] = cfg
        assert models.driver_effort(ws) == want
        assert modeltable.table(ws)[0] == {"phase": "*", "agent": "driver", "effort": want}
    ws.save()
    capsys.readouterr()
    main(["models", "env", "--driver", "claude-opus-5-5", "--ws", str(ws.root)])
    assert capsys.readouterr().out.splitlines() == ["MODEL=claude-opus-5-5", "EFFORT=low"]
    main(["models", "env", "--driver", "", "--ws", str(ws.root)])              # a launcher with no --model
    assert capsys.readouterr().out.splitlines() == ["EFFORT=low"]
    main(["models", "env", "--ws", str(ws.root)])                               # no launcher: tiers only
    assert capsys.readouterr().out == "\n"
    # CLAUDE_CODE_EFFORT_LEVEL wins over --effort (measured), so the scripts drop it and say so
    assert '--effort "$EFFORT"' in (ROOT / "scripts" / "translate.sh").read_text()
    r = subprocess.run(lib_sh('TAK=true; EFFORT=max; say_models ws; echo "left=${CLAUDE_CODE_EFFORT_LEVEL:-}"',
                              strict=False),
                       env={"PATH": "/usr/bin:/bin", "CLAUDE_CODE_EFFORT_LEVEL": "medium"}, capture_output=True,
                       text=True, timeout=30, check=False)
    assert "driver: effort max" in r.stdout and "CLAUDE_CODE_EFFORT_LEVEL=medium is set" in r.stdout, r.stderr
    assert r.stdout.splitlines()[-1] == "left="


CHEAP = {"default": {"model": "haiku", "effort": "medium"}, "escalate": {"model": "haiku"}, "small_leaf": None}
MAP = {"map": {"opus": "fai/Big", "sonnet": "fai/Mid", "haiku": "fai/Small"}}


def _snapshot(ws, cfg: dict) -> dict:
    """What a run of this config gets: the `tak models` table (CodeWiki's row left out: it reads the machine's own
    config) and the model and effort of units the small-leaf and retry rules pick for."""
    ws.state["config"]["models"] = cfg
    rows = {f"{r['phase']}/{r['agent']}": " ".join(r[k] for k in ("model", "effort", "runs_on") if r.get(k))
            for r in modeltable.table(ws) if r["agent"] != "codewiki"}
    def tried(p, retries):          # a unit of its own with that many tries of the phase behind it
        uid = f"tried{retries}" if retries else "u"
        while ws.attempts(p, uid) < retries:
            ws.bump_attempt(p, uid)
        return uid
    units = {f"{p}/{a}/{size}/{retries}": " ".join(for_unit(ws, p, tried(p, retries), a, size).values())
             for p, a, size, retries in (("plan", "planner", None, 0), ("scaffold", "scaffolder", None, 0),
                                         ("implement", "implementer", 500, 0), ("implement", "implementer", 50_000, 0),
                                         ("implement", "implementer", 500, 1), ("testfix", "master-fixer", None, 1))}
    return {"rows": rows, "units": units}


def test_a_claude_code_run_gets_the_models_it_got_before_the_tiers(ws):
    """The built-in block names tiers (strong, mid, cheap) and the agent program's card turns them into its names.
    Recorded before that change, on Claude Code (the kit's default card): a run's models and efforts, with no config,
    under a gateway `map` and with `--cheap`'s config, must not change by a letter. Never recorded again."""
    import json
    want = json.loads((ROOT / "tests" / "golden" / "models_claude_code.json").read_text())
    got = {k: _snapshot(ws, c) for k, c in (("default", {}), ("map", MAP), ("cheap", CHEAP))}
    assert got == want


def test_a_tier_is_named_by_the_runs_agent_program(ws, capsys):
    """Every model name of the kit was Claude's, and `validate` took no other: a run on another agent program got
    `-m claude-opus-5-5` for every agent. The kit names tiers; the run's card names each for its program, and a card
    with no names leaves the model to the program."""
    from tak.driver.programs import harness
    from tak.phases.common.send import _dispatch
    ws.state["config"]["harness"] = "fake"
    rows = [r for r in modeltable.table(ws) if r["agent"] not in ("driver", "codewiki")]
    assert {r["model"] for r in rows} == {"fake-strong", "fake-mid"}
    assert {"phase": "scaffold", "agent": "scaffolder", "model": "fake-mid", "effort": "medium"} in rows
    assert for_unit(ws, "plan", "u", "planner") == {"model": "fake-strong", "effort": "high"}
    ws.state["config"]["harness"] = "fake-stdin"                       # a card with no names
    rows = [r for r in modeltable.table(ws) if r["agent"] not in ("driver", "codewiki")]
    assert all("model" not in r and r["default"] for r in rows)
    assert models.shown(rows[0]) == "(the program's default)"
    ws.save()
    capsys.readouterr()
    main(["models", "--text", "--ws", str(ws.root)])
    assert "(the program's default)" in capsys.readouterr().out
    _dispatch(ws, "plan", [{"id": "ROOT", "agent": "planner"}], "test")
    rec = dispatched.open_dispatches(ws)[-1]
    assert rec["models"]["ROOT"] == {"agent": "planner", "effort": "high", "try": 1}     # no model to record
    assert harness.command(harness.load("fake"), ws, prompt="p", model=None).argv[3:5] == ["--ws", str(ws.root)]


def test_config_tiers_names_a_tier_and_any_name_goes_to_the_program_as_written(ws):
    """An account may not have the card's model of a tier: config `models.tiers` names it for every agent at once. A
    full name the kit has never heard of is the program's to take or refuse, not the kit's."""
    ws.state["config"]["harness"] = "fake"
    ws.state["config"]["models"] = {"tiers": {"strong": "my-big"}, "agent": {"planner": {"model": "gpt-6-luna"}}}
    assert models.validate(ws.state["config"]["models"]) == []
    assert for_unit(ws, "plan", "u", "planner")["model"] == "gpt-6-luna"
    assert for_unit(ws, "deps", "u", "dep-lister")["model"] == "my-big"         # the user's name wins
    assert for_unit(ws, "scaffold", "u", "scaffolder")["model"] == "fake-mid"   # the card's for the others
    ws.bump_attempt("scaffold", "again")
    assert for_unit(ws, "scaffold", "again", "scaffolder")["model"] == "my-big"          # escalate: strong
    ws.state["config"]["harness"] = "claude-code"
    assert for_unit(ws, "deps", "u", "dep-lister")["model"] == "my-big"
    errs = " ".join(models.validate({"tiers": {"huge": "x", "mid": "a b"}}))
    assert "models.tiers: unknown tier 'huge'" in errs and "models.tiers.mid must be a model name" in errs
    assert "models.tiers must be an object" in models.validate({"tiers": ["strong"]})[0]
    assert models.validate({"default": {"model": "opus"}, "escalate": {"model": "claude-fable-5-2"}}) == []  # as before


def test_cheap_runs_the_agents_on_the_cheap_tier_of_the_runs_agent_program(ws, tmp_path, capsys):
    """`scripts/translate.sh --cheap` set the agents' model to `haiku`, a name only Claude Code takes. It sets the tier
    `cheap` now: each program's card names it. Its --set lines are read from the script itself (scripts/lib.sh
    read_flags, the flags translate.sh reads), CodeWiki's model from the one line that names it."""
    text = (ROOT / "scripts" / "lib.sh").read_text()
    docs = re.search(r"^CHEAP_DOCS_MODEL=(\S+)$", text, re.MULTILINE)[1]
    branch = text[text.index("      --cheap)"):]
    sets = re.search(r"for kv in (.*?); do", branch, re.DOTALL)[1].replace("\\\n", " ").replace(
        "$CHEAP_DOCS_MODEL", docs).split()
    assert f"models.external.codewiki.main_model={docs}" in sets
    assert "claude-haiku" not in (ROOT / "scripts" / "translate.sh").read_text()
    assert "models.default.model=cheap" in sets and "models.escalate.model=cheap" in sets
    check = ["init", "--check", ws.state["source"], "--pair", "fake-rust", "--out", str(tmp_path / "new"),
             *[x for kv in sets for x in ("--set", kv)]]
    for card, want in (("fake", "fake-cheap"), ("claude-code", "claude-haiku-5-5")):
        capsys.readouterr()
        assert main([*check, "--set", f"harness={card}"]) == 0
        agents = [x.split() for x in capsys.readouterr().out.splitlines() if " driver " not in x and " docs " not in x]
        assert agents and {a[-2] for a in agents} == {want}, card
