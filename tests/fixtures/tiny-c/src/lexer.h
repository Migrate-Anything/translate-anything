#ifndef LEXER_H
#define LEXER_H
typedef enum { TOK_NUM, TOK_PLUS, TOK_MINUS, TOK_STAR, TOK_SLASH, TOK_LPAREN, TOK_RPAREN, TOK_END, TOK_ERR } TokKind;
typedef struct { TokKind kind; double value; int pos; } Token;
typedef struct { const char *src; int pos; } Lexer;
void lexer_init(Lexer *lx, const char *src);
Token lexer_next(Lexer *lx);
#endif
