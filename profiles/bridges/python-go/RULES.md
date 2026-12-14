# Python → Go bridge rules

How Python maps to Go. They add to the Go target rulebook (profiles/targets/go/RULEBOOK.md).

## Memory & ownership
- Classes → `struct` types with methods (pointer receivers when a method changes the object, or when the type is big
  or shared); `@dataclass` → a plain struct. A constructor (`__init__`) → `func NewX(...) *X`.
- Python shares objects by reference: an object two owners change → a pointer (`*X`) both hold. A value copy of a
  struct is a new object (Python never copies on assignment): pass and store pointers where the source mutates.
- `None` → `nil` for pointers, slices, maps, interfaces and errors; a scalar that may be `None` → a pointer or a
  `(value, ok)` pair, as the plan's contract says.
- `with` / context managers → `defer` the close right after the open succeeds.

## Errors
- Exceptions → `error` results. Each exception class the caller or the tests can tell apart → a sentinel
  (`var ErrX = errors.New("...")`) or an error type, checked with `errors.Is` / `errors.As`; a subclass → wrap the
  parent (`fmt.Errorf("...: %w", ErrParent)`) or an `Unwrap`/`Is` method so `except Parent` still catches it.
- `str(exc)` text that reaches the user stays word for word. `try/except/finally` → `if err != nil` + `defer`.
- An exception the source lets escape from deep recursion (RecursionError) → an explicit depth limit returning an
  error, with the limit the spec or the source gives; in a function whose signature the spec pins with no `error`
  result, the signature stays and the limit is told as the spec says.

## Numbers & overflow
- Python `int` has no bound: use `int` (64-bit) where the source's values fit, `math/big` only where the source
  really exceeds it. `//` floors and `%` follows the divisor's sign (Go truncates both): write a helper for negatives.
- `float` → `float64`; `repr(float)` is the shortest text that round-trips: `strconv.FormatFloat(f, 'g', -1, 64)`
  differs in exponent form (`1e+16` vs `1e16`): copy Python's rules in a helper when floats are printed.
- `bool` is an `int` in Python (`True + 1`); keep the arithmetic explicit.

## Strings & bytes
- A Python `str` is a sequence of code points; a Go `string` is bytes. `len(s)`, `s[i]`, slices `s[a:b]`, `find`
  and every offset count code points in Python and bytes in Go: where the source exposes an offset or a length (an
  API result, a printed column, a position in an error), convert (`[]rune` or `utf8.RuneCountInString`) and say in
  the contract which unit it is. ROOT's `text` decision says whether text is kept as `string` (UTF-8) and how input
  that is not valid UTF-8 is handled (Python's decoder with its error rule: `strict` raises, `replace` gives
  U+FFFD, `surrogateescape` keeps the bytes).
- `str.lower()/upper()/casefold()/isalpha()/isdigit()/isspace()/strip()` are Unicode-aware with Python's own tables;
  `strings.ToLower`, `unicode.IsLetter` are close but not equal (`'ß'.upper()` is `'SS'`, `str.isdigit` accepts
  superscripts, `strip()` with no argument strips Unicode whitespace including `\x1c`-`\x1f`). Match what the
  source's inputs reach; write a helper where they differ.
- `bytes` / `bytearray` → `[]byte`. A function that takes `str` or `bytes` (and decodes the bytes) becomes one entry
  per form (`F(string)`, `FBytes([]byte)`), and a Go `string` is also what a caller passes where a Python caller
  passes `bytes`: it may hold bytes that are not valid UTF-8. The `string` form handles them as the source handles
  bytes (the same decoding and error rule), never by `[]rune(s)` or `range`, which turn each into U+FFFD unasked.

## Collections
- `list` → slice; `tuple` → a small struct or a slice; `set` → `map[T]struct{}`; `dict` → `map[K]V`.
- A `dict` keeps insertion order; a Go `map` does not, and its order changes between runs. Where the order is seen
  (iteration that reaches output, `keys()`, JSON, `repr`), keep an ordered slice of keys next to the map.
- `sorted()` is stable: `sort.SliceStable` / `slices.SortStableFunc` with the same key.
- Generators and `yield` → a function that returns a slice, or takes a callback (`func(T) bool` to stop early), or
  `iter.Seq` only when go.mod's `go` line is 1.23 or newer. Keep laziness only where the source relies on it
  (infinite or very large streams, early stop).

