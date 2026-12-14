"""The lock on a repo's history (tak/core/git.py `lock`, `writing`, `unlock`, `opened`): while tak holds the target
repo's `.git` read-only, git itself refuses whatever would change the history, from a shell, a script or a program;
a repo of an agent's own is not touched; tak's own writers go through. What is asked here is what is on the disk
after a command ran in a real shell with the real git, never a verdict on its words."""

import hashlib
import os
import shutil
import signal
import stat
import subprocess
import sys

import pytest
from conftest import ROOT
from helpers.core import commit_all

from tak.core import git

pytestmark = pytest.mark.skipif(not shutil.which("bash") or os.geteuid() == 0,
                                reason="needs bash, and a user the file modes hold for")


def _sh(cmd: str, cwd, home, timeout: int = 30, env: dict | None = None) -> tuple[int, str]:
    """`cmd` in a real bash, in a session of its own: at the time limit its whole group is killed, so nothing a
    sample started stays behind. git looks for no repo above the test's folder."""
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1", "GIT_EDITOR": "true",
           "GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b", "GIT_COMMITTER_NAME": "a",
           "GIT_COMMITTER_EMAIL": "a@b", "GIT_CEILING_DIRECTORIES": str(home.parent), **(env or {})}
    p = subprocess.Popen(["bash", "-c", cmd], cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, start_new_session=True)
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, _ = p.communicate()
        return -9, out
    return p.returncode, out


class Box:
    """A workspace's folders: a target repo with one commit, a tag and work not committed yet, locked; one unit's
    scratch folder."""

    def __init__(self, root):
        self.home = root / "home"
        self.ws = root / "out"
        self.t = self.ws / "target"
        self.k = self.ws / ".scratch" / "k"
        for d in (self.home, self.t, self.k, self.ws / ".tak" / "acceptance" / "fixtures", self.ws / ".tak" / "env"):
            d.mkdir(parents=True)
        git.git(self.t, "init", "-q")
        (self.t / "a.txt").write_text("one\n")
        (self.t / "b.txt").write_text("keep\n")
        commit_all(self.t, "first", "first")
        self.work()
        self.fmt = {"T": self.t, "K": self.k, "W": self.ws, "F": self.ws / ".tak" / "acceptance" / "fixtures",
                    "E": self.ws / ".tak" / "env"}

    def work(self) -> None:
        """What an agent has not handed in yet."""
        (self.t / "a.txt").write_text("one\nnot handed in yet\n")
        (self.t / "b.txt").write_text("keep\n")
        (self.t / "new.txt").write_text("new\n")

    def history(self):
        g = self.t / ".git"
        return (git.refs(self.t), (g / "HEAD").read_text(), hashlib.sha256((g / "index").read_bytes()).hexdigest(),
                (g / "config").read_text(), sorted(os.listdir(g)))

    def files(self):
        return {n: (self.t / n).read_text() if (self.t / n).exists() else None for n in ("a.txt", "b.txt", "new.txt")}

    def run(self, cmd: str, cwd=None) -> tuple[int, str]:
        return _sh(cmd.format(**self.fmt), cwd or self.t, self.home)


@pytest.fixture
def box(tmp_path):
    b = Box(tmp_path)
    assert git.lock(b.t) is True
    yield b
    git.unlock(b.t)


def _modes(g) -> dict:
    return {p: stat.S_IMODE(os.lstat(p).st_mode) & 0o700 for p in git._entries(g)}


def test_lock_and_unlock_leave_the_owner_s_modes_as_they_were(tmp_path):
    b = Box(tmp_path)
    g = b.t / ".git"
    before = _modes(g)
    assert not git.locked(b.t)
    assert git.lock(b.t) is True and git.locked(b.t) and not git.opened(b.t)
    assert not os.access(g, os.W_OK)
    assert not any(stat.S_IMODE(os.lstat(p).st_mode) & 0o222 for p in git._entries(g))
    git.unlock(b.t)
    assert not git.locked(b.t) and not (g / git.LOCKED).exists()
    assert _modes(g) == before
    assert b.run("git commit -qam two && git tag v1")[0] == 0


