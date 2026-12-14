- Typical fixes: a class whose file or namespace does not match PSR-4 (the autoloader cannot find it), a missing
  `use`, a program in `bin/` that does not require the autoloader, a function file not listed in composer.json's
  `autoload.files`.
