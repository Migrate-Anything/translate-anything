# Go: what is hard, whatever the target

- Errors are values: most functions return `(T, error)`, and callers often ignore one or the other. A `nil`
  error with a useful partial result, and a non-nil error with a result, both happen.
- Zero values: every type has one (`0`, `""`, `nil` slice/map, a struct of zero fields), and code relies on
  them instead of constructors. A `nil` slice and an empty slice act the same almost everywhere.
- Slices share their backing array: `append` may or may not copy, and two slices can see each other's writes.
  Strings are immutable byte sequences, often UTF-8 but not always; `range` over a string walks runes.
- Interfaces are satisfied implicitly; an interface holding a typed `nil` pointer is not `nil`.
- Goroutines and channels: unbuffered channels synchronise, `select` picks at random among ready cases,
  `sync.WaitGroup`/`Mutex` guard shared state; output order can depend on scheduling.
- Map iteration order is random on purpose: tests and output must not depend on it.
- `defer` runs at function exit in reverse order; `panic`/`recover` can stop a panic in a deferred call.
- Integer sizes are fixed (`int` is 64-bit on the usual targets) and overflow wraps silently.
- `fmt` verbs (`%v`, `%+v`, `%q`, `%g`) and `strconv` decide the exact output text.