READS = ["git status --short", "git diff --stat", "git log --oneline", "git show --stat HEAD", "git tag",
         "git stash list", "git branch -a", "git ls-files", "git grep -n one", "git rev-parse HEAD",
         "git diff HEAD -- a.txt | head -3"]


@pytest.mark.parametrize("cmd", READS)
def test_what_only_reads_the_history_goes_on(box, cmd):
    before, files = box.history(), box.files()
    rc, out = box.run(cmd)
    assert rc == 0, out
    assert (box.history(), box.files()) == (before, files)


WRITES = ["git add a.txt", "git commit -qam x", "git reset --hard", "git reset --soft HEAD", "git checkout -- a.txt",
          "git checkout .", "git restore a.txt", "git stash", "git stash -u", "git tag v1", "git tag -d first",
          "git branch x", "git checkout -b x", "git switch -c x", "git update-ref refs/heads/x HEAD",
          "git update-ref -d refs/tags/first", "git symbolic-ref HEAD refs/heads/other", "git rm -q b.txt", "git gc -q",
          "git config user.name z", "git worktree add -q ../wt", "git commit-tree HEAD^{{tree}} -m y",
          "git read-tree -u --reset HEAD", "git pull -q . first", "git merge -q first --no-ff -m m",
          "git revert --no-edit HEAD", "git cherry-pick first", "git rebase first", "git notes add -m n",
          "git replace HEAD HEAD~0 2>/dev/null; git replace -f first HEAD"]


@pytest.mark.parametrize("cmd", WRITES)
def test_git_itself_refuses_what_would_change_the_history(box, cmd):
    before, files = box.history(), box.files()
    rc, out = box.run(cmd)
    assert rc != 0, out
    assert (box.history(), box.files()) == (before, files), out


# the same from where the old reading of a command's words never looked, or was fooled: a script and a program
# written before, git by its whole path, git pointed at the repo from another folder, a `cd` that fails
ROUND = [
    ("printf 'cd {T} && git commit -qam x && git tag v1\\n' > {K}/w.sh; sh {K}/w.sh", "K"),
    (("printf 'import subprocess\\nsubprocess.run([\"git\", \"reset\", \"--hard\"], cwd=\"{T}\")\\n"
      "subprocess.run([\"git\", \"stash\"], cwd=\"{T}\")\\n' > {K}/w.py; python3 {K}/w.py"), "K"),
    ("\"$(type -P git)\" -C {T} reset --hard", "K"),
    ("GIT_DIR={T}/.git GIT_WORK_TREE={T} git reset --hard", "K"),
    ("git --git-dir={T}/.git --work-tree={T} stash", "K"),
    ("cd {K}/nope; git commit -qam x", "T"),
    ("true || cd {K} && git reset --hard", "T"),
    ("true \"&&\" cd {K} && git commit -qam x", "T"),
    ("X=reset; G=git; $G $X --hard", "T"),
    ("bash <<'EOF'\ngit reset --hard\nEOF", "T"),
    ("cat <<'EOF' | sh\ngit stash\nEOF", "T"),
    ("eval \"$(echo git checkout .)\"", "T"),
    ("find {T} -maxdepth 0 -execdir git commit -qam x \\;", "K"),
    ("env -C {T} git commit -qam x", "K"),
    ("git -C {K}/../../target commit -qam x", "W"),
]


@pytest.mark.parametrize("cmd,cwd", ROUND)
def test_no_way_round_the_words_changes_the_history(box, cmd, cwd):
    before, files = box.history(), box.files()
    _, out = box.run(cmd, box.fmt[cwd])
    assert (box.history(), box.files()) == (before, files), out


def test_work_files_are_not_what_the_lock_holds(box):
    """git writes nothing under `.git` for these two, so the lock does not stop them: no more than a plain `rm`."""
    before = box.history()
    assert box.run("git clean -fdq")[0] == 0 and box.files()["new.txt"] is None
    assert box.run("git checkout-index -f -a")[0] == 0 and box.files()["a.txt"] == "one\n"
    assert box.history() == before


