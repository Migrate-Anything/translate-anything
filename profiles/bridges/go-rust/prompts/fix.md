- Compare with the Go code for the failing behaviour; mismatches are usually in byte vs rune handling, number
  formatting (`%v`, `%g`, `strconv`), zero values vs `None`, map order, or slice aliasing.
