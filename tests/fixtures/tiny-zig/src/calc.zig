//! Adds the numbers in a comma-separated list ("1,2,3" -> 6).
const std = @import("std");
const fmt = @import("fmt.zig");

pub const showTotal = fmt.showTotal;

pub const Error = error{BadNumber};

pub fn sum(list: []const u8) Error!i64 {
    var total: i64 = 0;
    var it = std.mem.splitScalar(u8, list, ',');
    while (it.next()) |item| {
        const v = std.fmt.parseInt(i64, std.mem.trim(u8, item, " "), 10) catch return Error.BadNumber;
        total += v;
    }
    return total;
}
