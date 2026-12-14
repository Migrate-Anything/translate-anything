using System;
using System.Collections.Generic;
using Newtonsoft.Json;
using Tiny.Calc.Text;

namespace Tiny.Calc;

public static class Calculator
{
    public static int Add(int a, int b) => a + b;

    public static List<int> Parse(string line)
    {
        var output = new List<int>();
        foreach (var part in line.Split(',', StringSplitOptions.RemoveEmptyEntries))
        {
            output.Add(int.Parse(part.Trim()));
        }
        return output;
    }

    public static string ToJson(List<int> xs) => JsonConvert.SerializeObject(xs);

    public static string Sum(int a, int b) => Fmt.Format(Add(a, b));
}
