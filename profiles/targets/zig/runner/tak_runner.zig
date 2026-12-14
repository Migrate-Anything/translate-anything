//! The kit's test runner inside a Zig test binary (`zig test --test-runner tak_runner.zig`), driven by tak_zig.py:
//!   <binary> list      the names of the tests, one a line, in order
//!   <binary> run <i>   runs test i alone and prints PASS, SKIP, LEAK or `FAIL <error name>` (what std.testing
//!                      prints, `expected 3, found 2`, goes to stderr)
//! One process per test, so a test that never ends or crashes fails alone. The kit's tool: never part of the
//! translation or its delivery.
//!
//! Zig's std changes between releases, and a run builds this file with the compiler it has (a repo may need an old
//! one). So each piece that differs asks std what it has, at compile time, and only the branch taken is compiled:
//!   - arguments and stdout: 0.14 and 0.15 read the arguments with std.process.argsAlloc and write with std.posix;
//!     from 0.16, `main` gets them (std.process.Init.Minimal) and writes through std.Io;
//!   - std.testing.allocator: a DebugAllocator whose `init` is a value and whose deinit says `.leak` (to 0.16), or an
//!     allocator built with `.init(backing, options)` whose deinit counts the leaks (0.17);
//!   - std.testing.io (0.16 on): set up before the test and closed before the leak check, as std's own runner does.
//! Tried on 0.14.1, 0.15.2, 0.16.0 and 0.17.1 (tests/core/test_target_runners.py, TAK_ZIGS).
const std = @import("std");
const builtin = @import("builtin");

const main_gets_args = @hasDecl(std.process, "Init");
const has_test_io = @hasDecl(std.testing, "io_instance");

var arg_buf: [1 << 16]u8 = undefined;

fn say(text: []const u8) void {
    if (comptime main_gets_args) {
        const io = std.Io.Threaded.global_single_threaded.io();
        std.Io.File.stdout().writeStreamingAll(io, text) catch {};
    } else {
        var rest = text;
        while (rest.len > 0) {
            const n = std.posix.write(std.posix.STDOUT_FILENO, rest) catch return;
            rest = rest[n..];
        }
    }
}

pub const main = if (main_gets_args) mainInit else mainArgs;

fn mainInit(init: std.process.Init.Minimal) void {
    var fba = std.heap.FixedBufferAllocator.init(&arg_buf);
    const args = init.args.toSlice(fba.allocator()) catch return;
    run(args);
}

fn mainArgs() void {
    var fba = std.heap.FixedBufferAllocator.init(&arg_buf);
    const args = std.process.argsAlloc(fba.allocator()) catch return;
    run(args);
}

fn startAllocator() void {
    const A = @TypeOf(std.testing.allocator_instance);
    if (comptime @TypeOf(A.init) == A) {
        std.testing.allocator_instance = A.init;
    } else {
        std.testing.allocator_instance = .init(std.heap.page_allocator, .{});
    }
}

fn leaked() bool {
    const r = std.testing.allocator_instance.deinit();
    if (comptime @TypeOf(r) == std.heap.Check) return r == .leak;
    return r != 0;
}

fn run(args: anytype) void {
    if (args.len >= 2 and std.mem.eql(u8, args[1], "list")) {
        for (builtin.test_functions) |t| {
            say(t.name);
            say("\n");
        }
        return;
    }
    if (args.len >= 3 and std.mem.eql(u8, args[1], "run")) {
        const i = std.fmt.parseUnsigned(usize, args[2], 10) catch return;
        if (i >= builtin.test_functions.len) return;
        startAllocator();
        if (comptime has_test_io) std.testing.io_instance = .init(std.testing.allocator, .{});
        const result = builtin.test_functions[i].func();
        if (comptime has_test_io) std.testing.io_instance.deinit();
        if (result) |_| {
            if (leaked()) say("LEAK\n") else say("PASS\n");
        } else |err| {
            if (err == error.SkipZigTest) {
                say("SKIP\n");
            } else {
                say("FAIL ");
                say(@errorName(err));
                say("\n");
            }
        }
    }
}
