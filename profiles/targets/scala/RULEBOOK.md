# Scala target rulebook

The kit's notes on writing Scala 3 code (on the JVM), the same for every source language: a hint for every agent.
The bridge notes (composed in the run from the two languages' cards, or `profiles/bridges/<lang>-scala/RULES.md`)
add how the source language maps to Scala. Follow them where they fit the code; where the code in front of you needs
something else, do what the code needs and list the note in `hints_ignored` of your result, with why. A public
signature, a set of public names or a ban the run's spec pins wins over every note here and in the bridge notes.
Where two agents could reasonably translate a construct differently, the planners' ROOT.md › Conventions says which
way; every unit follows it.

## Safety & style
- The Scala standard library and the JDK: no `null` in new code (Option), no `asInstanceOf` to force a type, no
  `@unchecked` to hide a match that is not whole, no reflection that opens private members, no JNI, unless the spec
  asks for it or in the boundary layer's files.
- Third-party libraries: only those in `.tak/deps/DEPS.md` plus the ROOT sidecar's `extra_packages`; a std_only run has
  none (cats, munit, scalatest are libraries).
- Errors: what the plan says (exceptions of a class per kind, or `Either`/`Try` values); never catch `Throwable`
  (use `NonFatal`), never swallow a failure without a comment that says why the source ignores it.

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr bytes, exit codes (`sys.exit`), error messages, files
  written, numeric results.
- Bytes as bytes (`Array[Byte]`, an `OutputStream`); text names its charset (`StandardCharsets.UTF_8`); `f"..."` and
  `String.format` take the locale into account: use `Locale.ROOT` where the source is locale-free.
- Integers: Int and Long wrap silently and are signed; mask a value the source keeps unsigned where it is read
  (`b & 0xff`) and use `Integer.compareUnsigned` and friends; `>>` copies the sign bit, `>>>` shifts in zeros.

## Data
- Immutable values and collections by default (`val`, `List`, `Vector`, `Map`); `scala.collection.mutable` where the
  source changes data in place. `Map`/`Set` iterate in no set order: `ListMap`/`TreeMap` (or a `Vector` of pairs)
  where the order reaches output.
- A value the source can leave empty is `Option`; a kind with data is an `enum` or a sealed trait with case classes.

## Structure
- Sources under `src/main/scala/<package path>/`; programs may live in their own source root
  (`src/<name>/scala/`): the kit compiles every `.scala` outside `src/test/`, `examples/` and the build folders
  together. Names keep the source's (the plan's `api` table): types `UpperCamel`, members `lowerCamel`.
- `build.sbt` is the delivery's build (the deliverer writes it): the kit itself compiles with scalac, with the
  libraries its `"org" %% "name" % "version"` lines name on the class path.

## Tests
- Test translation writes JUnit 3 style classes the kit's runner runs: a class `<Name>Test` with a no-argument
  constructor in `src/test/scala/<package path>/<Name>Test.scala` (the class named after its file), one `def
  test<SourceName>(): Unit` per source test case, `def setUp(): Unit` / `def tearDown(): Unit` when the source has a
  fixture. Assert with `assert(cond, message)` or a small helper object of the tests that throws `AssertionError` with
  both values. A test never calls `sys.exit`. Data files are read by a path from the target root.
