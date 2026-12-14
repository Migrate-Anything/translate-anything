- The target is one gem at the target repo root: `lib/<name>.rb` and files under `lib/<name>/`; a node's
  `target_module` is a file or folder under `lib/<name>/`; programs in `exe/`.
- Contracts are Ruby: each public module, class and method with its parameters (keyword arguments named), what it
  returns and the error classes it raises (documented in a comment, YARD style), constants with their values. Name
  every item as the plan's `api` table says.
- ROOT: put `lib/<name>.rb` (the requires), the Gemfile (no gem in a std_only run) and `.gitignore` in
  integration_files.
