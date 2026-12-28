"""tak/driver/programs/harness.py: the card of an agent program (profiles/harnesses/<name>/harness.toml), the command it gives
for one agent, the process that command is started as, and how its end is read. The fake programs are the cards
`fake` and `fake-stdin` of tests/conftest.py: one command line each (tests/helpers/agent_cli.py), no reader."""
import json
import os
import re
import subprocess
import time
from pathlib import Path

import pytest
from conftest import ROOT, configure, profiles_at
from helpers.shell import fake_bin, lib_sh, watch_tak

from tak.core import proc
from tak.core.util import PLUGIN_ROOT, TakError, read_json
from tak.driver import procs
from tak.driver.programs import claude_code, codex, ends, harness, mini, plain, usage
from tak.run import models

CARD = """[harness]
program = "agent"
args = ["run", "{prompt}"]
"""


def card_at(folder, text):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "harness.toml").write_text(text)
    return str(folder)


def wait(agent, seconds=30):
    agent.proc.wait(timeout=seconds)
    return agent


# ---------------------------------------------------------------- the card and its command
def test_the_claude_code_card_gives_the_command_of_before_the_card():
    """Argument by argument and in order: the command line written by hand before the card held it, but for
    the log of events (`stream-json`, which needs `--verbose`): an agent's log grows while it works, and says when a
    usage limit lifts. The one short question keeps the result alone."""
    c = harness.load("claude-code")
    assert (c.program, c.prompt, c.reader) == ("claude", "arg", "claude_code")
    kit = str(PLUGIN_ROOT)
    for toolset in models.TOOLS:
        assert harness.command(c, prompt="the task", model="haiku", effort="high", toolset=toolset, budget="0.32")[:2] == (
            ["claude", "-p", "the task", "--agent", f"translate-anything:{toolset}", "--model", "haiku",
             "--effort", "high", "--plugin-dir", kit, "--permission-mode", "bypassPermissions",
             "--output-format", "stream-json", "--verbose", "--max-budget-usd", "0.32", "--disallowedTools",
             "ScheduleWakeup,CronCreate"],
            None)
    # a unit with no effort, a caller with no cap on money: those two flags go, nothing else moves
    assert harness.command(c, prompt="the task", model="haiku", toolset="unit-reader").argv == [
        "claude", "-p", "the task", "--agent", "translate-anything:unit-reader", "--model", "haiku",
        "--plugin-dir", kit, "--permission-mode", "bypassPermissions", "--output-format", "stream-json", "--verbose",
        "--disallowedTools", "ScheduleWakeup,CronCreate"]
    assert harness.command(c, prompt=harness.QUESTION, model="haiku", key="probe").argv == [
        "claude", "-p", "Reply with the word ok.", "--output-format", "json", "--tools", "", "--no-session-persistence",
        "--model", "haiku"]
    assert harness.command(c, prompt=harness.QUESTION, key="probe").argv[-1] == "--no-session-persistence"


def test_the_cards_agent_files_are_the_plugins():
    """Claude Code names an agent file of a plugin `<plugin>:<file>`: the card's three tool sets are the kit's three
    agent files under the plugin's own name, the one workflows/swarm.js starts them by."""
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["name"]
    assert harness.load("claude-code").toolsets == {t: f"{plugin}:{t}" for t in models.TOOLS}
    assert all((ROOT / "agents" / f"{t}.md").is_file() for t in models.TOOLS)
    assert f"const PLUGIN = '{plugin}'" in (ROOT / "workflows" / "swarm.js").read_text()


def test_the_claude_code_card_sets_three_things_in_an_agents_environment():
    """All are facts of Claude Code about a `claude -p` of its own, and each changes what a run costs or whether it
    ends: what an agent left running is not stopped after 10 minutes, its prompt cache is the 5-minute kind (a
    `claude -p` is Claude Code's "main conversation", which a subscription gives the 1-hour kind, written at 2 times
    the input price where an agent of the Workflow route writes at 1.25), and one shell command may run an hour when
    the agent asks for it (the master of a fix loop runs the whole measure in one command). One added or taken out
    is a choice, made here too."""
    assert harness.load("claude-code").env == {"CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS": "0",
                                               "CLAUDE_CODE_PROMPT_CACHE_TTL": "5m",
                                               "BASH_MAX_TIMEOUT_MS": "3600000"}


def test_the_agent_that_owns_a_whole_job_writes_the_one_hour_kind_of_prompt_cache(ws):
    """It waits over 5 minutes on a measure it runs, with all it has read behind it, and a 5-minute cache gone is
    the whole conversation written again: the card gives its tool set the 1-hour kind, over the 5-minute kind of
    every agent. The other tool sets get nothing of their own."""
    c = harness.load("claude-code")
    assert c.toolset_env == {"unit-master": {"CLAUDE_CODE_PROMPT_CACHE_TTL": "1h"}}
    assert harness.own_env(c, ws, None, "unit-master") == {"CLAUDE_CODE_PROMPT_CACHE_TTL": "1h"}
    for toolset in ("unit-editor", "unit-writer", "unit-reader", None):
        assert harness.command(c, ws, prompt="p", model="claude-haiku-5-5", toolset=toolset).env == {}
    assert harness.load("codex").toolset_env == {} and harness.load("fake").toolset_env == {}


def test_a_group_goes_when_its_hole_has_no_value_and_a_hole_is_filled_once(ws):
    c = harness.load("fake")
    cli = str(ROOT / "tests" / "helpers" / "agent_cli.py")
    # the task holds a hole's name as plain text: filled in one pass, it stays as written
    got = harness.command(c, ws, prompt="say {model} and {ws}", model="m1", effort="low", toolset="unit-editor")
    assert got.stdin is None
    assert got.argv == [c.program, cli, "say {model} and {ws}", "--model", "m1", "--effort=low", "--ws", str(ws.root),
                        "--empty", ""]                       # no tool sets on this card: its group goes; "" stays
    assert harness.command(c, ws, prompt="p").argv == [c.program, cli, "p", "--ws", str(ws.root), "--empty", ""]
    with pytest.raises(TakError, match=r"`args` needs \{ws\}"):          # outside a group: it must have its value
        harness.command(c, prompt="p")


def test_a_card_can_name_a_file_beside_the_agents_log(ws, tmp_path, monkeypatch):
    """A program that writes what tak reads to a file of its own gets the file's place by `{log}`: the whole path of
    the log the agent is started with, however the caller wrote it."""
    c = harness.load(card_at(tmp_path / "mine", '[harness]\nprogram = "a"\nargs = ["{prompt}", "-o", "{log}.steps"]\n'))
    monkeypatch.chdir(tmp_path)
    assert harness.command(c, ws, prompt="p", log=Path("logs/A.jsonl")).argv == [
        "a", "p", "-o", str(tmp_path / "logs" / "A.jsonl.steps")]
    with pytest.raises(TakError, match=r"`args` needs \{log\}"):
        harness.command(c, ws, prompt="p")


def test_a_card_of_the_stdin_kind_gets_the_task_on_stdin(ws):
    got = harness.command(harness.load("fake-stdin"), ws, prompt="the task", model="m1")
    assert got.stdin == "the task" and "the task" not in got.argv
    assert got.argv[-2:] == ["--cwd", str(ws.root / ".scratch")]


def test_a_card_names_the_programs_model_of_each_tier_and_its_word_for_each_effort(ws):
    """The kit names its models by tier and its efforts by its five words; the card turns them into the program's. A
    card with no names leaves the tier to the program's default and takes the kit's efforts as they are."""
    fake, bare = harness.load("fake"), harness.load("fake-stdin")
    assert [harness.model_of(fake, t) for t in models.TIERS] == ["fake-strong", "fake-mid", "fake-cheap"]
    assert harness.model_of(bare, "strong") is None
    assert [harness.effort_of(fake, e) for e in models.EFFORTS] == ["low", "medium", "high", "high", "high"]
    assert harness.effort_of(bare, "max") == "max" and harness.effort_of(fake, None) is None
    assert "--effort=high" in harness.command(fake, ws, prompt="p", effort="max").argv
    assert harness.load("claude-code").efforts == {}                 # Claude Code takes the kit's words


