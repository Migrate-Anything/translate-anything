- Typical fixes: a name `lib/<name>.dart` does not export, an import of `lib/src/...` by a relative path from bin/
  (use `package:<name>/...`), two libraries that export one name, a top-level variable read before the value it
  depends on is set (top-level variables are lazy).
