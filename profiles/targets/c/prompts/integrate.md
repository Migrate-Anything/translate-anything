- Typical fixes: a function two files define (make one `static`), a header included without its guard, a
  missing prototype (an implicit declaration is an error in C11), a global defined in a header (declare it `extern`
  there, define it in one `.c`), a program file whose `main` clashes with another's.
