const std = @import("std");
const calc = @import("tiny_calc");

pub fn main(init: std.process.Init) !u8 {
    const args = try init.minimal.args.toSlice(init.arena.allocator());
    if (args.len < 2) {
        std.debug.print("usage: tinycalc LIST\n", .{});
        return 2;
    }
    const total = calc.sum(args[1]) catch {
        std.debug.print("error: bad number in \"{s}\"\n", .{args[1]});
        return 1;
    };
    var out: [1024]u8 = undefined;
    var w: std.Io.File.Writer = .init(.stdout(), init.io, &out);
    var buf: [32]u8 = undefined;
    try w.interface.print("{s}\n", .{try calc.showTotal(&buf, total)});
    try w.interface.flush();
    return 0;
}
