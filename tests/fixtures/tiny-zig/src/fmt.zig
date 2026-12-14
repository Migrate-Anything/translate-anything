const std = @import("std");

/// Writes a total as text into buf.
pub fn showTotal(buf: []u8, x: i64) ![]u8 {
    return std.fmt.bufPrint(buf, "{d}", .{x});
}
