#include "lexer.h"
#include <ctype.h>
#include <stdlib.h>

void lexer_init(Lexer *lx, const char *src) { lx->src = src; lx->pos = 0; }

Token lexer_next(Lexer *lx) {
    Token t = {TOK_END, 0.0, lx->pos};
    while (isspace((unsigned char)lx->src[lx->pos])) lx->pos++;
    t.pos = lx->pos;
    char c = lx->src[lx->pos];
    if (c == '\0') return t;
    if (isdigit((unsigned char)c) || c == '.') {
        char *end;
        t.value = strtod(lx->src + lx->pos, &end);
        lx->pos = (int)(end - lx->src);
        t.kind = TOK_NUM;
        return t;
    }
    lx->pos++;
    switch (c) {
        case '+': t.kind = TOK_PLUS; break;
        case '-': t.kind = TOK_MINUS; break;
        case '*': t.kind = TOK_STAR; break;
        case '/': t.kind = TOK_SLASH; break;
        case '(': t.kind = TOK_LPAREN; break;
        case ')': t.kind = TOK_RPAREN; break;
        default: t.kind = TOK_ERR; break;
    }
    return t;
}
