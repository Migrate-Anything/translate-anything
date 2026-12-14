#pragma once
#include <string>
#include <vector>

namespace calc {
// Adds the numbers in a comma-separated list ("1,2,3" -> 6). Throws std::invalid_argument on a bad number.
long sum(const std::string& list);
std::vector<long> parse(const std::string& list);
}
