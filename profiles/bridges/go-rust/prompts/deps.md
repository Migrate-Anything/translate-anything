- Go modules: a pure-Rust crate first (`swap`): `github.com/spf13/cobra`/`urfave/cli` → `clap`, `gopkg.in/yaml.*` →
  `serde_yaml`, `github.com/BurntSushi/toml` → `toml`, `github.com/google/uuid` → `uuid`, `golang.org/x/text` →
  `unicode-normalization`/std, `github.com/stretchr/testify` → Rust's asserts (test-only: drop),
  `github.com/sirupsen/logrus`/`go.uber.org/zap` → `log`/`tracing`, `github.com/gorilla/mux`/`gin` → `axum`.
- Small helper modules (e.g. a wildcard matcher, a JSON pretty-printer) that a crate does not cover exactly:
  `rewrite` the functions used, with their observable output.
- Probes are `package main` programs run inside a copy of the source module: import the package, call it, print
  results with `fmt.Println` (sort map keys first).
