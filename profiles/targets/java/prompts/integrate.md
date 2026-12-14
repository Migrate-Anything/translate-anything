- Typical fixes: a package not exported (or exported that should not be) in module-info.java, a `requires` for a JDK
  module the code uses (`java.logging`), a member package-private that another package calls, two files that declare
  one class, a cycle between static initializers that read each other's fields at class-load time (move the shared
  table down), a missing `import`.
