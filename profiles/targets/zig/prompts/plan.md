- The target is one Zig library module, `src/root.zig`, named by build.zig.zon's `.name`, and files it imports under
  `src/`; programs are `src/<name>.zig` with `pub fn main`. A node's `target_module` is one `.zig` file.
- Contracts are Zig: pub functions with every parameter and return type (error unions with their error sets, the
  allocator parameter of every function that allocates), pub structs and tagged unions, constants with their values.
  Name every item as the plan's `api` table says.
- ROOT: put `build.zig.zon` (`.name`, `.version`, `.fingerprint`, an empty `.dependencies` in a std_only run),
  `src/root.zig` (the `pub const x = @import("x.zig")` lines of the API), build.zig and `.gitignore` in
  integration_files.
