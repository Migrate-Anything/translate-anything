# Go target rulebook

The kit's notes on writing Go code, the same for every source language: a hint for every agent, written by
the kit's authors for the repos they had seen. The bridge notes (`profiles/bridges/<lang>-go/RULES.md`) add how the
source language maps to Go. Follow them where they fit the code; where the code in front of you needs something
else, do what the code needs and list the note in `hints_ignored` of your result, with why. A public signature,
a set of public names or a ban the run's spec pins wins over every note here and in the bridge notes
(a rule that would change it, such as how errors are returned, gives way). Where two agents could
reasonably translate a construct differently, the planners' ROOT.md › Conventions (an agreement of this run) says
which way; every unit follows it.

## Safety & style
- No `unsafe`, no cgo (`import "C"`), no `//go:linkname` outside the boundary layer's files (the paths your brief
  lists for the layer that lets code still in the old language call the Go code: there, cgo `//export` and `unsafe`
  are what it is made of). `tak verify` points at `unsafe.` as advice (REPORT.md lists the ones left); a run's spec may forbid more imports, e.g. `os/exec`, `net`.
- Code is `gofmt`-clean (run `gofmt -w` on your files) and passes `go vet ./...`. Warnings of vet are errors here.
- The `go` line of go.mod is the one ROOT.md sets (a spec's range wins); do not use language or library features
  newer than it (`iter`, range-over-func need 1.23; `min`/`max` builtins 1.21).
- Third-party modules: only those in `.tak/deps/DEPS.md` plus the ROOT sidecar's `extra_packages`; a std_only run has
  none (go.mod with no `require`, no go.sum, no vendor/, no go.work).
- Third-party libraries of the source are reached only through their facade package (`deps.<name>`).

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr text, exit codes, error messages, files written, numeric
  results.
- Output must match byte-for-byte: `fmt` verbs with explicit widths and precision, `strconv` for numbers. A format Go
  does not have needs a helper in the shared utility package named in ROOT.md.
- Errors are values: return `error` (or the plan's error type) as the last result; do not panic across a package's
  exported API. A panic is only for a broken invariant. A signature the spec pins with no `error` result keeps it:
  then a failure the source raises there is told the way the spec says (a panic, a value), never by a new result.

## Data
- Global mutable state → a context struct passed explicitly; if the public API relies on globals, keep them in one
  clearly named file with `sync.Once`/`sync.Mutex` where several goroutines may reach them. Constants → `const`;
  fixed tables → package-level `var` filled once.
- Ordered maps: a Go `map` iterates in random order. Where the order reaches output, keep the keys in a slice.

## Structure
- One Go module at the target root; one source module → one package (a folder), placed where the plan says. Package
  names are short, lower case, no underscores; every package has a package comment (`// Package x ...`) in one file.
- Exported names start with an upper-case letter and have a doc comment. The source's names map to Go names by the
  plan's `api` table (its `target` column), never by guessing: `snake_case` → `CamelCase` is the usual form.
- Executables → `cmd/<name>/main.go` (`package main`) with the same name as the source's program; argv/stdin/stdout
  handling must match exactly (differential tests compare them). Buffer stdout (`bufio.Writer`) and flush before
  exit; `os.Exit` skips deferred calls.

## Tests
- Test translation keeps test names recognisable (`test_foo_bar` → `func TestFooBar(t *testing.T)`), one top-level
  `Test` function per source case (a parametrised source case may be one `Test` with `t.Run` per parameter set), keeps
  every assertion and expected value, and puts tests in `<pkg>/<name>_test.go`: `package <pkg>` for internal functions,
  `package <pkg>_test` for tests through the public API.
