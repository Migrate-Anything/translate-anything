#include "calc.h"
#include <sstream>
#include <stdexcept>
#include <cstdlib>

namespace calc {
std::vector<long> parse(const std::string& list) {
    std::vector<long> out;
    std::stringstream ss(list);
    std::string item;
    while (std::getline(ss, item, ',')) {
        char* end = nullptr;
        long v = std::strtol(item.c_str(), &end, 10);
        if (end == item.c_str() || *end != '\0') throw std::invalid_argument("bad number: " + item);
        out.push_back(v);
    }
    return out;
}

long sum(const std::string& list) {
    long total = 0;
    for (long v : parse(list)) total += v;
    return total;
}
}
