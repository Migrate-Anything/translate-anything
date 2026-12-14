#include "eval.h"

int eval_node(const Node *n, double *out) {
    double a, b; int rc;
    switch (n->kind) {
        case NODE_NUM: *out = n->value; return EVAL_OK;
        case NODE_NEG: rc = eval_node(n->lhs, &a); if (rc) return rc; *out = -a; return EVAL_OK;
        case NODE_BIN:
            if ((rc = eval_node(n->lhs, &a))) return rc;
            if ((rc = eval_node(n->rhs, &b))) return rc;
            switch (n->op) {
                case '+': *out = a + b; break;
                case '-': *out = a - b; break;
                case '*': *out = a * b; break;
                case '/': if (b == 0.0) return EVAL_DIV_ZERO; *out = a / b; break;
            }
            return EVAL_OK;
    }
    return EVAL_OK;
}