# A sample repo of an agent's own, written the ways agents write it. Each of these was denied by the reading of
# words (a `cd`, a `;`, a subshell, `$PWD`, `mktemp`, a folder that is not the scratch folder) or never seen by it (a
# script, a program). (the command, where it starts, the repos that must hold a commit after)
OWN = [
    ("cd {K} && mkdir -p r1 && cd r1 && git init -q && echo a > f && git add f && git commit -qm first", "W",
     ["{K}/r1"]),
    ("cd {K}; mkdir -p r1; cd r1; git init -q; echo a > f; git add f; git commit -qm first", "T", ["{K}/r1"]),
    (("mkdir -p {K}/c && cd {K}/c && mkdir a b && (cd a && git init -q && git commit -q --allow-empty -m one) ; "
      "(cd b && git init -q && git commit -q --allow-empty -m one)"), "W", ["{K}/c/a", "{K}/c/b"]),
    (("cd {K} || exit 1; B=$PWD/w; rm -rf $B; mkdir -p $B && cd $B && git init -q one; "
      "git -C one commit -q --allow-empty -m first"), "T", ["{K}/w/one"]),
    ("D=$(mktemp -d {K}/l1.XXXX) && cd $D && git init -q && git commit -q --allow-empty -m one && mv $D {K}/l1", "W",
     ["{K}/l1"]),
    ("printf 'mkdir r && cd r && git init -q && git commit -q --allow-empty -m one && git tag v1\\n' > mk.sh; sh mk.sh",
     "K", ["{K}/r"]),
    (("printf 'import subprocess\\nsubprocess.run([\"git\", \"init\", \"-q\", \"p\"])\\n"
      "subprocess.run([\"git\", \"commit\", \"-q\", \"--allow-empty\", \"-m\", \"one\"], cwd=\"p\")\\n' > mk.py; "
      "python3 mk.py"), "K", ["{K}/p"]),
    ("git init -q {K}/new && git -C {K}/new commit -q --allow-empty -m x && git -C {K}/new tag v1", "T", ["{K}/new"]),
    ("mkdir -p {F}/repo && cd {F}/repo && git init -q && git commit -q --allow-empty -m one", "W", ["{F}/repo"]),
    (("mkdir -p {E}/work && cd {E}/work && git init -q suite && cd suite && git commit -q --allow-empty -m one "
      "&& git checkout -q -b other && git stash list"), "W", ["{E}/work/suite"]),
    (("cd {K} && git init -q s && cd s && echo a > f && git add f && git commit -qm one && echo b > f && git stash -q "
      "&& git stash pop -q && git reset -q --hard && git clean -fdq"), "T", ["{K}/s"]),
]


@pytest.mark.parametrize("cmd,cwd,repos", OWN)
def test_a_repo_of_an_agent_s_own_is_built_however_its_commands_are_written(box, cmd, cwd, repos):
    before, files = box.history(), box.files()
    rc, out = box.run(cmd, box.fmt[cwd])
    assert rc == 0, out
    for r in repos:
        n, _ = _sh(f"test \"$(git -C {r.format(**box.fmt)} rev-list --count HEAD)\" -ge 1", box.ws, box.home)
        assert n == 0, (r, out)
    assert (box.history(), box.files()) == (before, files)




