"""A layer of the program way  for tiny-c's kept C suite: a program of the target (Python here)
that reads one JSON request a line on stdin and writes one reply a line, and a C shim that keeps the old functions
(parse_expr, eval_node, node_free) and forwards each call to it. Used by tests/boundary/test_process_layer.py and the
smoke tests/driver/test_hints_off.py."""

SERVER = r'''#!/usr/bin/env python3
"""The target's program (the fake target is Python here): one JSON request a line, one reply a line."""
import json, sys
for line in sys.stdin:
    req = json.loads(line)
    src = req["args"][0]
    if req["call"] == "parse_expr":
        try:
            compile(src, "<expr>", "eval")
            print(json.dumps({"ok": None}), flush=True)
        except SyntaxError as e:
            print(json.dumps({"error": {"kind": "syntax", "message": str(len(src))}}), flush=True)
    else:
        try:
            print(json.dumps({"ok": float(eval(src))}), flush=True)
        except ZeroDivisionError:
            print(json.dumps({"error": {"kind": "div_zero", "message": "division by zero"}}), flush=True)
'''

SHIM = r'''/* The layer's shim in the callers' language: the old functions, each call one line to the target's program. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "parser.h"
#include "eval.h"

static FILE *to, *from;

static const char *ask(const char *call, const char *src) {
    static char reply[4096];
    if (!to) {
        int in[2], out[2];
        char prog[4096];
        snprintf(prog, sizeof prog, "%s/calcsrv", getenv("TAK_TARGET_DIR"));
        if (pipe(in) || pipe(out)) abort();
        if (fork() == 0) {
            dup2(in[0], 0); dup2(out[1], 1); close(in[1]); close(out[0]);
            execl(prog, prog, (char *)0);
            _exit(127);
        }
        close(in[0]); close(out[1]);
        to = fdopen(in[1], "w"); from = fdopen(out[0], "r");
    }
    fprintf(to, "{\"call\": \"%s\", \"args\": [\"%s\"]}\n", call, src);
    fflush(to);
    if (!fgets(reply, sizeof reply, from)) abort();
    return reply;
}

Node *parse_expr(const char *src, int *err_pos) {
    const char *r = ask("parse_expr", src);
    if (strncmp(r, "{\"ok\"", 5) != 0) {
        const char *m = strstr(r, "\"message\": \"");
        if (err_pos) *err_pos = m ? atoi(m + 12) : 0;
        return NULL;
    }
    Node *n = calloc(1, sizeof *n);
    n->lhs = (Node *)strdup(src);            /* the shim's own handle: the text, which the program evaluates */
    return n;
}

int eval_node(const Node *n, double *out) {
    const char *r = ask("eval_node", (const char *)n->lhs);
    if (strncmp(r, "{\"ok\"", 5) != 0) return EVAL_DIV_ZERO;
    *out = strtod(strchr(r, ':') + 1, NULL);
    return EVAL_OK;
}

void node_free(Node *n) { if (n) { free(n->lhs); free(n); } }
'''


LAYER = ["layer/calcsrv.py", "layer/shim.c"]
BUILD = "mkdir -p target && cp layer/calcsrv.py target/calcsrv && chmod +x target/calcsrv"   # in the target repo
LINK = 'cc -O2 -Isrc -o test_eval tests/test_eval.c "$TAK_TARGET/layer/shim.c"'          # in a copy of the source
