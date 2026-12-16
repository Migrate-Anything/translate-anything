# Java target rulebook

The kit's notes on writing Java code, the same for every source language: a hint for every agent, written by
the kit's authors for the repos they had seen. The bridge notes (`profiles/bridges/<lang>-java/RULES.md`) add how the
source language maps to Java. Follow them where they fit the code; where the code in front of you needs something
else, do what the code needs and list the note in `hints_ignored` of your result, with why. A public signature,
a set of public names or a ban the run's spec pins wins over every note here and in the bridge notes
(a rule that would change it, such as how errors are returned, gives way). Where two agents could
reasonably translate a construct differently, the planners' ROOT.md › Conventions (an agreement of this run) says
which way; every unit follows it.

## Safety & style
- The JDK only, at the language level tak compiles with (`javac --release $TAK_JAVA_RELEASE`, 17 when unset): no
  preview features, no API of a later release. No `sun.misc.Unsafe`, no `jdk.internal.*`, no reflection that opens
  private members (`setAccessible`), no JNI or `native` methods, no `java.lang.foreign`, unless the spec asks for it
  or in the boundary layer's files (the paths your brief lists for the layer that lets code still in the old
  language call the Java code).
- No `@SuppressWarnings` to hide a real problem (an unchecked cast hides a wrong type). Generic types always carry
  their arguments (`List<Node>`, never a raw `List`).
- Third-party libraries: only those in `.tak/deps/DEPS.md` plus the ROOT sidecar's `extra_packages`, each a
  `<dependency>` of the root `pom.xml` (the kit puts them on the class path: no `requires` line for one); a std_only
  run has none. module-info.java requires `java.*` / `jdk.*` modules only, no jar or jmod file is in the tree.
- Exceptions: checked exceptions only where the plan's contracts declare them; never catch `Throwable` or `Error`, and
  never swallow an exception (an empty `catch` needs a comment that says why the source ignores the same failure).

## Behaviour
- Reproduce observable behaviour bug-for-bug: stdout/stderr bytes, exit codes, error codes and messages, files
  written, numeric results. Where the source returns status codes, the Java API returns the same codes (the plan says
  when it throws instead).
- Output must match byte-for-byte: write bytes (`OutputStream`, `byte[]`) when the source writes bytes; a text
  writer names its charset (`StandardCharsets`), never the platform default; `String.format` and `toUpperCase` take
  `Locale.ROOT`. `System.out` is a `PrintStream`: flush it before the program exits, `System.exit` runs no `finally`.
- Integer arithmetic: Java's `int` and `long` wrap silently and are signed. A value the source keeps unsigned is
  masked where it is read (`b & 0xff`, `i & 0xffffffffL`) and compared and divided with the unsigned helpers
  (`Integer.compareUnsigned`, `Integer.divideUnsigned`, `Long.remainderUnsigned`); `>>>` shifts in zeros, `>>`
  copies the sign bit. Write the width the source has, not a wider one that hides an overflow the output shows.

## Data
- Mutable state the source keeps per object stays in that object; process-wide state stays `static` only when the
  source has it there, created once, in the same order. Constants → `static final`; fixed tables → a `static final`
  array filled once (a `static {}` block, or a literal).
- `HashMap` iterates in no set order: where the order reaches output, use `LinkedHashMap` (insertion order) or
  `TreeMap` (sorted), as the source orders it.
- Arrays are objects with their own length: an API that took a pointer and a length takes `byte[] buf, int off,
  int len` (or the plan's form) and never copies the array to get a sub-range when the source writes through it.

## Structure
- One JPMS module: `src/main/java/module-info.java` (its name from the spec, else the source project's in reverse-domain
  form) exports only the packages that make the public API; everything else is in packages it does not export.
  Sources under `src/main/java/<package path>/`, one top-level type per file, named after it. Programs (a `main`) may
  live in their own source root (`src/<name>/java/`) when the spec keeps them out of the library: tak compiles every
  `.java` outside `src/test/`, `examples/` and the build folders as the one module.
- A class that only holds static members has a `private` constructor (else javac adds a public one); a type the source
  does not let callers make or extend is `final` or has no public constructor. Public API members have a Javadoc
  comment. Names keep the source's (the plan's `api` table, its `target` column), in Java's case: types
  `UpperCamel`, methods and fields `lowerCamel`, constants `UPPER_SNAKE`.
- Executables: a class with `public static void main(String[] args)` per source program; argv, stdin and stdout
  handling must match exactly (differential tests compare them).

## Tests
- Test translation writes JUnit 3 style classes that the kit's runner runs (Java has no test framework in its standard
  library, and JUnit is a package): a class named `<Name>Test` with a public no-argument constructor in
  `src/test/java/<package path>/`, one `public void test<SourceName>()` per source test case, `setUp()` / `tearDown()`
  when the source has a fixture. A failed check throws `AssertionError` with a message that says what was expected; a
  test never calls `System.exit`. Keep every assertion and expected value. Test classes may be in the package of the
  code they test (they then reach its package-private members). Data files are read by a path from the target root (the
  tests run there).
