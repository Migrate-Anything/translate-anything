- Match C integer semantics deliberately, at each site: the masks on reads of unsigned bytes and shorts, `>>>` for
  unsigned shifts, the unsigned compare and divide helpers, `long` for a value that passes 2^31.
- Keep the C control flow where output or state depends on it (the order of checks, a fall-through, a `goto` turned
  into a labeled loop): a "cleaner" order changes which error a bad input gives.