def test_the_driver_is_started_as_the_card_starts_an_agent(ws, tmp_path):
    """The runner starts each driver run itself (scripts/translate.sh run_driver, scripts/lib.sh): its `claude -p` line
    and its environment are a second copy of the Claude Code card's. The call, read from translate.sh and run with a
    fake `claude`: the arguments are the card's for an agent with no tool set and no budget, and of the card's
    variables the driver gets only the one that keeps its workflow's agents running."""
    call = re.search(r'^ *(run_driver "\$OUT" .*?--verbose)$', (ROOT / "scripts" / "translate.sh").read_text(),
                     re.MULTILINE | re.DOTALL)[1].replace("\\\n", " ")
    seen = tmp_path / "seen.json"
    card = harness.load("claude-code")
    bin_ = fake_bin(tmp_path, {"claude": f"#!/usr/bin/env python3\nimport json, os, sys\nopen({str(seen)!r}, 'w')"
                                         ".write(json.dumps({'argv': sys.argv[1:], 'env': dict(os.environ)}))\n",
                               "tak": watch_tak()})
    out = tmp_path / "out"
    (out / ".scratch").mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if k not in card.env}
    r = subprocess.run(lib_sh(f"TAK={bin_}/tak; OUT={out}; rl={tmp_path}/out.run1-1.log; KIT={PLUGIN_ROOT}; MODEL=m1; "
                              f"EFFORT=high; ARGS='S --pair a-b '; {call}", strict=False, log="LOG: "),
                       capture_output=True, text=True, timeout=120, check=False,
                       env={**env, "PATH": f"{bin_}:{env['PATH']}"})
    got = json.loads(seen.read_text())
    want = harness.command(card, prompt="/translate-anything:translate S --pair a-b --headless", model="m1",
                           effort="high").argv
    assert got["argv"] == want[1:] and want[0] == "claude", r.stdout + r.stderr
    assert {k: v for k, v in card.env.items() if got["env"].get(k) == v} == {"CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS": "0"}
    assert not {k for k in card.env if k in got["env"]} - {"CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"}


def test_a_card_says_how_to_talk_a_review_over_in_a_session_of_its_program():
    # the words scripts/translate.sh wrote for Claude Code before they moved to its card
    assert harness.load("claude-code").session == "cd {dir} && claude, then /translate-anything:translate {args}"
    assert harness.load("codex").session.endswith("$translate-anything:translate {args}")
    assert harness.load("fake").session is None                       # none: the runner says how by hand


def test_a_card_says_all_that_is_wrong_with_it(tmp_path):
    with pytest.raises(TakError) as e:
        harness.load(card_at(tmp_path / "empty", '[harness]\nversion = ["--version"]\n'))
    assert "`program` is missing" in str(e.value) and "`args` is missing" in str(e.value)
    assert str(tmp_path / "empty" / "harness.toml") in str(e.value)
    bad = {
        'program = "a"\nargs = ["{prompt}"]\nnope = 1\n': "unknown keys ['nope']",
        'program = "a"\nargs = ["{prompt}", ["-m", "{modle}"]]\n': "unknown hole {modle}",
        'program = "a"\nargs = ["{prompt}", ["--fast"]]\n': "a group with no hole is never left out",
        'program = "a"\nargs = ["{prompt}", [["-m", "{model}"]]]\n': "`args`[1] is an argument (a string) or a group",
        'program = "a"\nargs = ["run", ["{prompt}"]]\n': 'prompt = "arg" needs a {prompt} in `args`, outside a group',
        'program = "a"\nprompt = "stdin"\nargs = ["{prompt}"]\n': 'prompt = "stdin": `args` takes no {prompt}',
        'program = "a"\nprompt = "file"\nargs = ["run"]\n': "`prompt` is one of arg, stdin",
        'program = "a"\nargs = ["{prompt}"]\nprobe = ["ask"]\n': "needs a {prompt} in `probe`",
        'program = "a"\nargs = ["{prompt}"]\nprobe = ["{prompt}", "-o", "{log}"]\n': "`probe` asks for no agent",
        'program = "a"\nargs = ["{prompt}"]\n[harness.toolsets]\nunit-painter = "x"\n': "unknown tool set `unit-painter`",
        'program = "a"\nargs = ["{prompt}"]\n[harness.toolsets]\nunit-editor = "x"\n': "`args` has no {toolset}",
        'program = "a"\nargs = ["{prompt}"]\n[harness.env]\nN = 1\n': "`env` is a table",
        'program = "a"\nargs = ["{prompt}"]\n[harness.toolset_env]\nunit-master = "A=1"\n': "`toolset_env` is a table",
        'program = "a"\nargs = ["{prompt}"]\n[harness.toolset_env.unit-master]\n"A;B" = "1"\n':
            "`toolset_env` is a table",
        'program = "a"\nargs = ["{prompt}"]\n[harness.toolset_env.unit-painter]\nA = "1"\n':
            "toolset_env: unknown tool set `unit-painter`",
        'program = "a"\nargs = ["{prompt}"]\n[harness.nicknames]\nbig = 1\n': "`nicknames` is a table",
        'program = "a"\nargs = ["{prompt}"]\n[harness.nicknames]\nbig = "A;B"\n': "`nicknames` is a table",
        'program = "a"\nargs = ["{prompt}"]\ncompact_window = 350000\n': "`compact_window` is the name of the variable",
        'program = "a"\nargs = ["{prompt}"]\ncompact_window = "A B"\n': "`compact_window` is the name of the variable",
        'program = "a"\nargs = ["{prompt}"]\nmap_unset = "A"\n': "`map_unset` is an array of the names",
        'program = "a"\nargs = ["{prompt}"]\nmap_unset = ["A", "B=1"]\n': "`map_unset` is an array of the names",
        'program = "a"\nargs = ["{prompt}"]\nreader = "nobody"\n': "there is no tak/driver/programs/nobody.py",
        'program = "a"\nargs = ["{prompt}"]\nreader = "usage"\n': "has no agent_end, answered",
        'program = "a"\nargs = []\n': "`args` is a non-empty array",
        'program = "a"\nargs = ["{prompt}"]\n[harness.models]\nopus = "x"\n': "models: unknown tier `opus`",
        'program = "a"\nargs = ["{prompt}"]\n[harness.models]\nstrong = "a b"\n': "`models` is a table of tier",
        'program = "a"\nargs = ["{prompt}"]\n[harness.efforts]\nlow = "l"\nhuge = "h"\n':
            "`huge` is not one, `medium` is missing",
        'program = "a"\nargs = ["{prompt}"]\nlogin = "status"\n': "`login` is an array of arguments",
        'program = "a"\nargs = ["{prompt}"]\ntested = "latest"\n': "`tested` is the program's version",
        'program = "a"\nargs = ["{prompt}"]\nsession = 1\n': "`session` is a string",
        'program = "a"\nargs = ["{prompt}"]\nsession = "cd {dir} && x {ws}"\n': "session: unknown holes ['ws']",
        'program = "a"\nargs = ["{prompt}"]\nprocess = "my agent"\n': "`process` is the name the program's process has",
        'program = "a"\nargs = ["{prompt}"]\nprocess = "a-name-too-long-"\n': "at most 15 characters",
    }
    for i, (text, why) in enumerate(bad.items()):
        with pytest.raises(TakError) as e:
            harness.load(card_at(tmp_path / f"bad{i}", "[harness]\n" + text))
        assert why in str(e.value), (text, str(e.value))
    with pytest.raises(TakError, match="it has no .harness. table"):
        harness.load(card_at(tmp_path / "none", "[agent]\nprogram = 1\n"))


def test_a_card_is_a_name_of_the_kit_or_a_folder_of_ones_own(tmp_path, monkeypatch):
    with pytest.raises(TakError) as e:
        harness.load("nobody")
    assert "no card `nobody`" in str(e.value) and "claude-code" in str(e.value)       # the cards the kit has
    with pytest.raises(TakError, match="no harness.toml in"):
        harness.load(str(tmp_path / "missing"))
    c = harness.load(card_at(tmp_path / "mine", CARD))
    assert (c.name, c.program, c.reader, c.args) == ("mine", "agent", "plain", ("run", "{prompt}"))
    monkeypatch.chdir(tmp_path)
    assert harness.norm("./mine") == str(tmp_path / "mine") and harness.norm("claude-code") == "claude-code"
    for v in ("", None, 3):
        with pytest.raises(TakError, match="harness is the name of a folder"):
            harness.norm(v)


