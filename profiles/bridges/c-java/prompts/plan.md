- Decide in each contract who owns each buffer and how a pointer becomes an array: the array, its offset and its
  length, and which of them the callee advances (a struct field `next_in` → an array field and an index field).
- Map the C names to Java names once, in the `api` table: the prefix of a C function names the class (or the spec's
  type) its method lives in.
