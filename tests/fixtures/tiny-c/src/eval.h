#ifndef EVAL_H
#define EVAL_H
#include "parser.h"
#define EVAL_OK 0
#define EVAL_DIV_ZERO 1
int eval_node(const Node *n, double *out);
#endif
