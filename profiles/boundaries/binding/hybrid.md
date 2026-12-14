# Mixed build: binding (the generic half)

Goal: the old build of the whole repo still works, with this module's old C++ code replaced by the target's library,
and the callers in C++ compiled unchanged against the facade headers.

1. Delete the module's C++ source files from the old build's lists and from the tree. Keep its headers.
2. Do not edit the headers tak lists as facade headers: before every build of the callers tak copies the facade
   header over the old one. The other headers stay as they are.
3. Build the target's library with the command of the boundary-designer's answer (or the target's out face), and
   link it where the old objects were linked, with the libraries it says the link line needs.
4. Build the callers with the old flags: they must compile against the facade headers as they are.
5. A link error naming a member or a function of the module, or a compile error that a class has no such member: the
   patch is right, the target lacks it. Finish the patch; tak sends the error to the unit that owns the layer.
Keep the patch small: only the build files and the deleted sources change.
