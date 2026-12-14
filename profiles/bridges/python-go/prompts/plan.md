- Python's package and module names → Go package names (short, lower case); the `api` table maps each public Python
  name to its Go name (`split` → `Split`, `Token.ttype` → `Token.Type` field or method) and the plan's contracts use
  those names. A spec that lists the Go API wins over any naming you would choose.
- Regular expressions Go's RE2 cannot run (lookaround, backreferences, see the rules) are named in the contract of the
  unit that owns them, with the Python pattern, so the implementer writes code instead.
