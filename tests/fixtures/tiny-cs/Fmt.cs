using System.Globalization;

namespace Tiny.Calc.Text
{
    public static class Fmt
    {
        public static string Format(int x) => x.ToString(CultureInfo.InvariantCulture);
    }
}
