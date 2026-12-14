using System.Collections.Generic;
using Tiny.Calc;
using Xunit;
using static Tiny.Calc.Calculator;

namespace Tiny.Calc.Tests;

public class CalcTests
{
    [Fact]
    public void AddsTwoNumbers() => Assert.Equal(5, Add(2, 3));

    [Theory]
    [InlineData("1, 2,3", new[] { 1, 2, 3 })]
    [InlineData("4", new[] { 4 })]
    public void ParsesAList(string line, int[] want) => Assert.Equal(new List<int>(want), Calculator.Parse(line));

    [Fact]
    public void WritesJson() => Assert.Equal("[1,2]", Calculator.ToJson(new List<int> { 1, 2 }));
}
