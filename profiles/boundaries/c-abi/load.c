/* Load a shared library as a program that links only the C library would (boundary.toml library_load): every
   name it needs must resolve now, from what it says it needs. Prints the loader's error and exits 1 if not. */
#include <dlfcn.h>
#include <stdio.h>

int main(int argc, char **argv) {
    if (argc != 2) {
        fprintf(stderr, "usage: load <library>\n");
        return 2;
    }
    if (!dlopen(argv[1], RTLD_NOW | RTLD_LOCAL)) {
        printf("%s\n", dlerror());
        return 1;
    }
    return 0;
}
