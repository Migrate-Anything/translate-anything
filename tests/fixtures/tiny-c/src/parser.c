#include "parser.h"
#include <stdlib.h>

typedef struct { Lexer lx; Token cur; int err; int err_pos; } P;

static void advance(P *p) { p->cur = lexer_next(&p->lx); }
static Node *mk(NodeKind k, double v, char op, Node *l, Node *r) {
    Node *n = malloc(sizeof(Node)); n->kind = k; n->value = v; n->op = op; n->lhs = l; n->rhs = r; return n;
}
static Node *expr(P *p);
static Node *primary(P *p) {
    if (p->cur.kind == TOK_NUM) { Node *n = mk(NODE_NUM, p->cur.value, 0, NULL, NULL); advance(p); return n; }
    if (p->cur.kind == TOK_MINUS) { advance(p); Node *e = primary(p); return e ? mk(NODE_NEG, 0, '-', e, NULL) : NULL; }
    if (p->cur.kind == TOK_LPAREN) {
        advance(p); Node *e = expr(p);
        if (!e) return NULL;
        if (p->cur.kind != TOK_RPAREN) { node_free(e); p->err = 1; p->err_pos = p->cur.pos; return NULL; }
        advance(p); return e;
    }
    p->err = 1; p->err_pos = p->cur.pos; return NULL;
}
static Node *term(P *p) {
    Node *l = primary(p);
    while (l && (p->cur.kind == TOK_STAR || p->cur.kind == TOK_SLASH)) {
        char op = p->cur.kind == TOK_STAR ? '*' : '/'; advance(p);
        Node *r = primary(p); if (!r) { node_free(l); return NULL; }
        l = mk(NODE_BIN, 0, op, l, r);
    }
    return l;
}
static Node *expr(P *p) {
    Node *l = term(p);
    while (l && (p->cur.kind == TOK_PLUS || p->cur.kind == TOK_MINUS)) {
        char op = p->cur.kind == TOK_PLUS ? '+' : '-'; advance(p);
        Node *r = term(p); if (!r) { node_free(l); return NULL; }
        l = mk(NODE_BIN, 0, op, l, r);
    }
    return l;
}
Node *parse_expr(const char *src, int *err_pos) {
    P p = {0}; lexer_init(&p.lx, src); advance(&p);
    Node *n = expr(&p);
    if (n && p.cur.kind != TOK_END) { node_free(n); n = NULL; p.err_pos = p.cur.pos; }
    if (!n && err_pos) *err_pos = p.err_pos;
    return n;
}
void node_free(Node *n) { if (!n) return; node_free(n->lhs); node_free(n->rhs); free(n); }
