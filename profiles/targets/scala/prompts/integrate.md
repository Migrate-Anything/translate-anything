- Typical fixes: two files that declare one top-level name in a package, a member `private` that another package
  calls, a missing `import`, an object whose initializer reads another object that is not ready yet (initialisation
  order on first use), an implicit/given that two packages define.
