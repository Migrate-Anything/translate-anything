- One file `tests/<name>_test.zig` per source test file: `const std = @import("std");` and the library by its module
  name (build.zig.zon's `.name`), one `test "<source case name>" { ... }` per source case, `try
  std.testing.expectEqual(expected, actual)` (and expectEqualStrings, expectError). Allocate with
  `std.testing.allocator` and free: a leak fails the test.
- A helper file the tests share sits in `tests/` without the `_test` suffix and is imported by a relative path.
- Data files: by a path from the target root. Never call `std.process.exit` in a test.