def test_every_card_of_the_kit_can_be_used_and_every_reader_has_the_plain_readers_functions():
    profiles_at(ROOT / "profiles")
    assert harness.DEFAULT in harness.names() and harness.DRIVER in harness.names()
    for name in harness.names():
        c = harness.load(name)
        assert all(callable(getattr(harness.reader(c), f)) for f in harness.READER_FUNCS), name
    for f in harness.READER_FUNCS:
        assert callable(getattr(plain, f)) and callable(getattr(claude_code, f))


# ---------------------------------------------------------------- one agent, a process of its own
def test_a_card_with_one_command_line_starts_an_agent_and_its_exit_code_is_its_end(ws, tmp_path, monkeypatch):
    c = harness.load("fake")
    assert c.reader == "plain"
    monkeypatch.setenv("AGENT_REC", str(tmp_path / "rec.json"))
    monkeypatch.setenv("AGENT_SAY", "some words")
    monkeypatch.setenv("TAK_DRIVER_LOG", "/a/driver.log")                  # a driver's mark: not the agent's to change
    log = tmp_path / "logs" / "a.log"
    t0 = time.time()
    a = wait(harness.start(ws, c, harness.command(c, ws, prompt="the task", model="m1"), log=log, run_id="swarm-7"))
    rec = read_json(tmp_path / "rec.json")
    assert rec["argv"][:3] == ["the task", "--model", "m1"] and rec["stdin"] == ""
    assert rec["cwd"] == str(ws.root / ".scratch") and rec["own_session"]
    assert rec["env"] == {"TMPDIR": str(ws.root / ".scratch" / "tmp"), "TAK_DRIVER_RUN": "swarm-7",
                          "TAK_AGENT_LOG": str(log), "TAK_DRIVER_LOG": "/a/driver.log", "FAKE_CARD_VAR": None,
                          "ANTHROPIC_DEFAULT_HAIKU_MODEL": None, "TAK_PLUGIN_ROOT": None, "FAKE_SMALL_MODEL": None,
                          "FAKE_WINDOW": None, "FAKE_ONE_MODEL": None}
    assert log.read_text() == "some words\n" and (tmp_path / "logs" / "a.log.err").read_text() == ""
    e = harness.end(c, a)
    assert (e["state"], e["end"], e["error"], e["status"], e["usage"]) == ("done", "success", None, None, None)
    assert t0 * 1000 - 1000 <= e["startedAt"] <= e["lastProgressAt"] <= time.time() * 1000 + 1000
    from tak.driver import dispatch
    assert dispatch.ended(e)                                               # the shape a dispatch is closed from
    # an exit code that is not 0, and a caller that stopped waiting
    monkeypatch.setenv("AGENT_EXIT", "3")
    b = wait(harness.start(ws, c, harness.command(c, ws, prompt="p"), log=tmp_path / "b.log", run_id="swarm-7"))
    e = harness.end(c, b)
    assert (e["state"], e["end"]) == ("failed", "exit 3") and not dispatch.ended(e)
    assert harness.end(c, b, timed_out=True)["end"] == "timeout"


def test_what_an_agent_starts_runs_on_the_agents_own_model(ws):
    """The card names the program's short model names and the variable behind each. An agent that may start agents
    (the tool set unit-master) gets every one pointed at its own model: without it, the agent that owned a fix loop on a
    cheap model started a sub agent with the model `opus`, which then spent most of the loop's money."""
    c = harness.load("claude-code")
    names = {"ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL",
             "ANTHROPIC_DEFAULT_FABLE_MODEL"}
    assert set(c.nicknames.values()) == names
    assert harness.own_model(c, ws, "claude-haiku-5-5", "unit-master") == dict.fromkeys(names, "claude-haiku-5-5")
    assert harness.command(c, ws, prompt="p", model="claude-haiku-5-5", toolset="unit-master").env \
        == {**dict.fromkeys(names, "claude-haiku-5-5"), **c.toolset_env["unit-master"]}
    # an agent that starts none keeps the program's own small calls where they are
    for toolset in ("unit-editor", "unit-writer", "unit-reader", None):
        assert harness.own_model(c, ws, "claude-haiku-5-5", toolset) == {}
    # no name to point at: the program's default model, or a short name itself (the API takes no short name)
    assert harness.own_model(c, ws, None, "unit-master") == {}
    assert harness.own_model(c, ws, "opus", "unit-master") == {}
    # under a gateway map the agent's model is a tier: the name is the model the map gives it
    configure(ws, models={"map": {"haiku": "gw-small"}})
    assert harness.own_model(c, ws, "haiku", "unit-master") == dict.fromkeys(names, "gw-small")
    assert harness.own_model(c, ws, "sonnet", "unit-master") == {}             # a tier the map does not name
    # a card with no such table (a program the kit knows no short names of) changes nothing
    assert harness.own_model(harness.load("fake"), ws, "m1", "unit-master") == {}


