- A target package is a PyPI distribution (its import name may differ: PyYAML is `yaml`); declare it in
  pyproject.toml's `dependencies`. A std_only run uses the standard library only (json, re, pathlib, argparse,
  dataclasses, decimal, datetime, unittest).
