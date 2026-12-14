# C → Java bridge rules

How C maps to Java. They add to the Java target rulebook (profiles/targets/java/RULEBOOK.md).

## Memory & ownership
- `malloc`/`free` pairs → objects and arrays the garbage collector frees; a C `*_free` / `*_end` function stays in
  the API when the source has it (it resets the object's state and gives back what the caller's hooks gave).
- Pointer + length → `byte[]` (or the element's array type) with an `int` offset and length; a pointer that walks a
  buffer → the array plus an index field or local. Pointer arithmetic, `p - base`, `p < end` → index arithmetic on
  that one array. Never copy a sub-range (`Arrays.copyOfRange`) where C writes through the pointer: the caller's
  array must change.
- Out-parameters → a one-element array (`int[] len`), a small result object, or a field of the object, as the plan's
  contract says; keep the order of the other parameters.
- A caller's own allocator (a struct of `alloc`/`free` function pointers, an `opaque` value passed to them): an
  interface with the same methods, called exactly where and as often as C calls them, with the same sizes, in the
  same order, even when the Java code then uses `new` for the memory itself; what C frees through it is given back
  through it. ROOT's `alloc` decision says which allocations go through it.
- `memcpy` / `memmove` → `System.arraycopy` (it handles overlap like `memmove`); `memset` → `Arrays.fill`;
  `memcmp` → a loop or `Arrays.compareUnsigned` over the same range (bytes compare unsigned in C).

## Errors
- Return codes stay return codes (`int`), with the same values as named constants; `NULL` results stay `null`.
  `errno` → the code the plan names (a field, a return value). An error message C keeps in a struct field stays a
  field with the same text. Throw only where the spec asks for exceptions; a `RuntimeException` never crosses the
  public API in place of a status code.
- `abort()` / `assert()` on a broken invariant → `throw new IllegalStateException(...)`.

## Numbers & overflow
- Types: `char`/`signed char`/`unsigned char` → `byte` (signed in Java: `b & 0xff` to read it as 0..255); `short` →
  `short`; `int` → `int`; `long` → `long` on LP64 (64 bits; on the source's own platform otherwise); `size_t`,
  `ptrdiff_t` → `long` where the value can pass 2^31, else `int` (array indexes are `int`); `uint32_t`/`unsigned` →
  `int` holding the same 32 bits, read with `Integer.toUnsignedLong`, compared with `Integer.compareUnsigned`, divided
  with `Integer.divideUnsigned`/`remainderUnsigned`; `uint64_t` → `long` with the `Long` unsigned helpers. A
  `double` stays `double`, a `float` stays `float` (C computes in the declared type unless the source says
  otherwise).
- C promotes small types to `int` before arithmetic, and `unsigned` wins over `int` in a mixed expression: in Java,
  mask each `byte`/`short` read (`& 0xff`, `& 0xffff`) where C has an unsigned type, and decide each comparison of
  a signed and an unsigned value as C's conversion rules do (`-1 < 1u` is false in C).
- Shifts: `>>` of an unsigned value → `>>>`; a shift count of the type's width or more is undefined in C and masked
  to 5 (int) or 6 (long) bits in Java: keep the source's guard. Division truncates toward zero in both; `%` takes the
  dividend's sign in both.
- Wraparound is defined for C's unsigned types and is the same bits in Java; signed overflow is undefined in C, so
  the source does not rely on it: no extra checks.

## Strings & bytes
- A `char*` is bytes: C never promises an encoding. It stays `byte[]` (with its length) in the code and in the types
  between units, written out as bytes. A `String` only where the text is really text the program builds itself
  (fixed messages, version strings) and every path keeps it ASCII or converts it with a named charset at the edge;
  ROOT's `text` decision says which.
- NUL-terminated strings with no length: the bytes up to the first 0; a C string literal given to the API → the
  bytes of its ASCII text. `strlen`, `strcmp`, `strchr` → small helpers over `byte[]` in the shared utility class.
- `char` literals that are bytes (`'\n'`, `'A'`) are `byte` or `int` values in Java, not `char` (a Java `char` is a
  UTF-16 unit).

## Collections
- Structs → classes with the same fields (public when callers in the source read and write them, else private
  or package-private); a struct copied by value (`a = b`) → a copy method where the copy matters.
- Arrays of structs → arrays of objects (created once), or parallel primitive arrays when the source indexes a hot
  table (`short[] code, len`); intrusive lists and trees → object references or indexes into an array.
- `union` → separate fields, or one field read two ways with the same bits (`Float.floatToRawIntBits`);
  tagged unions → a class per case or a tag field, as the plan says.

## Generics, templates & macros
- `#define` constants → `static final` constants (an `int` / `long` with the same value and type); function-like
  macros → `static` methods (the JIT inlines them), or the code written out where a macro changes control flow
  (`return` inside a macro) or its arguments.
- `#ifdef` feature switches → the default configuration of the source's build, unless ROOT.md lists the switch as
  a setting; the others are noted in the plan.
- Function pointers → an interface (a JDK functional interface where one fits: `IntUnaryOperator`), a table of them
  → an array of that interface, or a `switch` on an index when the table is fixed.
- `goto` → a labeled loop with `break label` / `continue label`, or a state variable in a loop over a `switch`;
  C `switch` fall-through stays fall-through (Java's `switch` falls through the same way without `break`).

## Concurrency
- C objects are plain memory any thread may use; keep that: no `synchronized` the source does not have, no
  `ThreadLocal` lookup tables. What C lets two threads share (a table filled once) is filled once, safely published
  (`static final`, or a holder class). ROOT's `threads` decision says what the source allows.

## I/O & output format
- `printf`-family output must match byte-for-byte: `String.format(Locale.ROOT, ...)` covers `%d %s %x %c` with
  widths; `%u` → `Integer.toUnsignedString`; `%ld %lu %zu` → the Java width of the value; `%g`/`%e`/`%a` and `%.*`
  differ from Java's: a helper in the shared utility class. Write the result's bytes, not through `println`.
- `FILE*` → `InputStream` / `OutputStream` (buffered), `RandomAccessFile` for `fseek`/`ftell`; `fopen` modes map to
  the stream kinds (`"a"` appends); `errno` text (`strerror`) is the C library's English message for the code: a
  table of the ones the source can print. `stdin`/`stdout`/`stderr` → `System.in`/`System.out`/`System.err` (flush
  before exit).
- `argv[0]` has no Java equivalent: a program that prints or reads its own name gets it as the spec says (a system
  property its launcher sets), else the source's program name.

## Globals
- `static` and file-level variables follow the target rulebook's rule on state; tables C fills once at start (or
  generates into a header) → `static final` arrays filled in a `static {}` block or written as literals (a big
  literal over 64 KB of bytecode must be split, or filled by a loop); ROOT's `globals` decision says which stay
  global.

## Structure
- Each C file (or a header and its `.c`) → a class in the package of its module; `static` functions → `private
  static` methods; functions the public headers declare → public methods of the public types the spec or the plan
  maps them to (a C prefix `foo_bar_x()` → `Bar.x()` when the plan says so).
- `main` → a class with `public static void main(String[] args)`; `argc`/`argv` → `args` (without the program name);
  `exit(n)` → `System.exit(n)` after flushing; `return n` from `main` → the same exit code.
- No JNI, no `native`: the C code is rewritten, never called.

## Tests
- C test programs (a `main` that calls test functions and exits non-zero on failure, assert macros,
  minunit/cmocka/Unity/greatest) → one `public void test<Name>()` per C test case in a `<Name>Test` class; C
  `assert(x)` / `TEST_ASSERT_EQUAL(a, b)` → a check that throws `AssertionError` with both values. A test program
  that compares output with a golden file → a test that runs the code, captures the bytes and compares them with the
  fixture (copied under `src/test/resources/`).
- C test frameworks vendored in the repo (unity/, a `minunit.h`) are support files: their Java side is the small
  check helper, not a translation of the framework.