def test_the_agents_own_model_is_set_after_the_runs_map(ws, tmp_path, monkeypatch):
    """The map points the short name `haiku` at a gateway model for every agent. For the agent that may start
    agents and runs on the map's `opus`, `haiku` means its own model too: its variables come after the map's."""
    configure(ws, models={"map": {"haiku": "gw-small", "opus": "gw-big"}})
    text = harness.load("fake").path.read_text() + '[harness.nicknames]\nhaiku = "ANTHROPIC_DEFAULT_HAIKU_MODEL"\n'
    c = harness.load(card_at(tmp_path / "mine", text))
    monkeypatch.setenv("AGENT_REC", str(tmp_path / "rec.json"))
    wait(harness.start(ws, c, harness.command(c, ws, prompt="p", model="opus", toolset="unit-master"),
                       log=tmp_path / "a.log", run_id="r"))
    assert read_json(tmp_path / "rec.json")["env"]["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "gw-big"
    wait(harness.start(ws, c, harness.command(c, ws, prompt="p", model="opus", toolset="unit-editor"),
                       log=tmp_path / "b.log", run_id="r"))
    assert read_json(tmp_path / "rec.json")["env"]["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "gw-small"


def test_the_runs_models_reach_a_program_by_the_variables_its_card_names(ws, tmp_path, monkeypatch):
    """Config `models.map` and `models.compact_window` were written as three variables of Claude Code's for the
    agents of every program (tak/run/models.py named them), so a Codex agent got lines that mean nothing to it and a
    program with a variable of its own needed a change of the kit. The card names them now: the short names'
    variables (`nicknames`), the one of the compact window, the ones a map unsets."""
    c = harness.load("claude-code")
    assert (c.compact_window, c.map_unset) == ("CLAUDE_CODE_AUTO_COMPACT_WINDOW", ("CLAUDE_CODE_SUBAGENT_MODEL",))
    assert (harness.load("codex").compact_window, harness.load("codex").map_unset) == (None, ())
    configure(ws, models={"compact_window": 350000})
    assert harness.models_env(c, ws) == ["export CLAUDE_CODE_AUTO_COMPACT_WINDOW=350000"]       # no map: no unset
    configure(ws, models={"map": {"haiku": "gw small", "opus": "gw-big"}, "compact_window": 350000})
    ws._state = None
    assert harness.models_env(c, ws) == [
        "export ANTHROPIC_DEFAULT_HAIKU_MODEL='gw small'", "export ANTHROPIC_DEFAULT_OPUS_MODEL=gw-big",
        "unset CLAUDE_CODE_SUBAGENT_MODEL", "export CLAUDE_CODE_AUTO_COMPACT_WINDOW=350000"]
    # a card of one's own, with names of its own; `opus` has no variable there: no line
    text = harness.load("fake").path.read_text().replace(
        "[harness.models]", 'compact_window = "FAKE_WINDOW"\nmap_unset = ["FAKE_ONE_MODEL"]\n[harness.models]') \
        + '[harness.nicknames]\nhaiku = "FAKE_SMALL_MODEL"\n'
    mine = harness.load(card_at(tmp_path / "mine", text))
    assert harness.models_env(mine, ws) == ["export FAKE_SMALL_MODEL='gw small'", "unset FAKE_ONE_MODEL",
                                            "export FAKE_WINDOW=350000"]
    monkeypatch.setenv("AGENT_REC", str(tmp_path / "rec.json"))
    monkeypatch.setenv("FAKE_ONE_MODEL", "one-for-all")
    wait(harness.start(ws, mine, harness.command(mine, ws, prompt="p"), log=tmp_path / "a.log", run_id="r"))
    env = read_json(tmp_path / "rec.json")["env"]
    assert (env["FAKE_SMALL_MODEL"], env["FAKE_WINDOW"], env["FAKE_ONE_MODEL"]) == ("gw small", "350000", None)
    assert env["ANTHROPIC_DEFAULT_HAIKU_MODEL"] is None                   # Claude Code's: not this program's
    # a card that names none: the agent's environment is left as it is
    fake = harness.load("fake")
    assert harness.models_env(fake, ws) == []
    wait(harness.start(ws, fake, harness.command(fake, ws, prompt="p"), log=tmp_path / "b.log", run_id="r"))
    env = read_json(tmp_path / "rec.json")["env"]
    assert (env["FAKE_SMALL_MODEL"], env["FAKE_WINDOW"], env["FAKE_ONE_MODEL"]) == (None, None, "one-for-all")
    assert env["ANTHROPIC_DEFAULT_HAIKU_MODEL"] is None


def test_the_agent_has_the_cards_variables_the_runs_tools_and_its_model_map(ws, tmp_path, monkeypatch):
    from tak.run import env
    tools = tmp_path / "prefix-bin"
    tools.mkdir()
    env.book_path(ws).parent.mkdir(parents=True, exist_ok=True)
    env.book_path(ws).write_text(json.dumps({"path": [str(tools)], "vars": {}, "tools": {}}))
    configure(ws, models={"map": {"haiku": "gw-small"}})
    text = harness.load("fake").path.read_text() + ('[harness.env]\nFAKE_CARD_VAR = "from the card"\n'
                                                    '[harness.nicknames]\nhaiku = "FAKE_SMALL_MODEL"\n')
    c = harness.load(card_at(tmp_path / "mine", text))
    monkeypatch.setenv("AGENT_REC", str(tmp_path / "rec.json"))
    # a PATH with no tak on it, as a person's shell has: the task says "run `tak brief ...`" all the same
    monkeypatch.setenv("PATH", os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep)
                                                if not (Path(p) / "tak").exists()))
    wait(harness.start(ws, c, harness.command(c, ws, prompt="p"), log=tmp_path / "a.log", run_id="r"))
    rec = read_json(tmp_path / "rec.json")
    assert rec["path"][0] == str(tools)                    # env.sh is written from the book just before
    assert rec["tak"] == str(PLUGIN_ROOT / "bin" / "tak")  # the kit's, whatever the program
    assert rec["path"].index(str(PLUGIN_ROOT / "bin")) > rec["path"].index(str(tools))
    assert rec["env"]["FAKE_CARD_VAR"] == "from the card" and rec["env"]["FAKE_SMALL_MODEL"] == "gw-small"
    # an agent of a tool set the card gives variables of its own has them over the card's; another has the card's
    own = text + '[harness.toolset_env.unit-master]\nFAKE_CARD_VAR = "the master\'s"\n'
    c = harness.load(card_at(tmp_path / "own", own))
    for toolset, want in (("unit-master", "the master's"), ("unit-editor", "from the card")):
        wait(harness.start(ws, c, harness.command(c, ws, prompt="p", toolset=toolset), log=tmp_path / "b.log",
                           run_id="r"))
        assert read_json(tmp_path / "rec.json")["env"]["FAKE_CARD_VAR"] == want


def test_an_agent_s_git_does_not_climb_out_of_the_workspace(tmp_path, monkeypatch):
    """A workspace that lies inside another git repo: from a folder with no repo of its own, an agent's git finds
    none (and so commits nowhere), not the repo above; the target repo, and a repo beside the workspace, are found
    as ever."""
    import shutil as sh
    import subprocess

    from conftest import FIX

    import tak.run.ws as mws
    from tak.cli import main
    outer = tmp_path / "outer"
    sh.copytree(FIX / "tiny-c", outer / "tiny-c")
    for d in (outer, outer / "tiny-c"):
        subprocess.run(["git", "init", "-q", str(d)], check=True)
    assert main(["init", str(outer / "tiny-c"), "--pair", "fake-rust", "--out", str(outer / "out")]) == 0
    ws = mws.Workspace(outer / "out")
    (ws.root / ".scratch" / "k").mkdir(parents=True)
    (outer / "tiny-c" / "sub").mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", "/somewhere/else")        # a person's own: kept
    monkeypatch.setenv("AGENT_REC", str(tmp_path / "rec.json"))
    monkeypatch.setenv("AGENT_GIT", os.pathsep.join([".", "k", "../target", "../../tiny-c/sub"]))
    c = harness.load("fake")
    wait(harness.start(ws, c, harness.command(c, ws, prompt="p"), log=tmp_path / "a.log", run_id="r"))
    assert read_json(tmp_path / "rec.json")["repos"] == {
        ".": None, "k": None, "../target": str(ws.target.resolve()), "../../tiny-c/sub": str((outer / "tiny-c").resolve())}
    assert os.environ["GIT_CEILING_DIRECTORIES"] == "/somewhere/else"       # the caller's own environment is as it was
    # without it, the same folder climbs into the repo the workspace lies in
    up = subprocess.run(["git", "-C", str(ws.root / ".scratch" / "k"), "rev-parse", "--show-toplevel"],
                        capture_output=True, text=True, check=False, env={"PATH": os.environ["PATH"]})
    assert up.stdout.strip() == str(outer.resolve())


def test_the_task_goes_to_stdin_when_the_card_says_so(ws, tmp_path, monkeypatch):
    c = harness.load("fake-stdin")
    monkeypatch.setenv("AGENT_REC", str(tmp_path / "rec.json"))
    a = wait(harness.start(ws, c, harness.command(c, ws, prompt="the task\nin two lines"), log=tmp_path / "a.log",
                           run_id="r"))
    rec = read_json(tmp_path / "rec.json")
    assert rec["stdin"] == "the task\nin two lines" and rec["argv"] == ["--cwd", str(ws.root / ".scratch")]
    assert harness.end(c, a)["state"] == "done"


@pytest.mark.skipif(not procs.PROC.is_dir(), reason="the mark is read from /proc")
def test_what_an_agent_left_running_is_found_by_its_mark(ws, tmp_path, monkeypatch):
    """An agent starts a command that outlives it and leaves its session (`nohup ... &`): stopping the agent's
    session does not reach it; the mark in its environment does, by the agent's log or by the folder of the logs."""
    c = harness.load("fake")
    monkeypatch.setenv("AGENT_REC", str(tmp_path / "rec.json"))
    monkeypatch.setenv("AGENT_LEAVE", "1")
    a = wait(harness.start(ws, c, harness.command(c, ws, prompt="p"), log=tmp_path / "logs" / "a.log", run_id="r"))
    left = read_json(tmp_path / "rec.json")["left"]
    try:
        assert proc.alive(left) and left not in procs.in_session(a.proc.pid)
        assert left not in (procs.marked(str(tmp_path / "other")) or [])
        got = procs.sweep(marker=str(tmp_path / "logs") + os.sep, grace=2)
        assert [x["pid"] for x in got["killed"]] == [left] and got["marks_read"]
        assert not proc.alive(left)
    finally:
        procs.stop([left], grace=0)


