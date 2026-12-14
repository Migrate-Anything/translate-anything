- The target is one Python package (a folder with `__init__.py`) at the target repo root or under `src/`; a node's
  `target_module` is a module (a `.py` file) or a subpackage of it.
- Contracts are Python: public functions and classes with full type hints, dataclasses for records, module-level
  constants with their values, the exceptions each public function raises. Name every item as the plan's `api` table
  says (snake_case functions, CamelCase classes).
- ROOT: put `pyproject.toml` (name, version, no dependencies in a std_only run, `[project.scripts]` for programs) and
  `.gitignore` in integration_files.
