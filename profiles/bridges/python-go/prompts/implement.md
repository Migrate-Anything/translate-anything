- Port what a regular expression does, not its text, when it uses lookaround or backreferences; keep Python's
  Unicode-aware `\w`, `\d`, `\s` with `\pL`/`\pN` classes.
- Offsets and lengths that reach the API or the output count what Python counts (code points), per ROOT's `text`
  decision.
