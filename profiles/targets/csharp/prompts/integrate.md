- Typical fixes: a type `internal` that another project uses (make it public, or add InternalsVisibleTo), a missing
  ProjectReference from a program to the library, two types with one name in a namespace, a static field initialised
  from another class's static field that is not set yet.
