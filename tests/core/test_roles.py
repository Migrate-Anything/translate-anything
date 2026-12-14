"""An agent's role and the agent file it runs as are two things: the role names what the unit
does (the key of `models.agent`, the name in the records and reports); the file of agents/ only gives a tool set.
Every instruction of a job is in its brief, so the files say nothing of any job."""

import re

from conftest import ROOT
from helpers.survive import to_plan_root

from tak.driver import dispatch
from tak.phases import table
from tak.run import models

AGENTS = ROOT / "agents"


def _parts(name: str) -> tuple[dict, str]:
    m = re.fullmatch(r"---\n(.*?)\n---\n(.*)", (AGENTS / f"{name}.md").read_text(), re.DOTALL)
    return dict(line.split(": ", 1) for line in m.group(1).splitlines()), m.group(2)


def test_the_agent_files_are_the_tool_sets_and_say_nothing_of_a_job():
    assert sorted(p.name for p in AGENTS.iterdir()) == sorted(f"{t}.md" for t in models.TOOLS)
    assert sum(p.stat().st_size for p in AGENTS.iterdir()) < 3000       # 93 KB once: the briefs hold the jobs now
    bodies = set()
    for t, tools in models.TOOLS.items():
        head, body = _parts(t)
        assert head["name"] == t and head["tools"] == tools and len(head["description"]) > 40
        bodies.add(body)
        assert "`tak brief" not in body and "tak verify" not in body    # the task message and the brief say how
    assert len(bodies) == 1                                             # one text, whatever the tools
    (body,) = bodies
    assert not any(word in body for word in ("Edit", "Write", "Bash"))  # another runtime can take the text as it is


def test_every_role_has_a_tool_set_and_the_model_config_names_roles():
    roles = set(models.agents())
    assert len(roles) == 28 and {r for k in table.KINDS for _, r in k.sent} == roles
    assert set(models.ROLE_TYPE.values()) == set(models.TOOLS)
    by_type = {t: sum(v == t for v in models.ROLE_TYPE.values()) for t in models.TOOLS}
    assert by_type == {"unit-editor": 13, "unit-writer": 11, "unit-reader": 2, "unit-master": 2}
    # the two roles that may start agents of their own: the master of a fix loop (tak/phases/common/master.py) and the one
    # of the measure (tak/phases/measure/measure.py)
    assert sorted(r for r in roles if "Agent" in models.TOOLS[models.agent_type(r)]) == ["master-fixer",
                                                                                          "measure-master"]
    assert set(models.DEFAULT_MODELS["agent"]) <= roles and {a for _, a in models.DISPATCHED} <= roles
    assert models.validate({"agent": {"test-judge": {"model": "sonnet"}}}) == []            # a role, as before
    assert "unknown agent" in models.validate({"agent": {"unit-reader": {"model": "sonnet"}}})[0]   # not a file's name


def test_a_unit_is_sent_with_its_role_and_its_agent_file(ws):
    """The workflow starts the agent file of the role's tool set; the records keep the role only, so the reports and
    the model table read as before."""
    from helpers.flow import units_of
    a = to_plan_root(ws)
    (u,) = units_of(a)
    assert u["agent"] == "planner" and u["agent_type"] == "unit-editor"
    assert "agent_type" not in dispatch.load(ws, a["label"])["models"]["ROOT"]
    from tak.driver import task
    swarm = (ROOT / "workflows" / "swarm.js").read_text()
    assert "${PLUGIN}:${u.agent_type || u.agent}" in swarm and "role `{agent}`" in task.TEXT


def test_the_pairs_of_the_model_table_are_the_kinds_roles_but_for_five_known():
    """`tak models` lists a (phase, role) pair for what a run can send out (models.DISPATCHED, kept by hand: it is
    under the table of unit kinds). It is the kinds' own pairs, each phase under its config key, but for five. Kept
    as they are: taking them from the table would change what `tak models` prints (the final wire's three agents
    are not listed; two of a build's repair are, and no step sends them)."""
    derived = {(models.phase_key(k.phase), role) for k in table.KINDS if k.phase for _, role in k.sent}
    listed = set(models.DISPATCHED)
    assert derived - listed == {("wire", "acceptance-builder"), ("wire", "harness-builder"), ("wire", "integrator")}
    assert listed - derived == {("complete", "implementer"), ("complete", "integrator")}
