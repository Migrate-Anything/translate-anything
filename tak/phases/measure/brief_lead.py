"""The briefs of the agent that owns the writing of the code (tak/phases/measure/lead.py) and of an agent of its team
(tak/driver/team.py). They say what is wanted, what is there, and what tak checks; how to split the work and in what
order is the lead's to decide."""
from __future__ import annotations

from tak.boundary import layout
from tak.driver import team
from tak.phases.common import brief_master, master
from tak.phases.common.briefing import _common, _facade, _idiom, _layer_mode, _pair_prompt, _writes_target
from tak.phases.measure import lead, measure
from tak.phases.measure.loops import TESTFIX
from tak.run import recipe
from tak.run.ws import Workspace
from tak.testing import schemas
from tak.units import decisions, grammar, workmap
from tak.units.plan import load_sidecar


def _recipe(ws: Workspace) -> str:
    """The recipe is the lead's to change, as everything the new code needs is."""
    if not recipe.by_agent(ws) or recipe.load(ws, "target") is None:
        return ""
    # Told to report a wrong command and end its turn, as an agent of another phase is, the lead ended the whole job
    # for one test the runner could not show as skipped: nobody sends it again, and its team stops with it.
    return (f"\nThe target's commands (build, test, fetch, packages, the programs in `tools`) are the run's recipe, "
            f"`{recipe.path(ws, 'target')}`. When one of them is wrong or missing for the work, change it yourself: edit "
            f"the draft `{recipe.draft_path(ws, 'target')}` (its scripts and its sample program are in "
            f"`{recipe.files_dir(ws, 'target', draft=True)}/`) and run `tak verify recipe target --ws {ws.root}`. It "
            "tries every command on the sample; when it passes, the new recipe is in use for you and your team.\n")


def _recipe_member(ws: Workspace) -> str:
    if not recipe.by_agent(ws) or recipe.load(ws, "target") is None:
        return ""
    return (f"\nThe target's commands (build, test, fetch, packages, the programs in `tools`) are the run's recipe, "
            f"`{recipe.path(ws, 'target')}`. When one of them is wrong or missing for your work, say so in `blockers` of "
            "your result: the agent that leads can change it.\n")


def _job(ws: Workspace) -> str:
    return (
        "\n## Your job\n"
        f"A program is being rewritten in another language. The old code is in `{ws.source}` (read-only). The new code "
        f"is in `{ws.target}`: now a skeleton, files with the signatures the parts call each other by and a stub in "
        "place of each body. You own the writing of it, until the new program does what the old one does.\n\n"
        "You are in charge of the whole job. You decide what to write first, what to give to others and in what "
        "order. Nobody comes after you to finish it.\n\n"
        # With an agent for each part, held to its own files and judged on them, every part passed and the program
        # did not start: what lay between two parts was nobody's.
        "Get the program to build, start and answer one real input early, before most bodies are written, and keep it "
        "so. What breaks between two parts shows only when the whole runs, and it is yours whichever part it is in.\n"
        f"\nThe files you own: every file under `{ws.target}`, and the measure's own cases, commands and test files. "
        "The skeleton and the plan are a start, not a contract: change a signature, a file's place or the split when "
        "they are what is wrong.\n")


def _there(ws: Workspace) -> str:
    w = f"--ws {ws.root}"
    return (
        "\n## What is there\n"
        f"- The plan of each part, with what it must keep of the old code: `{ws.plan_dir}/`.\n"
        f"- What the old program does, module by module: `{ws.source_docs}/`.\n"
        f"- The map of the work, `{workmap.path(ws)}`: each part, the source files it translates, its target files, who "
        f"is at it. `tak map show {w}` prints it, with the stub bodies and missing files tak counts in each part now. "
        f"Keep it true: `tak map set {w} <<'EOF'` with `{{\"parts\": {{\"<id>\": {{\"state\": \"done\"}}}}}}` changes the "
        "fields you give (`sources`, `files`, `who`, `state`: open, doing or done, `note`), adds a part with a new id, "
        "and takes one away with `null`. A source file must be in a part, or in `dropped` with why "
        "(`{\"dropped\": {\"<source file>\": \"<why>\"}}`).\n"
        f"- `tak build {w}` builds the whole and prints the errors.\n")