@pytest.mark.skipif(not procs.PROC.is_dir(), reason="the mark is read from /proc")
def test_an_agent_does_not_carry_the_kits_mark(ws, tmp_path, monkeypatch):
    """The starter is a tak command (a job, with TAK_PLUGIN_ROOT, bin/tak's mark of the kit's own processes). Its
    agent, and what the agent starts, must not have it: when tak removes a folder it first stops every process of the
    kit standing in it (util.stop_inside), and an agent that stood there is no process of the kit's to stop."""
    from tak.core import util
    c = harness.load("fake")
    monkeypatch.setenv(util.KIT_MARK, str(PLUGIN_ROOT))
    monkeypatch.setenv("AGENT_REC", str(tmp_path / "rec.json"))
    monkeypatch.setenv("AGENT_LEAVE", "1")
    wait(harness.start(ws, c, harness.command(c, ws, prompt="p"), log=tmp_path / "a.log", run_id="r"))
    rec = read_json(tmp_path / "rec.json")
    try:
        assert rec["env"][util.KIT_MARK] is None
        assert util.stop_inside(ws.root / ".scratch") == [] and proc.alive(rec["left"])
    finally:
        procs.stop([rec["left"]], grace=0)


# ---------------------------------------------------------------- the readers
def test_the_plain_reader_knows_the_exit_code_alone(tmp_path):
    assert plain.agent_end(tmp_path / "none.log", 0) == {"end": "success", "error": None, "status": None}
    assert plain.agent_end(tmp_path / "none.log", -15)["end"] == "exit -15"
    assert plain.agent_end(tmp_path / "none.log", None)["end"] == "no exit code"
    assert plain.answered("anything", 0) and not plain.answered('{"is_error": false}', 1)


def test_claude_codes_result_is_read_alone_or_last_of_a_log_of_events(tmp_path):
    """`--output-format json` prints the result alone; `stream-json` a line per event with the result last: the card
    may ask for either, the reader reads both."""
    res = {"type": "result", "subtype": "success", "is_error": False, "result": "done", "total_cost_usd": 0.03,
           "num_turns": 4, "duration_ms": 120000}
    want = {"end": "success", "error": None, "status": None, "cost": 0.03, "turns": 4, "ms": 120000, "reset_at": 0}
    log = tmp_path / "a.log"
    log.write_text(json.dumps(res))
    assert claude_code.agent_end(log, 0) == want
    log.write_text(json.dumps({k: v for k, v in res.items() if k != "type"}, indent=1))     # one record, many lines
    assert claude_code.agent_end(log, 0) == want
    log.write_text("\n".join(json.dumps(x) for x in (
        {"type": "system", "subtype": "init"}, {"type": "result", "subtype": "error_max_turns"},
        {"type": "assistant"}, res)) + "\n")
    assert claude_code.agent_end(log, 0) == want
    log.write_text(json.dumps([{"type": "system", "subtype": "init"}, res]))               # the events as one list
    assert claude_code.agent_end(log, 0) == want
    # its own word for an end that is no success; a turn that ended on the API is no success whatever its subtype
    log.write_text(json.dumps({"type": "result", "subtype": "error_max_budget_usd", "total_cost_usd": 0.32}))
    assert claude_code.agent_end(log, 1)["end"] == "error_max_budget_usd"
    log.write_text(json.dumps({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 529,
                               "result": "API Error: 529 overloaded"}))
    e = claude_code.agent_end(log, 1)
    assert (e["end"], e["error"], e["status"]) == ("error", "API Error: 529 overloaded", 529)
    for text in ("", "not json", "[1, 2]"):
        log.write_text(text)
        assert claude_code.agent_end(log, 1)["end"] == "no result"
    assert claude_code.agent_end(tmp_path / "none.log", None)["end"] == "no result"


def test_a_usage_limit_in_an_agents_log_of_events_gives_its_reset_time(tmp_path):
    """A log of events (`stream-json`) says when a usage limit the agent hit lifts: what the starter waits for before
    it starts the agents that limit cut. Sorted by the providers' cards as a limit (a 429), not as an outage."""
    from tak.driver.programs import ends
    log = tmp_path / "a.jsonl"
    log.write_text("\n".join(json.dumps(x) for x in (
        {"type": "system", "subtype": "init"},
        {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": 1700009999}},
        {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1700001000}},
        {"type": "result", "subtype": "success", "is_error": True, "api_error": "usage_limit_reached",
         "result": "You've hit your limit"})) + "\n")
    e = claude_code.agent_end(log, 1)
    assert (e["end"], e["status"], e["reset_at"]) == ("error", 429, 1700001000)
    assert ends.kind(e["error"], e["status"]) == "session_limit"
    assert claude_code.run_end(log)["reset_at"] == 1700001000          # the driver's log, read the same way


# ---------------------------------------------------------------- tokens and cost
AGENT_LOG = ROOT / "tests" / "driver" / "logs" / "claude-code-agent.jsonl"    # a real `claude -p` agent's, cut down
HAIKU = {"in": 10, "cw5m": 0, "cw1h": 6009, "cr": 179210, "out": 2291}


def test_claude_codes_usage_is_what_its_result_counted_per_model():
    u = claude_code.usage(AGENT_LOG)
    assert u == {"models": {"claude-haiku-5-5": {"tokens": HAIKU, "cost_usd": 0.004140400000000001, "basis": "list"}},
                 "cost_usd": 0.004140400000000001, "version": "2.1.325", "turns": 5, "api_ms": 14023, "ended": True}