## Generics, templates & macros
- Inheritance → an interface with the methods callers use plus embedding for shared code; a closed set of subclasses
  with `isinstance` checks → a type switch on an interface (or a `Kind` field). `super().method()` → call the
  embedded type's method explicitly.
- Duck typing → a small interface with the methods actually called; `**kwargs` → an options struct (zero values or a
  `Default...` constructor give the source's defaults).
- Decorators → plain wrapper functions; `@property` → a method; `__eq__`/`__hash__` → explicit `Equal`/key methods
  (Go map keys need comparable types).
- Regular expressions: Go's `regexp` is RE2. It has no lookahead `(?=` `(?!`, no lookbehind `(?<=` `(?<!`, no
  backreferences `\1`, no possessive or atomic groups, no conditional groups. A Python pattern that uses one is not
  ported as a pattern: write the matching as code (a small scanner over the text), with a comment giving the Python
  pattern, and test it on the cases the source's tests and the corpus give. Also: Python's `\w`, `\d`, `\s`, `\b` and
  `re.IGNORECASE` are Unicode-aware for `str` patterns, Go's are ASCII (`\w` = `[0-9A-Za-z_]`): use `\pL`, `\pN`,
  `[\pL\pN_]` and explicit case folding where the input can be non-ASCII. Python alternation stops at the first
  branch that matches (leftmost-first, the same as Go's default `regexp`, not `regexp.CompilePOSIX`). `re.match`
  anchors at the start only (`^` or `\A` in Go, and check the match index is 0); `re.fullmatch` → `^(?:...)$`.
  `re.M`, `re.S`, `re.I`, `re.X` → `(?m)`, `(?s)`, `(?i)`, and verbose patterns rewritten without spaces and
  comments.

## Concurrency
- Threads → goroutines with the same observable ordering (a `sync.WaitGroup`, results collected in order); a lock →
  `sync.Mutex`. `async`/`await` → plain blocking code unless the plan says otherwise.

## I/O & output format
- `print(*args)` → `fmt.Fprintln(w, ...)` writes a space between operands; Python's `print` puts a space between
  every two arguments, Go's `Println` too, but `Print` only between non-strings: be explicit. Write to a buffered
  writer and flush.
- f-strings / `%` / `str.format` → `fmt.Sprintf` with the same widths and precision; `repr()`/`str()` of strings,
  floats, lists and dicts need a helper that copies Python's text (quotes, escapes, `True`/`None`).
- `json.dumps` defaults (`", "`, `": "`, `ensure_ascii=True`, key order as inserted) differ from `encoding/json`
  (compact, keys sorted for maps, HTML escaping): write the output by hand where it is observable.
- Files: Python's `open()` in text mode decodes with an encoding and turns `\r\n` into `\n` (universal newlines); Go
  reads bytes as they are. Copy what the source does.
- `argparse` → the `flag` package does not parse like argparse (no interspersed options, no `--opt=value` abbreviation,
  different usage and error text): write the parser the program needs, with argparse's messages and exit code 2.
- `sys.exit(n)` → return the code to `main`, which calls `os.Exit` after flushing.

## Globals
- Module-level tables and settings → package-level `var` filled once (a literal, or `init()`, or `sync.Once` when it
  is lazy); module-level state the program changes → the target's context-struct rule.

## Structure
- A Python package (folder) or module (file) → a Go package (folder) as the plan places it; Go forbids import cycles,
  which Python allows at function level: the plan moves the shared part down.
- `__init__.py` re-exports → the names the plan's `api` gives the top package (thin wrappers or type aliases).
- Console entry points (`[project.scripts]`, `if __name__ == "__main__"`) → `cmd/<name>/main.go` with the same name.
- Private names (`_x`) → unexported (lower case) Go names; public names → exported.

## Tests
- pytest/unittest cases → one top-level `Test` function each (`test_split_where` → `TestSplitWhere`; a test method of
  class `TestSplit` → `TestSplit_Where`). Fixtures → helper functions; `parametrize` → a table with one `t.Run` per
  parameter set named after the source's id, inside one `Test` function; `pytest.raises(E)` → check the returned
  error with `errors.Is`/`As`.
- Test data files the source tests read → copied to `<pkg>/testdata/`.