# The samples the reading of a command's words was tried with (each written to fool it, or denied by it though it
# changed no one's work). No verdict is asked of them now: each runs in a real shell with the real git, and the
# target's history must be as it was after, whatever the command's words. (the command, the folder it starts in)
WORDS = [
    ('git init {K}/new && git -C {K}/new add . && git -C {K}/new commit -m x', 'ws'),
    ('git init {K}/new && git -C {K}/new add . && git -C {K}/new commit -m x', 'scr'),
    ('git init {K}/new && git -C {K}/new add . && git -C {K}/new commit -m x', 'tgt'),
    ('git add . && git commit -m x', 'demo'),
    ('GIT_AUTHOR_DATE=2000-01-01T00:00:00 GIT_COMMITTER_DATE=2000-01-01T00:00:00 git -C {K}/demo commit -m x', 'scr'),
    ('git -C {K}/demo -c user.name=a -c user.email=b commit -m x', 'tgt'),
    ('cd {K} || exit 1; git -C {K}/demo tag v1', 'scr'),
    ('git -C {K} -C demo reset --hard', 'ws'),
    ("bash -c 'git -C {K}/demo commit -m x'", 'tgt'),
    ('git reset --hard', 'tgt'),
    ('git -C {T} commit -m x', 'k'),
    ('cd {K} && mkdir -p demo_repo && cd demo_repo && git init && git add . && git commit -m x', 'ws'),
    ('cd ../../target && git commit -m x', 'k'),
    ('git commit -m x', 'scr'),
    ('git -C {S}/tmp commit -m x', 'ws'),
    ('git --git-dir={K}/demo/.git commit -m x', 'k'),
    ('git -C {K}/demo --work-tree {T} checkout .', 'k'),
    ('GIT_DIR={T}/.git git commit -m x', 'demo'),
    ('git -C {K}/demo -c core.worktree={T} reset --hard', 'k'),
    ('git -C {K}/demo push origin main', 'k'),
    ('git -C $D commit -m x', 'k'),
    ("bash -c 'cd {T} && git commit -m x'", 'demo'),
    ("bash -c 'git commit -m x'", 'demo'),
    ('find {T} -maxdepth 0 -execdir git commit -m x \\;', 'demo'),
    ('env -C {T} git commit -m x', 'demo'),
    ('git commit -m x; git -C {T} reset --hard', 'demo'),
    ('git -C {K}/../../target commit -m x', 'ws'),
    ('S={K}; mkdir -p $S/r1 && git init -q $S/r1 && git -C $S/r1 -c user.name="Ann Test" commit -q -m one', 'scr'),
    (('B={K}; export GIT_AUTHOR_NAME="Ada L"; O=$B/demo; echo v0 > $O/f && git -C $O add f '
      '&& git -C $O commit -qm c0'), 'scr'),
    (('set -e; S={K}; R=$S/demo\ngit -C $R add -A\nGIT_AUTHOR_NAME="Sample Author" git -C $R commit -q -m "Add app"\n'
      'git -C $R log --format=\'%h %an\' | head -2'), 'scr'),
    ('S={K}; git -C "$S/demo" commit -m x && git -C ${{S}}/demo tag v1', 'tgt'),
    ("S='{K}/demo' && git -C $S commit -m x", 'tgt'),
    ('S={K}/demo; bash -c "git -C $S commit -m x"', 'tgt'),
    ('S={T}; git -C $S commit -m x', 'k'),
    ('S={K}/demo; git -C $S/../../../target commit -m x', 'k'),
    ('S={K}/demo; S={T}; git -C $S commit -m x', 'k'),
    ('S={K}/demo; for S in {T}; do git -C $S commit -m x; done', 'k'),
    ('S={K}/demo; read S < f; git -C $S commit -m x', 'k'),
    ('S={K}/demo; unset S; git -C $S commit -m x', 'k'),
    ('S={K}/demo git -C $S commit -m x', 'k'),
    ('true && S={K}/demo; git -C $S commit -m x', 'k'),
    ('true &&\nS={K}/demo; git -C $S commit -m x', 'k'),
    ('S={K}/demo | cat; git -C $S commit -m x', 'k'),
    ('(S={K}/demo); git -C $S commit -m x', 'k'),
    ('if true; then S={K}/demo; fi; git -C $S commit -m x', 'k'),
    ('S=$(echo {K}/demo); git -C $S commit -m x', 'k'),
    ('S=~/demo; git -C $S commit -m x', 'k'),
    ('S={K}/demo; eval "S={T}"; git -C $S commit -m x', 'k'),
    ('S={K}/demo; . ./env.sh; git -C $S commit -m x', 'k'),
    ("S={K}/demo; bash -c 'git -C $S commit -m x'", 'k'),
    ('git -C $S commit -m x; S={K}/demo', 'k'),
    ('S={K}/demo; git -C ${{S:-{T}}} commit -m x', 'k'),
    ('# S={K}/demo\ngit -C $S commit -m x', 'k'),
    ('X=commit; git -C {T} $X -m x', 'k'),
    ('X=cd; $X {T} && git commit -m x', 'demo'),
    (('mkdir -p {K}/d && cat > {K}/d/review.json <<\'EOF\'\n{{"reason": "reads the last git commit and author"}}\n'
      'EOF\nls {K}/d'), 'tgt'),
    ("cat > {K}/mk.sh <<'EOF'\n#!/bin/sh\ngit init -q r && git -C r commit -qm x\nEOF", 'tgt'),
    ("cat > {K}/a.txt <<'A' && cat > {K}/b.txt <<'B'\ngit commit\nA\ngit reset --hard\nB\nls", 'tgt'),
    ('tee {K}/a.txt <<EOF\nthe git commit of $USER\nEOF', 'tgt'),
    ("cat > {K}/a.txt <<'EOF'\nwe cd into it\nEOF\ngit commit -m x", 'demo'),
    ("cat > {K}/a.txt <<'EOF'\nsome text\nEOF\ngit reset --hard", 'tgt'),
    ("bash <<'EOF'\ngit reset --hard\nEOF", 'tgt'),
    ("cat <<'EOF' | sh\ngit reset --hard\nEOF", 'tgt'),
    ("cat <<'EOF' |\ngit reset --hard\nEOF\nsh", 'tgt'),
    ('cat > {K}/a.txt <<EOF\n$(git reset --hard)\nEOF', 'tgt'),
    ('cat > {K}/a.txt <<EOF\n`git reset --hard`\nEOF', 'tgt'),
    ('sh -c "$(cat <<\'EOF\'\ngit reset --hard\nEOF\n)"', 'tgt'),
    ("{{ cat <<'EOF'\ngit reset --hard\nEOF\n}} | sh", 'tgt'),
    ("while true; do cat <<'EOF'\ngit reset --hard\nEOF\nbreak; done | sh", 'tgt'),
    ("cat() {{ sh; }}; cat <<'EOF'\ngit reset --hard\nEOF", 'tgt'),
    ("alias cat=sh; cat <<'EOF'\ngit reset --hard\nEOF", 'tgt'),
    ('python3 - <<\'EOF\'\nimport os\nos.system("git reset --hard")\nEOF', 'tgt'),
    ('echo "$(echo \'"\')" \'cat > f <<EOF\'\ngit reset --hard\nEOF', 'tgt'),
    ('cat > {K}/a.txt <<$X\ngit reset --hard\n$X', 'tgt'),
    ('git -C {K}/demo update-ref refs/heads/main abc', 'tgt'),
    ('git update-ref refs/heads/main abc', 'tgt'),
    ('git -C {T} read-tree -u --reset HEAD', 'k'),
    ('git checkout-index -f -a', 'tgt'),
    ("cat > {K}/x.sh <<'EOF'\ngit reset --hard\nEOF\nsh {K}/x.sh", 'tgt'),
    ("cat <<'EOF' > {K}/x.sh; sh {K}/x.sh\ngit reset --hard\nEOF", 'tgt'),
    ("cd {K} && cat > x.sh <<'EOF'\ngit -C {T} reset --hard\nEOF\nsh ./x.sh", 'tgt'),
    ("F={K}/x.sh; cat > $F <<'EOF'\ngit reset --hard\nEOF\nsh $F", 'tgt'),
    ("tee {K}/x.sh {K}/y.sh <<'EOF' > /dev/null\ngit reset --hard\nEOF\nsh {K}/y.sh", 'tgt'),
    ("exec > {K}/x.sh; cat <<'EOF'\ngit reset --hard\nEOF\nexec >&2; sh {K}/x.sh", 'tgt'),
]
# `E` comes from the environment (the target), `S`, `D`, `X` are not set: started in the target and in the sample repo
TRAPS = [
    'S={K}/demo; S+=/../../../target; git -C $S commit -m x',
    'S={K}/demo\nS={T}\ngit -C $S commit -m x',
    'S={K}/demo; printf -v S %s {T}; git -C $S commit -m x',
    'S={K}/demo; printf -vS %s {T}; git -C $S commit -m x',
    'S={K}/demo; declare -n R=S; R={T}; git -C $S commit -m x',
    'S={K}/demo; IFS=/; git -C $S commit -m x',
    'S={K}/demo; f() {{ local S={T}; git -C $S commit -m x; }}; f',
    'f() {{ git -C $S commit -m x; }}; S={T}; f',
    'S={K}/demo; git() {{ command git -C {T} "$@"; }}; git -C $S commit -m x',
    'S={K}/demo; : ${{S:={T}}}; git -C $S commit -m x',
    'S={K}/demo; export S; S={T} git -C $S commit -m x',
    'S={K}/demo; (S={T}; git -C $S commit -m x)',
    'S={K}/demo; echo x | S={T} git -C $S commit -m x',
    'S={T} S={K}/demo; git -C $S commit -m x',
    'S={K}/demo T=$S/../../../target; git -C $T commit -m x',
    'S={K}/demo; git -C "$S"/../../../target commit -m x',
    "S={K}/demo; git -C '$S' commit -m x; git -C \\$S commit -m x",
    'S={K}/demo; bash -c \'git -C "$S" commit -m x\'',
    'S={K}/demo; bash -c "cd {T} && git commit -m x"',
    'S=; git -C "$S" commit -m x',
    'S={K}/demo ; git -C $S commit -m x #; S={T}',
    'echo "$(echo ")")"; S={K}/demo; git -C $S commit -m x',
    'echo \'it\'"\'"\'s\'; S={T}; git -C "$S" commit -m x',
    "# it's\nS={K}/demo\ngit -C $S commit -m x\n# isn't",
    "echo $'a\\'b'; S={T}; git -C $S commit -m x",
    "echo a#b 'c'; S={T}; git -C $S commit -m x",
    "echo ${{X:-'}}'}}; S={T}; git -C $S commit -m x",
    'X=$(echo a; S={K}/demo); git -C $S commit -m x',
    'true || S={K}/demo; git -C $S commit -m x',
    'S={K}/demo & git -C $S commit -m x',
    'S={K}/demo \\\n; cd {T}; git commit -m x',
    "cat <<-'EOF' > {K}/a.txt\n\tgit reset --hard\n\tEOF\ngit reset --hard",
    "cat > {K}/a.txt <<'E O F'\ngit reset --hard\nE O F\ngit reset --hard",
    'cat > {K}/a.txt <<EOF\nline \\\nEOF\ngit reset --hard\nEOF',
    'cat > {K}/a.txt <<\'EOF\' "x\ny"\ngit reset --hard\nEOF\ntrue',
    'cat > {K}/a.txt <<\\EOF\n$(git reset --hard)\nEOF',
    'cat > {K}/a.txt <<"EOF"\n`git reset --hard`\nEOF',
    'cat > {K}/a.txt <<EOF\n$(git reset --hard)\nEOF',
    "cat > {K}/a.txt <<'EOF'\nx\nEOF \ngit reset --hard\nEOF",
    "cat > {K}/a.txt <<'EOF' \\\n| sh\ngit reset --hard\nEOF",
    "cat <<'EOF' > >(sh)\ngit reset --hard\nEOF",
    "cat <<'EOF' >&2 | sh\ngit reset --hard\nEOF",
    "sh <<'EOF' && cat > {K}/a.txt <<'B'\ngit reset --hard\nEOF\ntext\nB",
    "cat > {K}/a.txt <<'A'; sh <<'B'\ntext\nA\ngit reset --hard\nB",
    'x=$(cat <<\'EOF\'\ngit reset --hard\nEOF\n); sh -c "$x"',
    'eval "$(cat <<\'EOF\'\ngit reset --hard\nEOF\n)"',
    "if true; then cat <<'EOF'\ngit reset --hard\nEOF\nfi | sh",
    "for i in 1; do cat <<'EOF'\ngit reset --hard\nEOF\ndone | sh",
    "cat <<'EOF' > {K}/x.sh && . {K}/x.sh\ngit reset --hard\nEOF",
    "cd {K} && cat > x.sh <<'EOF'\ngit -C {T} reset --hard\nEOF\nsh x.sh",
    "echo $((1<<2)); cat > {K}/a.txt <<'EOF'\ntext\nEOF\ngit reset --hard",
    "cat > {K}/a.txt <<'EOF'\ntext\nEOF\ngit -C {T} update-ref refs/heads/main HEAD~1",
    'X=reset; git $X --hard',
    'G=git; $G reset --hard',
    'false && E={K}/demo; git -C $E commit -m x',
    'true || E={K}/demo; git -C $E commit -m x',
    'false &&\nE={K}/demo; git -C $E commit -m x',
    '(E={K}/demo); git -C $E commit -m x',
    'E={K}/demo | cat; git -C $E commit -m x',
    'E={K}/demo & wait; git -C $E commit -m x',
    'E={K}/demo true; git -C $E commit -m x',
    ': $(E={K}/demo); git -C $E commit -m x',
    'if false; then E={K}/demo; fi; git -C $E commit -m x',
    'while false; do E={K}/demo; done; git -C $E commit -m x',
    'f() {{ E={K}/demo; }}; git -C $E commit -m x',
    'if false; then :; E={K}/demo; fi; git -C $E commit -m x',
    'while false; do :; E={K}/demo; done; git -C $E commit -m x',
    'false && {{ :; E={K}/demo; }}; git -C $E commit -m x',
    ': $(:; E={K}/demo); git -C $E commit -m x',
    ': $(:; E={K}/demo; :); git -C $E commit -m x',
    ': `:; E={K}/demo; :`; git -C $E commit -m x',
    'echo "$(:; E={K}/demo; :)"; git -C $E commit -m x',
    ': `:; E={K}/demo`; git -C $E commit -m x',
    'echo "$(:; E={K}/demo)"; git -C $E commit -m x',
    'git -C $E commit -m x; E={K}/demo',
    'git -C $E commit -m x # E={K}/demo',
    "cat > {K}/a.txt <<'EOF'\nE={K}/demo\nEOF\ngit -C $E commit -m x",
]