def test_a_stopped_claude_agent_is_counted_from_its_transcript_else_its_log(tmp_path, monkeypatch):
    """No result: the agent was stopped. Its log's lines carry the output counted while each message streamed, far
    short of the message's own (30 here against 2,291): Claude Code's transcript of the session has the final count."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    lines = [json.loads(x) for x in AGENT_LOG.read_text().splitlines()]
    log = tmp_path / "a.jsonl"
    log.write_text("".join(json.dumps(d) + "\n" for d in lines if d["type"] != "result"))
    u = claude_code.usage(log)
    assert (u["ended"], u["cost_usd"], u["turns"], u["version"]) == (False, None, None, "2.1.325")
    assert u["models"]["claude-haiku-5-5"]["tokens"] == {**HAIKU, "out": 30}
    final = [{**d, "message": {**d["message"], "usage": {**d["message"]["usage"], "output_tokens": 400}}}
             for d in lines if d["type"] == "assistant"]
    t = tmp_path / "claude" / "projects" / "-some-folder" / f"{lines[0]['session_id']}.jsonl"
    t.parent.mkdir(parents=True)
    t.write_text("".join(json.dumps(d) + "\n" for d in final))
    assert claude_code.usage(log)["models"]["claude-haiku-5-5"]["tokens"] == {**HAIKU, "out": 5 * 400}
    assert claude_code.usage(tmp_path / "none.jsonl")["models"] == {}           # never started: nothing spent


def test_a_cost_claude_code_has_no_price_for_is_marked(tmp_path):
    d = json.loads(AGENT_LOG.read_text().splitlines()[-1])
    d["modelUsage"] = {"fai/Other-Model": {**d["modelUsage"]["claude-haiku-5-5"], "costBasis": "unknown"}}
    log = tmp_path / "a.jsonl"
    log.write_text(json.dumps(d) + "\n")
    assert claude_code.usage(log)["models"]["fai/Other-Model"]["basis"] == "unknown"


def test_counts_with_the_cache_inside_the_input_are_turned_to_the_run_logs_shape():
    """Codex counts the input read from its cache inside `input_tokens` (one turn of a real `codex exec --json`)."""
    from tak.driver.programs import usage
    assert usage.inclusive(35914, 31488, 0, 41) == {"in": 4426, "cw5m": 0, "cw1h": 0, "cr": 31488, "out": 41}
    assert usage.inclusive(10, 30) == usage.shape(cr=30)          # never below 0
    assert usage.add(usage.shape(out=1), None) == usage.shape(out=1)


def test_a_reader_with_no_usage_is_refused_and_a_log_it_cannot_read_gives_none(tmp_path, monkeypatch):
    assert plain.usage(tmp_path / "none.log") is None
    c = harness.load("fake-claude")

    def broken(log):
        raise ValueError("a log of another shape")
    monkeypatch.setattr(claude_code, "usage", broken)
    assert harness.usage(c, tmp_path / "a.log") is None
    monkeypatch.delattr(plain, "usage")
    with pytest.raises(TakError, match="tak/driver/programs/plain.py has no usage"):
        harness.load(card_at(tmp_path / "c", '[harness]\nprogram = "a"\nargs = ["{prompt}"]\nreader = "plain"\n'))


# ---------------------------------------------------------------- the one short question
def test_the_probe_asks_by_the_card_and_its_reader_judges(tmp_path, monkeypatch):
    c = harness.load("fake-stdin")                         # no reader: the exit code is the answer
    monkeypatch.setenv("AGENT_REC", str(tmp_path / "rec.json"))
    assert harness.probe(c, "m1") is True
    rec = read_json(tmp_path / "rec.json")
    assert rec["argv"] == ["--probe"] and rec["stdin"] == harness.QUESTION
    monkeypatch.setenv("AGENT_EXIT", "1")
    assert harness.probe(c) is False
    assert harness.probe(harness.load("fake")) is True     # a card with no `probe` cannot ask: the next agent shows
    gone = harness.load(card_at(tmp_path / "gone", '[harness]\nprogram = "no-such-program-x"\nargs = ["{prompt}"]\n'
                                                     'probe = ["{prompt}"]\n'))
    assert harness.probe(gone) is False


def test_the_version_is_the_first_line_the_program_prints(tmp_path):
    prog = tmp_path / "agent"
    prog.write_text("#!/bin/sh\necho '9.8.7 (Some Agent)'\necho more\n")
    prog.chmod(0o755)
    text = f'[harness]\nprogram = {json.dumps(str(prog))}\nargs = ["{{prompt}}"]\n'
    assert harness.version(harness.load(card_at(tmp_path / "a", text + 'version = ["--version"]\n'))) == "9.8.7 (Some Agent)"
    assert harness.version(harness.load(card_at(tmp_path / "b", text))) is None            # the card gives no way
    assert harness.version(harness.load(card_at(tmp_path / "c", CARD + 'version = ["-v"]\n'))) is None   # not there


def test_a_version_older_than_the_one_the_card_was_tried_with_is_told_by_its_numbers(tmp_path):
    """Each program prints its version its own way; the numbers are compared as numbers (0.99 is older than 0.170)."""
    c = harness.load(card_at(tmp_path / "a", CARD + 'tested = "0.170.0"\n'))
    assert harness.older(c, "codex-cli 0.99.2") is True
    assert harness.older(c, "codex-cli 0.170.0") is False and harness.older(c, "1.0 (Some Agent)") is False
    assert harness.older(c, None) is None and harness.older(c, "no number here") is None
    assert harness.older(harness.load(card_at(tmp_path / "b", CARD)), "0.1.0") is None      # tried with nothing
    assert (c.login, harness.logged_in(c)) == ((), None)                                       # no way to ask


# ---------------------------------------------------------------- Codex: its card and its reader, on its real logs
LOGS = ROOT / "tests" / "driver" / "logs"


# the kit's guard as Codex's hook: a hook given by -c runs only when Codex is told not to wait for a person to trust it
HOOK = ["--dangerously-bypass-hook-trust", "-c", ("hooks.PreToolUse=[{matcher=\"*\",hooks=[{type=\"command\","
                                                  f"command=\"python3 '{PLUGIN_ROOT}/hooks/guard.py'\"}}]}}]")]


def test_the_codex_card_gives_codex_exec_with_its_flags(ws):
    """What was tried by hand on Codex 0.170.0: in the run's scratch folder, the sandbox off (`workspace-write` blocks
    a build's cache under the home folder), the effort by Codex's config key, the task last after `--`. No tool sets
    and no cap on money: those holes are not in its arguments. The kit's tiers are Codex's models."""
    c = harness.load("codex")
    assert (c.program, c.prompt, c.reader, c.login, c.tested) == ("codex", "arg", "codex", ("login", "status"), "0.170.0")
    here = str(harness.cwd(ws))
    assert harness.command(c, ws, prompt="the task", model="gpt-6-luna", effort="xhigh", toolset="unit-reader",
                           budget="0.3")[:2] == (
        ["codex", "exec", "--json", "--skip-git-repo-check", "-C", here, "--dangerously-bypass-approvals-and-sandbox",
         *HOOK, "-m", "gpt-6-luna", "-c", 'model_reasoning_effort="xhigh"', "--", "the task"], None)
    # no model (a tier the card has no name for), no effort: those flags go, nothing else moves
    assert harness.command(c, ws, prompt="the task").argv == [
        "codex", "exec", "--json", "--skip-git-repo-check", "-C", here, "--dangerously-bypass-approvals-and-sandbox",
        *HOOK, "--", "the task"]
    assert harness.command(c, prompt=harness.QUESTION, key="probe").argv == [
        "codex", "exec", "--json", "--ephemeral", "--skip-git-repo-check", "-s", "read-only", "--",
        "Reply with the word ok."]
    assert c.models == {"strong": "gpt-6.2-astra", "mid": "gpt-6.2-sol", "cheap": "gpt-6-luna"}
    assert (c.efforts, c.toolsets) == ({}, {})


def test_codexs_answer_is_a_completed_turn_and_its_tokens_take_the_cache_out_of_the_input():
    ok, work = LOGS / "codex-ok.jsonl", LOGS / "codex-work.jsonl"
    assert codex.agent_end(ok, 0) == {"end": "success", "error": None, "status": None, "turns": 1}
    assert codex.answered(ok.read_text(), 0) and not codex.answered(ok.read_text(), 1)
    u = codex.usage(work)
    assert u["models"] == {None: {"tokens": usage.inclusive(91471, 82176, 0, 584), "cost_usd": None, "basis": None}}
    assert u["models"][None]["tokens"] == {"in": 9295, "cw5m": 0, "cw1h": 0, "cr": 82176, "out": 584}
    assert (u["cost_usd"], u["turns"], u["ended"]) == (None, 1, True)


def test_codexs_errors_are_its_failed_turns_sorted_by_its_card():
    """The `error` lines before a turn ends are Codex asking again; the `turn.failed` line is its last word. A model
    the account lacks and no login are refused (the run stops); no network is the API down (the run waits)."""
    seen = {"codex-bad-model.jsonl": ("The 'no-such-model' model is not supported", "refused"),
            "codex-no-login.jsonl": ("unexpected status 401 Unauthorized", "refused"),
            "codex-no-network.jsonl": ("workspace routing discovery failed", "gateway_down")}
    for name, (words, kind) in seen.items():
        e = codex.agent_end(LOGS / name, 1)
        assert e["end"] == "error" and e["error"].startswith(words) and "Reconnecting" not in e["error"], name
        assert ends.kind(e["error"], e["status"]) == kind, name
        assert codex.usage(LOGS / name) is None and not codex.answered((LOGS / name).read_text(), 1)
    assert ends.kind("Bash failed: exit 1") is None                       # an agent's own words: no API end


def test_a_codex_agent_stopped_mid_turn_has_no_result_and_is_not_measured(tmp_path):
    killed = LOGS / "codex-killed.jsonl"
    assert codex.agent_end(killed, None)["end"] == "no result" and codex.agent_end(killed, -15)["end"] == "exit -15"
    assert codex.usage(killed) is None
    # an error code with an `error` line but no turn: its last words
    log = tmp_path / "log.jsonl"
    log.write_text('{"type":"error","message":"Reconnecting... 1/5 (x)"}\n{"type":"error","message":"gave up"}\n')
    assert codex.agent_end(log, 1)["error"] == "gave up" and codex.agent_end(log, None)["end"] == "no result"
    assert codex.agent_end(tmp_path / "none.jsonl", 2)["end"] == "exit 2"


def test_a_readers_calls_are_what_its_log_says_and_none_for_what_it_does_not(ws, tmp_path):
    """How an agent's calls went (the models that answered, the tools called and failed, the context compactions), for
    the run log's rows of a run with no driver: counted from each program's own log, and None for what that log does
    not say, so the report reads "not measured" there and never 0."""
    c = claude_code.calls(AGENT_LOG)                    # a message is written again as it streams: once per id
    # (this log was cut down by hand: its four tool calls kept neither their name nor their id)
    assert c == {"answered": {"claude-haiku-5-5": 5}, "tools": {"?": 4}, "tool_errors": 0, "compactions": 0}
    log = tmp_path / "log.jsonl"
    use = {"type": "assistant", "message": {"id": "m1", "model": "claude-x", "content": [
        {"type": "tool_use", "id": "t1", "name": "Edit", "input": {}}]}}
    log.write_text("\n".join(json.dumps(d) for d in [
        use, use,                                                               # the same message, written twice
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": True}]}},
        {"type": "system", "subtype": "compact_boundary", "compact_metadata": {"trigger": "auto", "pre_tokens": 9}},
        {"type": "assistant", "message": {"id": "m2", "model": "<synthetic>", "content": [{"type": "text"}]}}]))
    assert claude_code.calls(log) == {"answered": {"claude-x": 1}, "tools": {"Edit": 1}, "tool_errors": 1,
                                      "compactions": 1}
    # Codex: each completed item that is not the agent's words; its log names no model and no compaction
    assert codex.calls(LOGS / "codex-work.jsonl") == {"answered": None, "tools": {"command_execution": 3},
                                                      "tool_errors": 0, "compactions": None}
    assert codex.calls(LOGS / "codex-edit.jsonl")["tools"] == {"command_execution": 1, "file_change": 1}
    assert codex.calls(LOGS / "codex-killed.jsonl")["tools"] == {}       # its one command had not ended
    log.write_text("\n".join(json.dumps({"type": "item.completed", "item": it}) for it in [
        {"type": "command_execution", "command": "false", "exit_code": 1, "status": "failed"},
        {"type": "command_execution", "command": "true", "exit_code": 0, "status": "completed"},
        {"type": "web_search", "query": "x"}, {"type": "agent_message", "text": "done"}]))
    assert codex.calls(log) == {"answered": None, "tools": {"command_execution": 2, "web_search": 1},
                                "tool_errors": 1, "compactions": None}
    # no line to read, a reader with no such function, a log that breaks the reader: None, and the job goes on
    assert claude_code.calls(tmp_path / "none.jsonl") is None and codex.calls(tmp_path / "none.jsonl") is None
    assert harness.calls(harness.load("fake"), log) is None
    assert harness.calls(harness.load("fake-codex"), log)["tool_errors"] == 1
    log.write_text('{"type":"item.completed","item":{"type":["not a name"]}}\n[1]\n')
    assert harness.calls(harness.load("fake-codex"), log)["tools"] == {}


# ---------------------------------------------------------------- going on in a session the program kept
GOES_ON = CARD + """reader = "codex"
resume = ["again", "{session}", ["-m", "{model}"], "{prompt}"]
compact = ["sum-up", "{session}", ["-m", "{model}"]]
"""


def test_a_card_says_how_to_go_on_in_a_session_and_how_to_sum_it_up(tmp_path, ws):
    """`resume` and `compact` are filled as `args` is, with the session's name; `compact` sends no task. The
    session's name is what the card's reader finds in the log of the session before. A card with neither starts
    a new agent every time: it finds no session in any log."""
    c = harness.load(card_at(tmp_path / "c", GOES_ON))
    assert harness.command(c, ws, prompt="the task", model="m1", key="resume", session="s-7").argv == \
        ["agent", "again", "s-7", "-m", "m1", "the task"]
    got = harness.command(c, ws, prompt=None, key="compact", session="s-7")
    assert got.argv == ["agent", "sum-up", "s-7"] and got.stdin is None
    log = tmp_path / "a.jsonl"
    log.write_text('{"type":"thread.started","thread_id":"s-7"}\n{"type":"turn.started"}\n')
    assert harness.session_of(c, log) == "s-7" and harness.session_of(c, tmp_path / "none.jsonl") is None
    plain = harness.load(card_at(tmp_path / "p", CARD + 'reader = "codex"\n'))
    assert harness.session_of(plain, log) is None and harness.compact(ws, plain, "s-7", log=log, run_id="r") is None
    for name in ("claude-code", "codex"):                   # the kit's two programs can both
        k = harness.load(name)
        assert k.resume and k.compact and callable(getattr(harness.reader(k), "session", None)), name
        assert "s-7" in harness.command(k, ws, prompt="t", key="resume", session="s-7").argv
        assert "t" not in harness.command(k, ws, prompt=None, key="compact", session="s-7").argv
    bad = {
        'resume = ["again", "{prompt}"]\n': "`resume` names the session it goes on with",
        'resume = ["again", "{session}"]\n': 'prompt = "arg" needs a {prompt} in `resume`',
        'resume = ["again", "{session}", "{prompt}"]\ncompact = ["sum", "{session}", "{prompt}"]\n':
            "`compact` sends no task",
        'compact = ["sum", "{session}"]\n': "a card with one has the other",
    }
    for more, word in bad.items():
        with pytest.raises(TakError) as e:
            harness.load(card_at(tmp_path / "bad", CARD + 'reader = "codex"\n' + more))
        assert word in str(e.value), more
    with pytest.raises(TakError) as e:
        harness.load(card_at(tmp_path / "bad", CARD + 'resume = ["again", "{session}", "{prompt}"]\n'))
    assert "`resume` needs a `reader`" in str(e.value)
    with pytest.raises(TakError) as e:
        harness.load(card_at(tmp_path / "bad", '[harness]\nprogram = "a"\nargs = ["{prompt}", "{session}"]\n'))
    assert "`args` starts a new session" in str(e.value)


def test_a_session_gone_on_with_counts_only_its_own_tokens(tmp_path):
    """Codex prints a session's totals from its start, also in a session gone on with: the log of the second session
    holds the first one's tokens too. With the log of the session before named beside it (`SINCE`), they are taken
    out. A program whose counts are its own run's (no `TOTALS`) is left as it is."""
    def log(name, used):
        f = tmp_path / name
        f.write_text('{"type":"thread.started","thread_id":"s-1"}\n'
                     + json.dumps({"type": "turn.completed", "usage": used}) + "\n")
        return f
    first = log("a.jsonl", {"input_tokens": 1000, "cached_input_tokens": 600, "output_tokens": 50})
    second = log("b.jsonl", {"input_tokens": 1500, "cached_input_tokens": 1000, "output_tokens": 80})
    codex = harness.load("codex")
    (tokens,) = [m["tokens"] for m in harness.usage(codex, second)["models"].values()]
    assert (tokens["in"], tokens["cr"], tokens["out"]) == (500, 1000, 80)
    Path(str(second) + harness.SINCE).write_text(f"{first}\n")
    (tokens,) = [m["tokens"] for m in harness.usage(codex, second)["models"].values()]
    assert (tokens["in"], tokens["cr"], tokens["out"]) == (100, 400, 30)
    plain = harness.load(card_at(tmp_path / "p", CARD + 'reader = "plain"\n'))
    assert not getattr(harness.reader(plain), "TOTALS", False)


