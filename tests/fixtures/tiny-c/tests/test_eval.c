#include <assert.h>
#include <stdio.h>
#include "../src/parser.h"
#include "../src/eval.h"

static double run(const char *s) { int e; double v; Node *n = parse_expr(s, &e); assert(n); assert(eval_node(n, &v) == EVAL_OK); node_free(n); return v; }

void test_precedence(void) { assert(run("1+2*3") == 7.0); }
void test_parens(void) { assert(run("(1+2)*3") == 9.0); }
void test_negation(void) { assert(run("-4+1") == -3.0); }
void test_div_zero(void) { int e; double v; Node *n = parse_expr("1/0", &e); assert(eval_node(n, &v) == EVAL_DIV_ZERO); node_free(n); }
void test_syntax_error(void) { int e = -1; assert(parse_expr("1+", &e) == NULL); assert(e == 2); }

int main(void) { test_precedence(); test_parens(); test_negation(); test_div_zero(); test_syntax_error(); puts("ok"); return 0; }
