- A target package is a Zig package in build.zig.zon's `.dependencies` (url and hash, fetched by `zig fetch`). A
  std_only run uses Zig's standard library only (std.mem, std.fmt, std.ArrayList, std.json, and for I/O std.fs before 0.16, std.Io from it).
