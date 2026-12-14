// The kit's lister for the TypeScript target: the tests Node's runner sees in compiled test files, without running
// them (Node has no list mode: --test-skip-pattern and --test-only drop the tests from the report). Run by the
// profile's `test_list` command, in the target root:
//
//   node list.mjs <compiled test file.js>...
//
// Each file runs alone in its own Node process, as the test round runs it but with list-hook.mjs loaded first (every
// test body is empty, describe blocks run): its JUnit report names the tests. One process per file, so each test
// belongs to the file that process ran (the report's `file` is the hook's). Prints one JSON line per file:
// {"file", "exit", "junit", "stderr"}; a file that did not load exits non-zero. Exits 0 once every file is listed,
// 2 when this Node cannot load the hook. The kit's tool: never part of a translation.

import { spawnSync } from "node:child_process";
import module from "node:module";
import { fileURLToPath } from "node:url";

const HOOK = fileURLToPath(new URL("./list-hook.mjs", import.meta.url));
const TIMEOUT_MS = Number(process.env.TAK_LIST_TIMEOUT || 120) * 1000;
const KEEP = 20000;

if (typeof module.registerHooks !== "function") {
  process.stderr.write(`node ${process.version} has no module.registerHooks (Node 22.15, 23.5 or later): the tests ` +
    "cannot be listed without running them\n");
  process.exit(2);
}

for (const file of process.argv.slice(2)) {
  const r = spawnSync(process.execPath, ["--import", HOOK, "--test-reporter=junit",
    "--test-reporter-destination=stdout", file], { encoding: "utf8", timeout: TIMEOUT_MS, maxBuffer: 1 << 28 });
  let stderr = r.stderr || "";
  if (r.error) stderr += `\n${r.error.code === "ETIMEDOUT" ? `listing took longer than ${TIMEOUT_MS / 1000} s` :
    String(r.error)}`;
  const exit = r.status === null ? 124 : r.status;
  process.stdout.write(JSON.stringify({ file, exit, junit: r.stdout || "", stderr: stderr.slice(-KEEP) }) + "\n");
}
