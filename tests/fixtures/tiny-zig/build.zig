const std = @import("std");

pub fn build(b: *std.Build) void {
    const target = b.standardTargetOptions(.{});
    const optimize = b.standardOptimizeOption(.{});

    const calc = b.addModule("tiny_calc", .{
        .root_source_file = b.path("src/calc.zig"),
        .target = target,
    });

    const exe = b.addExecutable(.{
        .name = "tinycalc",
        .root_module = b.createModule(.{
            .root_source_file = b.path("src/main.zig"),
            .target = target,
            .optimize = optimize,
            .imports = &.{.{ .name = "tiny_calc", .module = calc }},
        }),
    });
    b.installArtifact(exe);

    const tests = b.addTest(.{
        .root_module = b.createModule(.{
            .root_source_file = b.path("tests/calc_test.zig"),
            .target = target,
            .optimize = optimize,
            .imports = &.{.{ .name = "tiny_calc", .module = calc }},
        }),
    });
    const test_step = b.step("test", "Run tests");
    test_step.dependOn(&b.addRunArtifact(tests).step);
}
