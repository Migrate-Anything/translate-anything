- Replace every `panic(nil)` stub in your files; keep the contract's exported signatures; add unexported helpers
  freely.
- Run `gofmt -w` on your files; `go vet ./<your package>/...` must be clean.
