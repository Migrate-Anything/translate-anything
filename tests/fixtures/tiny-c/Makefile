CC ?= cc
SRC = src/lexer.c src/parser.c src/eval.c
tinycalc: $(SRC) src/main.c
	$(CC) -O2 -o $@ $(SRC) src/main.c
test_eval: $(SRC) tests/test_eval.c
	$(CC) -O2 -o $@ $(SRC) tests/test_eval.c
check: test_eval
	./test_eval
