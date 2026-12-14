- One test: `go test -count=1 -run '^TestName$' ./<package folder>/` (add `-v` for its log); ok to run directly.
- No `unsafe`, no stubs, no modules beyond `.tak/deps/DEPS.md` and ROOT `extra_packages`; run `gofmt -w` on what you
  change.
