- The target is one Dart package at the target repo root: the library `lib/<name>.dart` (exports), modules under
  `lib/src/`, programs under `bin/`; a node's `target_module` is a `.dart` file under lib/src/ (or bin/).
- Contracts are Dart: public classes, functions and typedefs with every typed signature (nullability), constants with
  their values, the exceptions each function throws (documented). Name every item as the plan's `api` table says.
- ROOT: put pubspec.yaml (name, sdk constraint, no dependencies in a std_only run), `lib/<name>.dart` (the exports)
  and `.gitignore` in integration_files.
