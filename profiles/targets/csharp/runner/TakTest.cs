// The kit's test runner for the C# target, compiled into the throwaway test project tak_dotnet.py makes (the .NET SDK
// alone, so a std_only run uses it too: xUnit, NUnit and MSTest are NuGet packages; why a runner of the kit:
// tak_dotnet.py). Its Main:
//
//   TakTests --tests <test folder> [--only <ids>] [--timeout 600] [--list]
//
// Runs every public class of this assembly whose name ends in `Tests` or `Test`, with a public no-argument
// constructor: each `public void Test*()` (or `public Task Test*()`) with no parameter, on a new instance, between
// `SetUp()` and `TearDown()` when the class has them; a test is named `Class > Method` and belongs to the test file that
// declares its class. An exception fails a test: a failure when its type's name holds `Assert` (the tests' own helper
// throws one, or Debug.Assert's), an error otherwise; a test running longer than --timeout seconds fails alone. Prints JUnit XML on stdout and a line per failure on stderr; exits 0 when every test passed.
// --only `<file>#<name>` ids joined by commas; --list: the tests, none run. The kit's tool: never part of the
// translation or its delivery.
#nullable enable
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;

internal static class TakTestRunner
{
    private sealed class Case
    {
        public string File = "", Name = "", Status = "pass", Message = "", Detail = "", Out = "";
        public double Seconds;
    }

    public static int Main(string[] args)
    {
        var opt = new Dictionary<string, string>();
        for (var i = 0; i < args.Length; i++)
        {
            if (args[i] == "--list") opt["--list"] = "1";
            else if (i + 1 < args.Length) opt[args[i]] = args[++i];
        }
        var list = opt.ContainsKey("--list");
        var tests = opt.GetValueOrDefault("--tests", "tests");
        var timeout = int.Parse(opt.GetValueOrDefault("--timeout", "600"));
        var only = new HashSet<string>(opt.GetValueOrDefault("--only", "").Split(',', StringSplitOptions.RemoveEmptyEntries)
            .Select(s => s.Trim()));
        // the file that declares each class (by its name, as the test files spell it)
        var fileOf = new Dictionary<string, string>();
        if (Directory.Exists(tests))
        {
            foreach (var f in Directory.GetFiles(tests, "*.cs", SearchOption.AllDirectories).OrderBy(x => x, StringComparer.Ordinal))
            {
                var rel = Path.GetRelativePath(Directory.GetCurrentDirectory(), f).Replace('\\', '/');
                foreach (Match m in Regex.Matches(File.ReadAllText(f), @"\bclass\s+([A-Za-z_]\w*)"))
                    fileOf.TryAdd(m.Groups[1].Value, rel);
            }
        }
        var cases = new List<Case>();
        var types = Assembly.GetExecutingAssembly().GetTypes()
            .Where(t => t.IsClass && t.IsPublic && !t.IsAbstract && (t.Name.EndsWith("Tests") || t.Name.EndsWith("Test"))
                        && t.GetConstructor(Type.EmptyTypes) != null && fileOf.ContainsKey(t.Name))
            .OrderBy(t => fileOf[t.Name], StringComparer.Ordinal).ThenBy(t => t.Name, StringComparer.Ordinal);
        foreach (var t in types)
        {
            var file = fileOf[t.Name];
            var methods = t.GetMethods(BindingFlags.Public | BindingFlags.Instance)
                .Where(m => m.Name.StartsWith("Test") && m.GetParameters().Length == 0
                            && (m.ReturnType == typeof(void) || typeof(Task).IsAssignableFrom(m.ReturnType)))
                .OrderBy(m => m.MetadataToken);
            foreach (var m in methods)
            {
                var k = new Case { File = file, Name = $"{t.Name} > {m.Name}" };
                if (only.Count > 0 && !only.Contains($"{file}#{k.Name}")) continue;
                if (!list) Run(t, m, k, timeout);
                cases.Add(k);
                if (k.Status != "pass") Console.Error.WriteLine($"FAIL {file} {k.Name}: {k.Message}");
            }
        }
        Console.Out.Write(Xml(cases));
        Console.Out.Flush();
        Console.Error.WriteLine($"{cases.Count} tests, {cases.Count(k => k.Status != "pass")} failed");
        var code = list || cases.All(k => k.Status == "pass") ? 0 : 1;
        Environment.Exit(code);         // a test still running after its time limit does not keep the process alive
        return code;
    }