def _team(ws: Workspace) -> str:
    w = f"--ws {ws.root}"
    return (
        "\n## Your team\n"
        "Write yourself what holds the parts together. Give the rest to agents that work at the same time as you:\n"
        f"- `tak team give <name> [--part <id> ...] [--after <name> ...] {w} <<'EOF'` with the work in your words. tak "
        "starts an agent for it. It sees this text, the parts you name, and the repos; it does not see your session. "
        "Say what to write, what it must hold to, and how it knows it is done. `--after`: it starts when that one "
        "has ended.\n"
        f"- `tak team wait {w}` waits until one ends and prints what it said. It comes back after a short while with "
        "`running` when none did: run it again, or do work of your own.\n"
        f"- `tak team list {w}` prints them all; `tak team stop <name> {w}` stops one. `give` with the name of one that "
        "has ended goes on in its session: use it to send work back to the agent that knows it.\n"
        f"At most {ws.config['swarm_agents']} work at once; more wait in line. Give two agents no file in common. Read "
        "what they wrote before you build on it: an agent's word that a thing works is not a measure.\n"
        # An agent program's own sub agents end with the session, are seen by no cost or log, and nothing keeps a
        # measure from putting back the files they write.
        "Use this team, not sub agents of your own program, for work that writes files.\n")


def _parts(ws: Workspace) -> str:
    ps = lead.parts_left(ws)
    w = f"--ws {ws.root}"
    if not ps:
        return ""
    rows = "".join(
        f"- `{p.key}`: {p.what}: " + (f"page `tak brief tests {p.key} {w}`" if p.page else f"`tak {p.check} {w}`") + ".\n"
        for p in ps[:60])
    notes = measure.notes(ws, measure.EARLY)
    return (
        "\n## The parts of the measure still to build\n"
        "Another agent built what the old code alone gives of the measure"
        + (" (its notes: " + ", ".join(f"`{f}`" for f in notes) + ")" if notes else "")
        + ". These parts need the new code, or were left. They are yours to build or to give. A page says which files "
        "to write and the command that checks them. Build the ones that run the whole program first: they tell you "
        "the most.\n" + rows + (f"(and {len(ps) - 60} more)\n" if len(ps) > 60 else "")
        + f"The list is made again each time this brief is printed (`tak brief {lead.PHASE} {lead.U} {w}`).\n")


def _measure(ws: Workspace) -> str:
    w = f"--ws {ws.root}"
    n = master.last(ws, TESTFIX)
    results, parts = brief_master._measure_files(ws, TESTFIX)
    return (
        "\n## The measure\n"
        "It compares the new program with the old one: the differential test, the acceptance cases, the source's own "
        "tests.\n"
        f"- `tak check run <n> {w}` runs all of it on the code as it is. `<n>` is a round number, "
        + ("0 first" if n is None else f"{n + 1} next")
        + "; use a new one every time you measure. It takes long: while you work on one thing, run that thing alone.\n"
        f"- `tak check failing <n> {w}` prints the failing cases of a round; `tak show <key> --round <n> {w}` one case "
        "whole.\n"
        f"- `tak check again <n> {w}` runs a round's failing cases on the old code once more: a case the old code "
        "answers otherwise now has an answer that does not hold.\n"
        "- The commands and cases of each part, to run one alone, are in " + ", ".join(parts) + "; the results of a "
        "round in " + ", ".join(f"`{p}`" for p in results) + ".\n"
        f"- One round runs at a time, and it puts back every file under `{ws.target}` that changes while it runs, so "
        "tak starts none while an agent of your team is at work. Each round commits the target.\n")


