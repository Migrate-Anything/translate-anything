#include <gtest/gtest.h>
#include "../src/calc.h"

TEST(Calc, SumsAList) { EXPECT_EQ(calc::sum("1,2,3"), 6); }

TEST(Calc, OneNumber) { EXPECT_EQ(calc::sum("42"), 42); }

TEST(Calc, BadNumberThrows) { EXPECT_THROW(calc::sum("1,x"), std::invalid_argument); }
