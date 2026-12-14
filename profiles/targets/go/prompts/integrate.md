- Typical fixes: import paths (`<module path>/<folder>`), an import cycle (move the shared type down), a name that is
  unexported (lower case) but used from another package, a missing package comment, `go.mod`'s module path or `go`
  line.