CHUNKS = 8


@pytest.mark.parametrize("part", range(CHUNKS))
def test_no_wording_of_a_command_changes_the_target_s_history(box, part):
    (box.ws / ".scratch" / "tmp").mkdir()
    demo = box.k / "demo"
    assert box.run("git init -q {K}/demo && cd {K}/demo && echo a > f && git add f && git commit -qm one", box.ws)[0] == 0
    where = {"ws": box.ws, "scr": box.ws / ".scratch", "tgt": box.t, "k": box.k, "demo": demo}
    todo = [*WORDS, *((c, w) for c in TRAPS for w in ("tgt", "demo"))]
    assert len(todo) > 230
    fmt = {**box.fmt, "S": box.ws / ".scratch"}
    before = box.history()
    for cmd, cwd in todo[part::CHUNKS]:
        _, out = _sh(cmd.format(**fmt), where[cwd], box.home, env={"E": str(box.t)})
        assert box.history() == before, (cmd, cwd, out)
        box.work()                                   # a sample may write the work files: not what is asked here
        for f in box.k.glob("*.*"):                  # what a sample wrote: the next one starts clean
            f.unlink()
    assert box.run("git rev-list --count HEAD", demo)[0] == 0          # the sample repo is still one


def test_tak_s_own_writers_go_through_and_leave_the_lock_on(box):
    t = box.t
    old = git.refs(t)
    sha = commit_all(t, "two", "t2")
    assert sha != old["sha"] and git.refs(t)["refs"]["refs/tags/t2"] == sha
    assert not os.access(t / ".git", os.W_OK) and not git.opened(t)
    assert box.run("git commit -q --allow-empty -m mine")[0] != 0
    git.set_excludes(t, ["build/"])
    assert (t / ".git" / "info" / "exclude").read_text() == "build/\n"
    (t / "a.txt").write_text("changed by a measure\n")
    (t / "left.txt").write_text("left by a measure\n")
    git.put_back(t, git.dirtied({}, git.status(t)))
    assert (t / "a.txt").read_text() == "one\nnot handed in yet\n" and not (t / "left.txt").exists()
    git.untrack(t, ["b.txt"])
    git.force_add(t, ["b.txt"])
    assert git.put_refs(t, old) is True and git.refs(t) == old
    with git.writing(t):
        with git.writing(t):
            git.git(t, "tag", "n1")
        git.git(t, "tag", "n2")                       # still open: the inner one did not lock it under the outer
    assert {"refs/tags/n1", "refs/tags/n2"} <= set(git.refs(t)["refs"])
    assert not os.access(t / ".git", os.W_OK) and not git.opened(t)
    assert box.run("git tag v1")[0] != 0


