- Typical fixes: a file `lib/<name>.rb` does not require, a constant used before the file that defines it is loaded
  (require order), two files that reopen one class with clashing methods, a program in `exe/` without its shebang or
  its `require`.