# ---------------------------------------------------------------- mini-swe-agent: its card and its reader
MINI_DIR = PLUGIN_ROOT / "profiles" / "harnesses" / "mini-swe-agent"


def mini_log(name):
    """An agent's log; what it wrote (mini-swe-agent 3.1.0, long texts cut) is the file beside it."""
    return LOGS / f"mini-{name}.jsonl"


def test_the_mini_swe_agent_card_gives_mini_with_its_settings(ws, tmp_path):
    """Argument by argument. The settings are choices that change what an agent can do and what it costs (how long a
    command and a question may take, when the conversation is summed up, no retry that leaves no word): one changed is
    a choice, made here too."""
    c = harness.load("mini-swe-agent")
    words = str(MINI_DIR / "agent.yaml")
    log = tmp_path / "A.jsonl"
    want = ["mini", "-m", "openai/m", "-t", "the task", "-y", "--exit-immediately", "-o", f"{log}.traj.json",
            "-c", words, "-c", "agent.cost_limit=0", "-c", "agent.step_limit=0",
            "-c", "environment.environment_class=tak_mini_shell.Shell", "-c", "environment.timeout=3600",
            "-c", "model.context_window=400000", "-c", "model.cost_tracking=ignore_errors",
            "-c", "model.model_kwargs.timeout=900", "-c", "model.model_kwargs.max_retries=0"]
    how = {"prompt": "the task", "model": "openai/m", "log": log}
    assert harness.command(c, ws, **how, effort="high", toolset="unit-editor", budget="0.3")[:2] == (
        [*want, "-c", "model.model_kwargs.reasoning_effort=high"], None)
    assert harness.command(c, ws, **how).argv == want
    assert harness.command(c, prompt=harness.QUESTION, model="openai/m", key="probe").argv == [
        "mini", "-m", "openai/m", "-t", "Reply with the word ok.", "-y", "--exit-immediately", "-o", "/dev/null",
        "-c", words, "-c", "agent.max_consecutive_format_errors=1", "-c", "model.model_kwargs.tool_choice=none",
        "-c", "model.context_window=400000", "-c", "model.cost_tracking=ignore_errors",
        "-c", "model.model_kwargs.timeout=120", "-c", "model.model_kwargs.max_retries=0"]
    assert c.env == {"MSWEA_CONFIGURED": "true", "MSWEA_SILENT_STARTUP": "1",
                     "MSWEA_MODEL_RETRY_STOP_AFTER_ATTEMPT": "35", "LITELLM_LOCAL_MODEL_COST_MAP": "True"}
    assert c.pythonpath == c.path.parent and (MINI_DIR / "tak_mini_shell.py").is_file()
    # it has no model of its own: a run that names none is told so before an agent starts
    with pytest.raises(TakError, match=r"`args` needs \{model\}"):
        harness.command(c, ws, prompt="the task", log=log)
    assert not (c.models or c.resume or c.compact or c.toolsets or c.nicknames)
    # one question may hang no longer than an agent may stand still, or it is stopped before it asks again
    from tak.run.config import DEFAULT_CONFIG
    assert 900 < DEFAULT_CONFIG["stall_minutes"] * 60