    private static void Run(Type t, MethodInfo m, Case k, int timeout)
    {
        var so = Console.Out;
        var se = Console.Error;
        var buf = new StringWriter();
        Exception? err = null;
        var start = DateTime.UtcNow;
        var th = new Thread(() =>
        {
            try
            {
                var o = Activator.CreateInstance(t)!;
                var setUp = t.GetMethod("SetUp", Type.EmptyTypes);
                var tearDown = t.GetMethod("TearDown", Type.EmptyTypes);
                setUp?.Invoke(o, null);
                try
                {
                    var r = m.Invoke(o, null);
                    if (r is Task task) task.GetAwaiter().GetResult();
                }
                finally
                {
                    tearDown?.Invoke(o, null);
                }
            }
            catch (Exception e)
            {
                err = e is TargetInvocationException tie && tie.InnerException != null ? tie.InnerException : e;
            }
        }) { IsBackground = true };
        Console.SetOut(buf);
        Console.SetError(buf);
        th.Start();
        var done = th.Join(TimeSpan.FromSeconds(timeout));
        Console.SetOut(so);
        Console.SetError(se);
        k.Seconds = (DateTime.UtcNow - start).TotalSeconds;
        k.Out = buf.ToString();
        if (!done)
        {
            k.Status = "error";
            k.Message = $"the test ran longer than {timeout} s (stopped)";
        }
        else if (err != null)
        {
            var name = err.GetType().Name;
            k.Status = name.Contains("Assert") ? "failure" : "error";
            k.Message = $"{err.GetType().FullName}: {err.Message}";
            k.Detail = err.StackTrace ?? "";
        }
    }

    private static string Esc(string s)
    {
        var b = new StringBuilder();
        foreach (var ch in s)
        {
            switch (ch)
            {
                case '&': b.Append("&amp;"); break;
                case '<': b.Append("&lt;"); break;
                case '>': b.Append("&gt;"); break;
                case '"': b.Append("&quot;"); break;
                default:
                    b.Append(ch == '\n' || ch == '\r' || ch == '\t' || (ch >= 0x20 && !char.IsSurrogate(ch)) ? ch : '?');
                    break;
            }
        }
        return b.ToString();
    }

    private static string Cut(string s, int n) => s.Length <= n ? s : "..." + s[^n..];

    private static string Xml(List<Case> cases)
    {
        var x = new StringBuilder("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<testsuites>\n");
        foreach (var g in cases.GroupBy(k => k.File))
        {
            x.Append($"  <testsuite name=\"{Esc(g.Key)}\" tests=\"{g.Count()}\">\n");
            foreach (var k in g)
            {
                x.Append($"    <testcase name=\"{Esc(k.Name)}\" classname=\"{Esc(k.File)}\" file=\"{Esc(k.File)}\" time=\"{k.Seconds:0.000}\">");
                if (k.Status != "pass")
                    x.Append($"<{k.Status} message=\"{Esc(Cut(k.Message, 2000))}\">{Esc(Cut(k.Detail, 4000))}</{k.Status}>");
                if (k.Out.Length > 0) x.Append($"<system-out>{Esc(Cut(k.Out, 3000))}</system-out>");
                x.Append("</testcase>\n");
            }
            x.Append("  </testsuite>\n");
        }
        return x.Append("</testsuites>\n").ToString();
    }
}
