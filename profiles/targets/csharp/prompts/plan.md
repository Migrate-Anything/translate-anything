- The target is a .NET solution without a .sln: the library project `src/<Name>/<Name>.csproj` (and an Exe project per
  program under `src/`), common properties in the root's Directory.Build.props; a node's `target_module` is a folder
  of a project or one `.cs` file.
- Contracts are C#: public types with every member's signature (nullable annotations), records, enums with their
  values, constants, the exceptions each member throws (XML doc comments). Name every item as the plan's `api` table
  says.
- ROOT: put Directory.Build.props (Nullable, ImplicitUsings), the project files (TargetFramework net8.0, no
  PackageReference in a std_only run) and `.gitignore` in integration_files.
