- Typical choices: `PyYAML`→`serde_yaml`, `networkx`→`petgraph`, `GitPython`→`git2`, `requests`/`httpx`→
  `reqwest`, `Jinja2`→`minijinja` (shim: filters and whitespace differ), `rich`/`colorama`→`indicatif`/
  `owo-colors` or drop, `psutil`→`sysinfo`, `pathspec`→`ignore`, `tree-sitter*`→`tree-sitter` + grammar crates.
- Frameworks get conventions, not facades: `pydantic`/`pydantic-settings` → serde structs + validate fns,
  `fastapi`+`uvicorn` → `axum` with the same routes and JSON, `click`/`typer`/`argparse` → `clap` derive.
- LLM SDKs (`openai`, `anthropic`, `litellm`, agent frameworks): usually `rewrite` of the few calls used,
  behind a facade, with `io: "llm"` and the env vars the source reads for base URL and key.
- Logging/telemetry (`logging` config, `logfire`, `sentry`) → `drop` in favour of `tracing`.
- Probes: `print(json.dumps(result, sort_keys=True, default=str))` keeps output deterministic.
