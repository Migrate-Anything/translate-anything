"""The brief of an env-installer unit (`env.<group>.<id>`): install tools the machine lacks, in the run's own folders
(tak/run/env.py), checked by running them (tak/phases/analyze/envcheck.py)."""

from __future__ import annotations

from tak.phases.common.briefing import LONG_RULE, last_said, ran_last, ws_line
from tak.run import env

ANSWER = """{"tools": [
  {"tool": "<the name as the run calls it>",
   "commands": ["<every command you ran to install it, in order>"],
   "source": "<where it came from: a URL, a package name and the index it came from>",
   "version": "<its version>",
   "path": ["<absolute folders to put first on PATH, under the prefix or the work folder>"],
   "vars": {"<VARIABLE>": "<value the tool needs at run time, e.g. JAVA_HOME>"},
   "check": "<a command that uses it and exits 0; default `<tool> --version`, so it is needed when the tool is no command of its own (a library, a package: e.g. an import of it)>"}
]}"""


def _env_brief(ws, tree, uid, rnd) -> str:
    u = env.unit(ws, uid)
    group = u.get("group", "")
    pre, work = env.prefix(ws), env.work_dir(ws)
    own = pre / group
    tools = "".join(f"- `{t['tool']}`: {t.get('why') or ''}\n" for t in u.get("tools") or [])
    b = env.book(ws)
    have = "".join(f"- `{n}` {t.get('version') or ''} (by {t.get('unit')})\n" for n, t in sorted(b["tools"].items()))
    rc = ws.receipt(env.PHASE, uid) or {}
    return "".join([
        f"# Install tools the run needs: {env.WHY.get(group, group)}\n\n",
        ws_line(ws),
        f"Source repo (READ-ONLY): `{ws.source}`\n\n",
        "This machine lacks these tools, and the run cannot measure its work without them:\n\n", tools,
        LONG_RULE,
        ("\nThe run was started with --yolo: the user agreed that an agent installs what the run needs, in the "
         "user's own folders. Pick the way that works here (a prebuilt release for this OS and CPU, a user-level "
         "package manager such as micromamba, pip or a language's own installer pointed into the prefix, a build "
         "from source). Look at what the machine has first (`uname -m`, the libc, the network).\n"),
        "\n## Where\n\n",
        f"- Install into `{own}` (this unit's own folder under the run's tool prefix `{pre}`).\n",
        f"- Download and build in `{work}`.\n",
        ("- Write nowhere else: not the system's folders, not the home folder's dot-files, not the source or target "
         "repo.\n- No `sudo`, and no system package manager (apt, dnf, yum, pacman, zypper, a system-wide brew): tak "
         "refuses an answer that used sudo, and a folder on PATH outside the two above.\n"),
        (f"\nAlready installed for this run (the book `{env.book_path(ws)}`):\n\n{have}" if have else ""),
        "\n## What to write\n\n",
        f"`{env.answer_path(ws, uid)}` (JSON), one entry for each tool above:\n\n```json\n{ANSWER}\n```\n",
        ("\ntak then puts the book and your answer on a copy of the environment and runs each tool's `check` (it must "
         "exit 0). When it passes, the folders and variables go into the book; every later command of the run (tak's "
         f"and the agents', through `source {env.sh_path(ws)}`) sees the tool.\n"),
        ("\nA tool that truly cannot be installed here (no network, it needs system rights): write its entry with "
         "the commands you tried and say why in `source`; the check fails, and once the tries are spent "
         + (f"the run goes on without it ({env.NOT_STOPPING[group]}) and REPORT names it.\n"
            if group in env.NOT_STOPPING else "the run stops and names it for the user.\n")),
        last_said(rc),
        f"\nFinish: `tak verify env {uid.split('.', 1)[1]} --ws {ws.root}` must print \"ok\": true.\n",
        ran_last(rc)])
