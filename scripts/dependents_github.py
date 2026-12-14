#!/usr/bin/env python3
"""Repos on GitHub that use a library: one JSON line {repo, url, stars, size_kb} each, most stars first.

Used by the language profiles' `source.dependents` (acceptance tests of a library source, see tak/testing/acceptance/).
Needs the `gh` CLI, logged in (`gh auth status`): code search is not available without a login.

  dependents_github.py <pkg> --gh-lang <github language> [--gh-lang ...] --query 'import {pkg}' [--query ...] [--limit 60]

Each query is a code search with {pkg} replaced by the package name. The language facts (which words show a use,
GitHub's language name) live in profiles/langs/<lang>/lang.toml, not here.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

# Queries are plain words: `gh search code` passes quote marks through literally, and a quoted phrase finds
# nothing. The search is loose (the words anywhere in a file); `tak acceptance mine` checks each clone again.

ENV = dict(os.environ)


def login() -> None:
    """A stale GITHUB_TOKEN / GH_TOKEN in the environment beats gh's own stored login and fails every call.
    If the token is refused, fall back to the stored login."""
    global ENV
    if subprocess.run(["gh", "auth", "status"], capture_output=True, env=ENV, check=False).returncode == 0:
        return
    if any(k in ENV for k in ("GITHUB_TOKEN", "GH_TOKEN")):
        env = {k: v for k, v in ENV.items() if k not in ("GITHUB_TOKEN", "GH_TOKEN")}
        if subprocess.run(["gh", "auth", "status"], capture_output=True, env=env, check=False).returncode == 0:
            print("GITHUB_TOKEN/GH_TOKEN was refused; using gh's stored login", file=sys.stderr)
            ENV = env
            return
    gh("auth", "status")         # fails with gh's own message


def gh(*args: str) -> str:
    r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=300, env=ENV, check=False)
    if r.returncode != 0:
        sys.exit(f"gh {' '.join(args[:3])} ... failed: {r.stderr.strip()[-500:]}")
    return r.stdout


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pkg")
    ap.add_argument("--gh-lang", action="append", required=True, help="GitHub's name for the language (code search filter)")
    ap.add_argument("--query", action="append", required=True, help="search words; {pkg} = the package name")
    ap.add_argument("--limit", type=int, default=60)
    a = ap.parse_args()
    login()
    seen: dict[str, dict] = {}
    for q, lang in [(q, lang) for q in a.query for lang in a.gh_lang]:
        out = gh("search", "code", q.replace("{pkg}", a.pkg), "--language", lang, "--limit", "100",
                 "--json", "repository")
        for hit in json.loads(out or "[]"):
            repo = hit.get("repository") or {}
            name = repo.get("nameWithOwner") or repo.get("fullName")
            if not name or repo.get("isFork") or repo.get("isPrivate") or name.split("/")[-1].lower() == a.pkg.lower():
                continue
            seen.setdefault(name, {"repo": name, "url": f"https://github.com/{name}.git"})
        if len(seen) >= a.limit * 2:
            break
    for name, rec in list(seen.items())[: a.limit * 2]:
        try:
            stars, size = gh("api", f"repos/{name}", "--jq", '"\\(.stargazers_count) \\(.size)"').split()
            rec["stars"], rec["size_kb"] = int(stars), int(size)
        except (SystemExit, ValueError):
            rec["stars"] = 0
    if not seen:
        sys.exit(f"no repos found that use {a.pkg} (is the package name right? set acceptance.package)")
    for rec in sorted(seen.values(), key=lambda r: -r.get("stars", 0))[: a.limit]:
        print(json.dumps(rec))


if __name__ == "__main__":
    main()
