- Typical fixes: two files that declare one top-level name in a package, a class `internal` that another package of
  the module calls through public API, a missing `import`, an `object` whose initializer reads another object that is
  not ready yet (move the shared table into one), a top-level function a Java caller needs under its old class name
  (`@file:JvmName`).
