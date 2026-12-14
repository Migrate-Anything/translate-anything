# Mixed build: c-abi (the generic half)

Goal: the old build of the whole repo still works, with this module's old C code replaced by the target's static
library. The boundary-designer's answer says how to build that library and what the link line needs (`build_cmd`,
`artifact`, `link_flags`); the target's out face `c-abi` is its draft.

1. Delete the module's C source files from the old build's lists and from the tree, so nothing can still compile
   them. Keep the headers callers include (`keep_globs`).
2. Build the module's package as a static library with the target's command and link it where the old object files
   or library were linked, with the system libraries the answer names.
3. The old build command must succeed unchanged otherwise, and its programs and tests must run.
Keep the patch small: only the build files, the kept headers' forwarding and the deleted sources change.
