#include <stdio.h>
#include "parser.h"
#include "eval.h"

int main(int argc, char **argv) {
    if (argc != 2) { fprintf(stderr, "usage: tinycalc EXPR\n"); return 2; }
    int err_pos = 0;
    Node *n = parse_expr(argv[1], &err_pos);
    if (!n) { printf("syntax error at %d\n", err_pos); return 1; }
    double v; int rc = eval_node(n, &v); node_free(n);
    if (rc == EVAL_DIV_ZERO) { printf("error: division by zero\n"); return 1; }
    printf("%g\n", v);
    return 0;
}
