- Say in the contracts which `(T, error)` functions become `Result`, which sentinel errors become variants, and
  which nil-able values become `Option`.
- Methods of one type spread over several files belong to one module: plan them with their type.
- Say where slices are borrowed (`&[T]`) and where they are owned (`Vec<T>`), once, so callers agree.