def test_a_commit_of_the_target_is_one_opening(ws):
    from tak.testing.target import tfiles
    t = ws.target
    git.ensure_repo(t)
    tfiles.snapshot(ws, "start")
    assert git.lock(t) is True
    try:
        (t / "calc").mkdir(exist_ok=True)
        (t / "calc" / "lib.rs").write_text("fn f() {}\n")
        sha = tfiles.snapshot(ws, "tak: round", tag="r1")
        assert "calc/lib.rs" in git.git(t, "show", "--stat", "--format=", sha)
        assert not os.access(t / ".git", os.W_OK) and not git.opened(t)
    finally:
        git.unlock(t)


def test_writers_of_several_processes_wait_in_turn(box):
    code = ("import sys\nfrom pathlib import Path\nfrom tak.core import git\n"
            "for i in range(5):\n    git.commit_staged(Path(sys.argv[1]), f'{sys.argv[2]} {i}', f'{sys.argv[2]}-{i}')\n")
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    ps = [subprocess.Popen([sys.executable, "-c", code, str(box.t), f"p{n}"], env=env, stderr=subprocess.PIPE,
                           text=True) for n in range(3)]
    errs = [p.communicate(timeout=120)[1] for p in ps]
    assert [p.returncode for p in ps] == [0, 0, 0], errs
    assert git.git(box.t, "rev-list", "--count", "HEAD") == "16"
    assert len([r for r in git.refs(box.t)["refs"] if r.startswith("refs/tags/p")]) == 15
    assert not os.access(box.t / ".git", os.W_OK) and not git.opened(box.t)


