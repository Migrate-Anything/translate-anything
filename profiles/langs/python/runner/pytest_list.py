"""Reads the kit's pytest collection plugin (tak_list.py, next to this file) for tak, through the recipe's reader
contract (tak/run/recipe.py: the tool's stdout on stdin, one JSON object printed): JSON lines {file, line, name} of
each test pytest collected, {error: file, text} of each file that did not load ->
{"tests": [{file, line, name}], "failed_files": {file: why}}. tak moves a decorated test's line to its name.
No line read at all (pytest did not run the plugin): exit 1, so tak says the runner gave no list.

"""
import json
import sys


def main() -> int:
    tests, failed, seen = [], {}, False
    for ln in sys.stdin.read().splitlines():
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        seen = True
        if o.get("error"):
            failed[o["error"]] = (o.get("text") or "")[-3000:]
        elif o.get("file") and o.get("name"):
            tests.append({"file": o["file"], "line": int(o.get("line") or 0), "name": o["name"]})
    if not seen:
        print("pytest printed no line of the kit's plugin", file=sys.stderr)
        return 1
    print(json.dumps({"tests": tests, "failed_files": failed}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
