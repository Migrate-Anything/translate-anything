#include <cstdio>
#include <stdexcept>
#include "calc.h"

int main(int argc, char** argv) {
    if (argc < 2) { std::fprintf(stderr, "usage: tinycalc LIST\n"); return 2; }
    try {
        std::printf("%ld\n", calc::sum(argv[1]));
    } catch (const std::invalid_argument& e) {
        std::fprintf(stderr, "error: %s\n", e.what());
        return 1;
    }
    return 0;
}
