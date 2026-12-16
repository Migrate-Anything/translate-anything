# Kotlin target rulebook

The kit's notes on writing Kotlin code (on the JVM), the same for every source language: a hint for every agent.
The bridge notes (composed in the run from the two languages' cards, or `profiles/bridges/<lang>-kotlin/RULES.md`)
add how the source language maps to Kotlin. Follow them where they fit the code; where the code in front of you
needs something else, do what the code needs and list the note in `hints_ignored` of your result, with why. A
public signature, a set of public names or a ban the run's spec pins wins over every note here and in the bridge
notes. Where two agents could reasonably translate a construct differently, the planners' ROOT.md › Conventions
says which way; every unit follows it.

## Safety & style
- The Kotlin standard library and the JDK: no `!!` where a null is possible (handle it: `?:`, `requireNotNull` with
  a message), no `@Suppress` to hide a real warning, no `sun.misc.Unsafe`, no reflection that opens private members,
  no JNI `external fun`, unless the spec asks for it or in the boundary layer's files.
- Third-party libraries: only those in `.tak/deps/DEPS.md` plus the ROOT sidecar's `extra_packages`; a std_only run
  has none (kotlinx.* are libraries, not the standard library).
- Errors: exceptions of a class per kind a caller tells apart (or the plan's sealed result type); never catch
  `Throwable`; never swallow an exception without a comment that says why the source ignores the same failure.

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr bytes, exit codes (`exitProcess`), error messages, files
  written, numeric results.
- Bytes are written as bytes (`ByteArray`, an `OutputStream`); text names its charset (`Charsets.UTF_8`), never the
  platform default; `String.format` and `uppercase()` take `Locale.ROOT` where the source is locale-free.
- Integers: Int and Long wrap silently and are signed; a value the source keeps unsigned is `UInt`/`ULong`/`UByte`
  (or masked where it is read: `b.toInt() and 0xff`); `shr` copies the sign bit, `ushr` shifts in zeros. Write the
  width the source has.

## Data
- `val` and read-only `List`/`Map` unless the code changes them; `mutableListOf`/`LinkedHashMap` where it does.
  `mapOf`/`HashMap`: use `LinkedHashMap` (the default of `mutableMapOf`) or `sortedMapOf` where the order reaches
  output, as the source orders it.
- A value the source can leave empty is `T?`; a kind with data is a sealed class; a fixed set is an `enum class`.
- Process-wide state stays in an `object` (or top-level `val`) only when the source has it there.

## Structure
- Sources under `src/main/kotlin/<package path>/`, packages that mirror the folders; programs (a top-level
  `fun main`) may live in their own source root (`src/<name>/kotlin/`) when the spec keeps them out of the library:
  the kit compiles every `.kt` outside `src/test/`, `examples/` and the build folders together.
- Visibility: public for the plan's API, `internal` for what only the module uses (tests are compiled as another
  module: they reach public names only), `private` per file or class. Names keep the source's (the plan's `api`
  table): types `UpperCamel`, functions and properties `lowerCamel`, constants `UPPER_SNAKE` (`const val`).
- `build.gradle.kts` is the delivery's build (the deliverer writes it): the kit itself compiles with kotlinc, with
  the libraries its `implementation("group:artifact:version")` lines name on the class path.

## Tests
- Test translation writes JUnit 3 style classes the kit's runner runs: a class `<Name>Test` with a no-argument
  constructor in `src/test/kotlin/<package path>/<Name>Test.kt` (the class named after its file), one `fun
  test<SourceName>()` per source test case, `fun setUp()` / `fun tearDown()` when the source has a fixture. Assert
  with kotlin.test (`assertEquals`, `assertFailsWith`, `assertTrue`): no JUnit, no `@Test` annotations. A test never
  calls `exitProcess`. Data files are read by a path from the target root.