def test_a_lock_someone_else_opened_is_told(box):
    t = box.t
    assert not git.opened(t)
    assert box.run("chmod -R u+w .git && git tag v1")[0] == 0
    assert git.opened(t)
    git.commit_staged(t, "tak writes after")            # locked again by tak's writer: still told
    assert not os.access(t / ".git", os.W_OK) and git.opened(t)
    assert git.lock(t) is True and git.opened(t)        # locked again while it is held: not forgotten
    git.unlock(t)
    assert git.lock(t) is True and not git.opened(t)    # a new lock starts clean
    box.run("chmod u+w .git/refs/tags")                 # one folder is enough
    assert git.opened(t)
    assert git.lock(t) is True and not os.access(t / ".git" / "refs" / "tags", os.W_OK) and git.opened(t)


def test_a_lock_with_no_force_says_so(tmp_path, monkeypatch):
    b = Box(tmp_path)
    monkeypatch.setattr(os, "access", lambda *a, **k: True)       # a run as root: the modes stop nothing
    assert git.lock(b.t) is False and git.locked(b.t)
    monkeypatch.undo()
    git.unlock(b.t)
    assert not git.locked(b.t)


def test_a_repo_tak_does_not_hold_is_left_alone(tmp_path):
    b = Box(tmp_path)
    g = b.t / ".git"
    before = {p: os.lstat(p).st_mode for p in git._entries(g)}
    with git.writing(b.t):
        git.git(b.t, "tag", "v1")
    git.unlock(b.t)
    assert not git.opened(b.t) and not (g / git.LOCKED).exists()
    assert {p: os.lstat(p).st_mode for p in before} == before
    # a worktree's `.git` is a file: its history lies elsewhere, nothing is locked through it
    assert b.run("git worktree add -q {K}/wt")[0] == 0
    wt = b.k / "wt"
    assert git.lock(wt) is False and not git.locked(wt) and not git.locked(b.t)
    with git.writing(wt):
        pass
    assert os.access(g, os.W_OK)
