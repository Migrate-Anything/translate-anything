#ifndef PARSER_H
#define PARSER_H
#include "lexer.h"
typedef enum { NODE_NUM, NODE_BIN, NODE_NEG } NodeKind;
typedef struct Node { NodeKind kind; double value; char op; struct Node *lhs, *rhs; } Node;
/* Returns NULL on syntax error and sets *err_pos. Caller frees with node_free. */
Node *parse_expr(const char *src, int *err_pos);
void node_free(Node *n);
#endif