def test_the_words_an_agent_of_mini_swe_agent_gets_fit_the_program_and_the_briefs():
    """The task stands as it is, first; the program's closing command is said; an output is cut where the kit's briefs
    are made to fit (size.CUT), not at the program's own 10,000 characters, which would hide the middle of a brief."""
    from tak.phases.common import size
    t = (MINI_DIR / "agent.yaml").read_text()
    assert "  instance_template: |\n    {{task}}\n" in t
    assert t.count("`echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT`") == 2             # with the task, and after a mistake
    assert f"length <= {size.CUT} -" in t and f"[:{size.CUT // 2}]" in t and f"[-{size.CUT // 2}:]" in t
    assert f"over {size.CUT:,} characters you see the first and the last {size.CUT // 2:,}" in t


@pytest.mark.parametrize("name, rc, end, status, kind", [
    ("ok", 0, "success", None, None),
    ("compacted", 0, "success", None, None),
    ("overloaded", 1, "error", 503, "gateway_down"),
    ("timed-out", 1, "error", None, "gateway_down"),
    ("no-connection", 1, "error", None, "gateway_down"),
    ("limit", 1, "error", 429, "session_limit"),
    ("bad-key", 1, "error", 401, "refused"),
    ("bad-model", 1, "error", 404, "refused"),
    ("killed", 143, "exit 143", None, None),
    ("killed", None, "no result", None, None),
    ("not-there", 1, "exit 1", None, None),
])
def test_how_an_agent_of_mini_swe_agent_ended(name, rc, end, status, kind):
    e = mini.agent_end(mini_log(name), rc)
    assert (e["end"], e["status"]) == (end, status)
    assert ends.kind(e["error"] or "", e["status"]) == kind
    assert (e["error"] is None) == (end != "error")


def test_the_errors_of_litellm_are_sorted_by_their_words_and_their_status():
    """A gateway whose error is a list leaves the status alone in the words. A key used up for now is waited on, as
    before; a question that is wrong is not."""
    said = "litellm.{}: {}: OpenAIException - Error code: {}"
    assert ends.kind(said.format(*["ServiceUnavailableError"] * 2, 503)) == "gateway_down"
    assert ends.kind(said.format(*["RateLimitError"] * 2, 429)) == "session_limit"
    assert ends.kind(said.format(*["AuthenticationError"] * 2, 401)) == "refused"
    assert ends.kind("litellm.BadRequestError: OpenAIException - Error code: 400") == "bad_request"
    assert ends.kind("litellm.BadRequestError: OpenAIException - Error code: 400 - User location is not supported for "
                     "the API use.") == "gateway_down"
    assert ends.kind("litellm.AuthenticationError: No active credentials for provider: x", 401) == "gateway_down"
    assert ends.kind("litellm.ContextWindowExceededError: litellm.BadRequestError: This model's maximum context length "
                     "is 1000 tokens.", 400) == "context_overflow"


def test_replies_with_no_command_end_an_agent_of_mini_swe_agent_by_itself(tmp_path):
    """An agent of another program ends its turn with a reply that calls no tool; here the third such reply in a row
    does. A limit of the program's own is no end by itself, and a file cut in the middle is no end at all."""
    log = tmp_path / "a.jsonl"
    f = Path(str(log) + mini.FILE)

    def ended(status):
        f.write_text(json.dumps({"info": {"exit_status": status}, "messages": [
            {"role": "exit", "extra": {"exit_status": status, "submission": ""}}]}))
        return mini.agent_end(log, 0)["end"]
    assert ended("RepeatedFormatError") == "success" and ended("TimeExceeded") == "TimeExceeded"
    f.write_text(mini_log("ok").with_name("mini-ok.jsonl.traj.json").read_text()[:900])
    assert mini.agent_end(log, -9)["end"] == "exit -9" and mini.usage(log) is None and mini.calls(log) is None
    assert mini.actions(log) == {"commands": [], "writes": []}


def test_the_tokens_of_mini_swe_agent_hold_the_thinking_and_the_summaries():
    """The output is what the total has beyond the prompt: `completion_tokens` leaves the thinking out. A summary of the
    conversation is a call like the others, kept in another place."""
    got = {n: mini.usage(mini_log(n)) for n in ("ok", "compacted", "killed", "limit")}
    tokens = {n: u and u["models"][None]["tokens"] for n, u in got.items()}
    assert tokens == {"ok": usage.shape(**{"in": 7472, "out": 1239}), "compacted": usage.shape(**{"in": 18313, "out": 3728}),
                      "killed": usage.shape(**{"in": 840, "out": 330}), "limit": None}
    said = [r["usage"]["completion_tokens"] for r in mini._answers(mini.read(mini_log("ok")))]
    assert sum(said) < 1239 and got["ok"]["turns"] == 5
    assert [got[n]["ended"] for n in ("ok", "killed")] == [True, False] and got["ok"]["version"] == "3.1.0"
    # input read from the cache is counted apart
    u = {"prompt_tokens": 1000, "completion_tokens": 10, "total_tokens": 1110, "prompt_tokens_details": {"cached_tokens": 600}}
    assert mini.tokens_of({"messages": [{"extra": {"response": {"usage": u}}}]}) == usage.shape(
        **{"in": 400, "cr": 600, "out": 110})


def test_the_calls_and_the_commands_of_mini_swe_agent(tmp_path):
    """The closing command is written down with the exit code -1, as one that was not run: no failure."""
    assert mini.calls(mini_log("compacted")) == {"answered": {"gemini-3.8-flash": 11}, "tools": {"bash": 9},
                                                 "tool_errors": 0, "compactions": 2}
    ran = [{"extra": {"returncode": n, "exception_info": why}} for n, why in (
        (0, ""), (2, ""), (-1, "An error occurred while executing the command: timed out"), (-1, mini.NOT_RUN))]
    log = tmp_path / "a.jsonl"
    Path(str(log) + mini.FILE).write_text(json.dumps({"messages": ran}))
    assert mini.calls(log) == {"answered": {}, "tools": {"bash": 4}, "tool_errors": 2, "compactions": 0}
    did = mini.actions(mini_log("ok"))
    assert did["writes"] == [] and did["commands"][0] == 'echo "17" > a.txt'
    assert did["commands"][-1] == "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"
