- npm packages: a pure-Rust crate first (`swap`): `lodash` → std iterators (usually `drop`), `chalk`/`kleur` →
  `owo-colors` (or `drop`), `commander`/`yargs` → `clap`, `semver` → `semver`, `js-yaml`/`yaml` → `serde_yaml`,
  `axios`/`node-fetch` → `reqwest`, `express`/`fastify` → `axum`, `uuid` → `uuid`, `date-fns`/`dayjs` →
  `chrono`/`time`, `glob`/`minimatch` → `globset`, `debug` → `log`. `@types/*`, bundlers, linters, test runners
  and TS tooling are dev-only: `drop`.
- Small validation helpers (`is-email`, `is-url`, `is-uuid`): `rewrite` the few lines used.
- Probes are small `.mjs` (or `.ts`) scripts run inside a copy of the source with its packages installed:
  `import` the package, call it, `console.log(JSON.stringify(result))`.