def _stop(ws: Workspace) -> str:
    form, status = (master.scratch_file(ws, lead.PHASE, x) for x in (master.FORM, master.STATUS))
    w = f"--ws {ws.root}"
    return (
        brief_master._as_you_work(status, "what works, what you found out that the code does not say,")
        + f"You are done when `tak verify master {lead.PHASE} {w}` prints \"ok\": true. It looks for itself: the new "
        "code builds, no stub body is left, every part of the measure is in place, the last round ran on the code as "
        "it is, and no case fails.\n"
        # Every case passed and the lead handed in, while the new program answered a wrong argument with another exit
        # code than the old one: no case had tried it.
        "The cases are a sample. When all of them pass, run the old and the new program side by side on inputs no case "
        "has: wrong arguments, a missing or broken file, an empty input, options together. A difference is work left: "
        "fix it, and add it as a case.\n"
        "A case, or a part of the measure, may be left only when nothing you may change makes it pass; that its fix is "
        f"large, or not written yet, is no such reason. Name those in `{form}` (`{schemas.cmd('left')}` prints its "
        "format): the failing cases by their keys and the parts as `part:<id>`, in groups by cause, each with why and "
        "the kind of that cause.\n"
        # The agent was sent on each time it handed in with the check failing, long after it had chosen to stop.
        "When to stop is your choice: once you hand in, tak sends nobody on with this job, and the code is delivered as "
        "it is. When the check still fails then, the run is reported as not finished.\n")


def brief(ws: Workspace, tree, uid: str, rnd: str) -> str:
    _idiom(ws)
    layout.offer(ws, None)
    text = "".join([
        f"# The new code, unit `{uid}`: write it until it does what the old code does\n",
        _common(ws, rules=True, recipe_note=_recipe(ws)),
        brief_master._again(ws, lead.PHASE, TESTFIX), _job(ws), _there(ws), _team(ws), _parts(ws),
        _measure(ws), brief_master._rule(ws, TESTFIX), brief_master._judge(ws, TESTFIX), _stop(ws)])
    _pair_prompt(ws, "implement")
    return text


def member(ws: Workspace, tree, uid: str, rnd: str) -> str:
    """An agent of the team: the lead's words, the parts it named, and what holds for each of them."""
    r = team.request_of(ws, uid) or {}
    w = f"--ws {ws.root}"
    m = workmap.load(ws) or {"parts": {}}
    mine = {i: p for i in r.get("parts") or [] if (p := m["parts"].get(i))}
    rows = "".join(f"- `{i}`: translates " + ", ".join(f"`{f}`" for f in p["sources"]) + " into "
                   + ", ".join(f"`{f}`" for f in p["files"]) + f" (its plan: `{ws.plan_md(p['node'])}`)\n"
                   for i, p in mine.items())
    files = [f for p in mine.values() for f in p["files"]]
    nodes = list(dict.fromkeys(p["node"] for p in mine.values()))
    used = [decisions.shown_for(ws, n) for n in nodes]
    _idiom(ws)
    return "".join([
        f"# A piece of the new code, unit `{uid}`\n",
        _common(ws, rules=_writes_target(ws, files), layer=_layer_mode(ws, uid, files),
                recipe_note=_recipe_member(ws)),
        "\n## Your work\n"
        f"A program is being rewritten in another language. One agent leads the writing of the new code in "
        f"`{ws.target}`, and gave you this piece:\n\n" + r.get("text", "").strip() + "\n",
        ("\n## The parts it is about\n" + rows) if rows else "",
        # What the plan decided for these parts, in the words the agent of one unit of the plan read: a package's
        # facade, the program-wide decisions, the grammars.
        *(_facade(ws, n) for n in nodes),
        decisions.render(ws, used=None if None in used else set().union(*used)) if nodes else "",
        *(grammar.brief_section(ws, load_sidecar(ws, p["node"]), p["files"], p["sources"]) for p in mine.values()),
        ("\n## How you work\n"
         "The files you own: the ones this work is about. Other agents write other files at this moment, so the build "
         "can fail in theirs: read the errors in yours. When you need a change in a file that is not yours, say so in "
         "`blockers` of your result.\n"
         "The old code says what is right. Where the words above and the old code differ, do as the old code does and "
         "say it in your result. Write every body whole: a body that only pretends (a fixed answer, an error \"not "
         "done yet\") is worse than one you name as not written.\n"
         "The answers of the measure come from the old code: never write one by hand.\n"
         f"- `tak build {w}` builds the whole and prints the errors.\n"
         "Do not run the whole measure: the agent that leads does.\n"),
        ("\n## When you stop\n"
         f"Run `tak verify member {uid} {w}`: your parts' files build and hold no stub body. In the summary of your "
         "result say what you wrote, how you saw it work, and what is left: the agent that leads reads that and nothing "
         "else of your session.\n")])
