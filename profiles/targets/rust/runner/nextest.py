"""Reads cargo-nextest for tak, through the recipe's reader contract (tak/run/recipe.py: the tool's stdout on stdin,
one JSON object printed). Run in the target's root.

  nextest.py results      `cargo nextest run --message-format libtest-json-plus`: {"tests": [{name, path, status,
                          output}], "lost": N}. A test's path is its binary, `package/binary-name` (what the stream
                          puts before `$`; how a round names a test: test:<path>$<name>); an ignored test, or one a
                          suite that ended never ran, is `skip`; the tests of a suite that never ended (a killed run)
                          that did not end are `lost` (not passed).
  nextest.py scope F...   the arguments of `cargo nextest list` that cover the files F (from `cargo metadata`): the
                          packages and targets whose source holds them; none given, or none found: --workspace.
  nextest.py list         `cargo nextest list --message-format json`: {"tests": [{name, path, file, status?}]}: each
                          test's path as `results` gives it (`package/binary-name`, not nextest's binary id: tak finds
                          a test a unit names by the pair the list gives, in the results), and its file, from its
                          binary's root file and its module path (`a::tests::x` in the binary rooted at src/lib.rs:
                          src/a.rs or src/a/mod.rs, whichever exists).

"""
import json
import subprocess
import sys
from pathlib import Path

LIB_KINDS = ("lib", "rlib", "dylib", "cdylib", "staticlib", "proc-macro")


def _with_reason(o: dict) -> str:
    """A test's output, led by nextest's failure reason (e.g. "time limit exceeded") when it gives one."""
    out = o.get("stdout") or ""
    return f"[nextest: {o['reason']}]\n{out}" if o.get("reason") else out


def results(stream: str) -> dict:
    tests, counts, ended, last = [], {}, set(), {}
    for line in stream.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        nx = o.get("nextest") or {}
        suite = f"{nx['crate']}::{nx['test_binary']}" if nx.get("crate") and nx.get("test_binary") else None
        if o.get("type") == "suite" and o.get("event") == "started" and suite:
            counts[suite] = counts.get(suite, 0) + o.get("test_count", 0)
        if o.get("type") == "suite" and o.get("event") in ("ok", "failed") and suite:
            ended.add(suite)
        if o.get("type") == "test" and o.get("event"):
            last[o.get("name", "")] = o["event"]
        if o.get("type") == "test" and o.get("event") in ("ok", "failed"):
            full = o.get("name", "")
            path, name = full.rsplit("$", 1) if "$" in full else ("", full)
            tests.append({"name": name, "path": path.replace("::", "/"),
                          "status": "pass" if o["event"] == "ok" else "fail", "output": _with_reason(o)})
    for k, e in last.items():               # ignored, or never run in a suite that ended
        if e == "ignored" or (e == "started" and k.split("$")[0] in ended):
            path, name = k.rsplit("$", 1) if "$" in k else ("", k)
            tests.append({"name": name, "path": path.replace("::", "/"), "status": "skip"})
    lost = 0
    for suite, n in counts.items():         # cut short: every test of it that did not end counts as not passed
        if suite not in ended:
            lost += max(0, n - sum(1 for k, e in last.items() if k.split("$")[0] == suite and e != "started"))
    return {"tests": tests, "lost": lost}


def _metadata(meta: dict | None = None) -> list[dict]:
    """The build's targets: [{pkg, kind, name, src}] (src relative to the current folder), from `cargo metadata`
    (`meta`: its output, read already)."""
    if meta is None:
        try:
            r = subprocess.run(["cargo", "metadata", "--no-deps", "--format-version", "1"], capture_output=True, check=False,
                               text=True, timeout=600)
            meta = json.loads(r.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            return []
    root = Path.cwd().resolve()
    out = []
    for p in meta.get("packages") or []:
        for t in p.get("targets") or []:
            kinds = t.get("kind") or []
            kind = "lib" if any(k in LIB_KINDS for k in kinds) else (kinds[0] if kinds else "")
            try:
                src = Path(t["src_path"]).resolve().relative_to(root).as_posix()
            except ValueError:
                src = t["src_path"]
            out.append({"pkg": p["name"], "kind": kind, "name": t["name"], "src": src})
    return out


def scope(files: list[str]) -> str:
    if not files:
        return "--workspace"
    info = _metadata()
    pick: dict[tuple, dict] = {}
    for f in files:
        exact = [t for t in info if t["src"] == f]
        hits = exact or [t for t in info if f.startswith(Path(t["src"]).parent.as_posix().rstrip(".") + "/")
                         or Path(t["src"]).parent.as_posix() == "."]
        for t in hits:
            if t["kind"] in ("lib", "test", "bin"):
                pick[(t["pkg"], t["kind"], t["name"])] = t
    if not pick:
        return "--workspace"
    args = [f"-p {p}" for p in sorted({t["pkg"] for t in pick.values()})]
    if any(t["kind"] == "lib" for t in pick.values()):
        args.append("--lib")
    args += [f"--{t['kind']} {t['name']}" for t in sorted(pick.values(), key=lambda t: (t["kind"], t["name"]))
             if t["kind"] != "lib"]
    return " ".join(args)


def rust_file(root: str, name: str) -> str:
    """The file of a test named by its module path, from its binary's root file; an inline module stays in its
    parent's file."""
    d, cur = Path(root).parent, Path(root)
    for seg in name.split("::")[:-1]:
        nxt = next((c for c in (d / f"{seg}.rs", d / seg / "mod.rs") if c.is_file()), None)
        if nxt is None:
            break
        cur, d = nxt, d / seg
    return cur.as_posix()


def listing(out: str, info: list[dict]) -> dict:
    start = out.find("{")
    try:
        data = json.loads(out[start:]) if start >= 0 else {}
    except ValueError:
        data = {}
    tests = []
    for bid, s in (data.get("rust-suites") or {}).items():
        kind = "lib" if s.get("kind") in LIB_KINDS else s.get("kind")
        t = next((t for t in info if t["pkg"] == s.get("package-name") and t["kind"] == kind
                  and (t["name"] == s.get("binary-name") or kind == "lib")), None)
        # the path the results give: their stream names a lib's test `pkg::lib_name$x`, a bin's `pkg::bin_name$x`,
        # where the binary id is `pkg` and `pkg::bin/bin_name`; a lib and a bin of one name share it there too
        path = (f"{s['package-name']}/{s['binary-name']}" if s.get("package-name") and s.get("binary-name")
                else bid.replace("::", "/"))
        for name, tc in (s.get("testcases") or {}).items():
            tests.append({"name": name, "path": path, "file": rust_file(t["src"], name) if t else "",
                          **({"status": "skip"} if tc.get("ignored") else {})})
    return {"tests": tests, **({} if data else {"build_error": "cargo nextest gave no list"})}


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else ""
    if mode == "results":
        print(json.dumps(results(sys.stdin.read())))
    elif mode == "scope":
        print(scope(argv[2:]))
    elif mode == "list":
        meta = argv[argv.index("--metadata") + 1] if "--metadata" in argv else None     # a recorded `cargo metadata`
        info = _metadata(json.loads(Path(meta).read_text()) if meta else None)
        print(json.dumps(listing(sys.stdin.read(), info)))
    else:
        print("usage: nextest.py results | scope <files...> | list", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
