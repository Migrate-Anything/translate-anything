# C# target rulebook

The kit's notes on writing C# (.NET 8) code, the same for every source language: a hint for every agent. The bridge
notes (composed in the run from the two languages' cards, or `profiles/bridges/<lang>-csharp/RULES.md`) add how the
source language maps to C#. Follow them where they fit the code; where the code in front of you needs something
else, do what the code needs and list the note in `hints_ignored` of your result, with why. A public signature, a set
of public names or a ban the run's spec pins wins over every note here and in the bridge notes. Where two agents could
reasonably translate a construct differently, the planners' ROOT.md › Conventions says which way; every unit follows
it.

## Safety & style
- The .NET base class library; a NuGet package only from `.tak/deps/DEPS.md` plus the ROOT sidecar's
  `extra_packages` (a std_only run has none). Nullable reference types on; no `!` to silence a null warning, no
  `unsafe`, no `dynamic`, no reflection into private members, no `#pragma warning disable`, unless the spec asks for it
  or in the boundary layer's files.
- Errors: exceptions of a class per kind a caller catches (ArgumentException, InvalidOperationException, FormatException
  or the plan's own); never `catch (Exception)` without rethrowing or a comment that says why the source ignores it.

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr bytes, exit codes (`Environment.Exit`, Main's return),
  error messages, files written, numeric results.
- Bytes are `byte[]`/`Span<byte>`; text names its encoding (`new UTF8Encoding(false)`: no BOM); formatting and
  parsing take `CultureInfo.InvariantCulture` where the source is locale-free. `Console.Out` may be buffered: flush
  before `Environment.Exit`.
- int and long wrap silently in an unchecked context; `checked` where the source fails on overflow. Integer division
  truncates toward zero. `double.ToString("R")` round-trips: format as the source prints.

## Data
- `List<T>`, `Dictionary<K,V>` (no promised order: `SortedDictionary` or a list where the order reaches output),
  records for values, enums for fixed sets, `T?` for absence, `ReadOnlySpan<T>` for views of buffers.

## Structure
- One or more projects under `src/<Name>/<Name>.csproj` (a class library; a program is an Exe project that references
  it), file-scoped namespaces matching the folders, one public type per file named after it; common properties
  (Nullable, ImplicitUsings, LangVersion) in the root's Directory.Build.props. Names keep the source's (the plan's
  `api` table) in C#'s case: `PascalCase` types and members, `camelCase` locals and parameters.

## Tests
- Test translation writes `.cs` files under `tests/` (no project: the kit compiles them with the program): a public
  class `<Name>Tests` per source test file with one `public void Test<SourceName>()` per source case (or `public async
  Task`), `SetUp()`/`TearDown()` for a fixture, checking through a small helper of the tests that throws an exception
  whose type name holds `Assert` (the runner reads it as a failure). No xUnit, NUnit or MSTest (packages). Keep every
  assertion and expected value; a test never calls `Environment.Exit`.
