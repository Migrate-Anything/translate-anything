const std = @import("std");
const calc = @import("tiny_calc");

// not an import: const x = @import("not_a_module.zig");
const note = "@import(\"also_not.zig\")";

test "sums a list" {
    try std.testing.expectEqual(@as(i64, 6), try calc.sum("1, 2,3"));
    var buf: [32]u8 = undefined;
    try std.testing.expectEqualStrings("-4", try calc.showTotal(&buf, -4));
}

test "a bad number is an error" {
    try std.testing.expectError(calc.Error.BadNumber, calc.sum("1,x"));
    try std.testing.expect(note.len > 0);
}
