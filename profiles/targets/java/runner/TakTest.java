// The kit's test runner for the Java target, JDK only: the shape every target's runner gives tak (JUnit XML with each
// test under its file's path, a file that does not compile reported as not loaded, `--only <file>#<name>`, `--list
// --files`), with no package to fetch, so a std_only run uses it too (JUnit is a package, and Java's standard library
// has no test framework). Run from source by the profile's `test` command, in the target root:
//
//   java TakTest.java --classes <compiled program> --tests <test source root> --out <scratch dir> [--only <ids>]
//   java TakTest.java --list [--files <test files>] --classes ... --tests ... --out ...
//
// 1. Compiles every .java file under the test root against the compiled program (javax.tools, the JDK's own
//    compiler). When that fails, it compiles each file alone: a file that does not compile is reported as a file
//    that did not load, and the other files still run.
// 2. Runs the tests, JUnit 3 style: a top-level or static nested class whose name ends in `Test`, with a public
//    no-argument constructor; each `public void testX()` with no parameters is one test, run on a new instance,
//    between the class's `setUp()` and `tearDown()` when it has them. An AssertionError fails a test (a failure),
//    any other exception too (an error); a test running longer than the time limit fails alone.
// 3. Prints JUnit XML on stdout (one <testsuites>; a suite per test file, named by its path, so a test's name is its
//    method, or `Nested > method`) and a line per failure on stderr.
//
// Another JVM language (Kotlin, Scala: their targets use this file too): --ext <its ending> (default .java),
// --compile '<its compiler command>' with @out@ (the folder to write), @cp@ (the compiled program and --cp) and
// @files@ (the test files, shell-quoted), run by sh in place of javax.tools; --cp <jars joined by ':'>: the
// language's runtime (its standard library) and the libraries the program uses (Java's too), on the classpath of
// the compile and of the tests. A test file holds
// the test class of its own name (CalcTest.kt: class CalcTest) and those nested in it.
//
// --only takes `<file>#<name>` ids joined by commas (to run those tests only).
// --list: the tests it would run, found exactly as for a run, but none is run (no class is even initialised): the
// same XML, every test passing in no time, a file that does not compile reported as above; exits 0 once listed
// (tak/testing/translated/testmap.py checks a translator's map against it). --files <paths joined by commas, from the target
// root>: only these test files are compiled (the others stay on the source path) and listed.
// --timeout <seconds> per test (default 600). The kit's tool: never part of the translation or its delivery.

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.PrintStream;
import java.io.StringWriter;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.stream.Collectors;
import java.util.stream.Stream;
import javax.tools.Diagnostic;
import javax.tools.DiagnosticCollector;
import javax.tools.JavaCompiler;
import javax.tools.JavaFileObject;
import javax.tools.StandardJavaFileManager;
import javax.tools.ToolProvider;

public final class TakTest {
    private TakTest() {
    }

    private static final class Case {
        final String file;      // the test file, relative to the target root
        final String name;      // the method, or Nested > method
        String status = "pass"; // pass | failure | error
        String message = "";
        String detail = "";
        String out = "";
        double seconds;

        Case(String file, String name) {
            this.file = file;
            this.name = name;
        }
    }

    public static void main(String[] args) throws Exception {
        Map<String, String> opt = new LinkedHashMap<>();
        for (int i = 0; i < args.length; i++) {
            if ("--list".equals(args[i])) {
                opt.put("--list", "true");
            } else if (i + 1 < args.length) {
                opt.put(args[i], args[++i]);
            }
        }
        boolean list = opt.containsKey("--list");
        Path classes = Paths.get(opt.getOrDefault("--classes", ".tak-test/main"));
        Path tests = Paths.get(opt.getOrDefault("--tests", "src/test/java"));
        Path out = Paths.get(opt.getOrDefault("--out", ".tak-test/tests"));
        long timeout = Long.parseLong(opt.getOrDefault("--timeout", "600"));
        Set<String> only = new LinkedHashSet<>();
        if (opt.containsKey("--only")) {
            for (String id : opt.get("--only").split(",")) {
                if (!id.isBlank()) {
                    only.add(id.trim());
                }
            }
        }
        String release = opt.getOrDefault("--release", System.getenv().getOrDefault("TAK_JAVA_RELEASE", "17"));
        String ext = opt.getOrDefault("--ext", ".java");
        String external = opt.get("--compile");
        List<Path> runtime = new ArrayList<>();
        for (String j : opt.getOrDefault("--cp", "").split(File.pathSeparator)) {
            if (!j.isBlank()) {
                runtime.add(Paths.get(j.trim()));
            }
        }

        List<Path> files = new ArrayList<>();
        if (Files.isDirectory(tests)) {
            try (Stream<Path> s = Files.walk(tests)) {
                files = s.filter(p -> p.toString().endsWith(ext) && Files.isRegularFile(p)).sorted()
                        .collect(Collectors.toList());
            }
        }
        if (opt.containsKey("--files")) {
            Set<String> want = new LinkedHashSet<>();
            for (String f : opt.get("--files").split(",")) {
                if (!f.isBlank()) {
                    want.add(rel(Paths.get(f.trim())));
                }
            }
            files = files.stream().filter(f -> want.contains(rel(f))).collect(Collectors.toList());
        }
        noExit();
        Map<String, String> broken = new LinkedHashMap<>();   // file -> why it did not compile
        Files.createDirectories(out);
        Compiler cc = external == null ? (fs, o) -> javac(fs, tests, classes, runtime, o, release)
                : (fs, o) -> command(external, fs, classes, runtime, o);
        List<Path> good = compile(files, out, broken, cc);
        if (!good.isEmpty() && good.size() < files.size()) {   // the others again, without the broken files
            deleteTree(out);
            Files.createDirectories(out);
            compile(good, out, new LinkedHashMap<>(), cc);
        }

        List<Case> cases = new ArrayList<>();
        List<URL> urls = new ArrayList<>(List.of(out.toUri().toURL(), classes.toUri().toURL()));
        for (Path j : runtime) {
            urls.add(j.toUri().toURL());
        }
        URL[] path = urls.toArray(new URL[0]);
        try (URLClassLoader loader = new URLClassLoader(path, TakTest.class.getClassLoader())) {
            for (Path f : good) {
                String rel = rel(f);
                for (String cn : classNames(out, f, ext)) {
                    Class<?> c;
                    try {
                        c = Class.forName(cn, false, loader);
                    } catch (Throwable t) {
                        broken.put(rel, "class " + cn + " does not load: " + t);
                        continue;
                    }
                    if (!isTestClass(c)) {
                        continue;
                    }
                    String prefix = c.getEnclosingClass() == null ? "" : nestedName(c) + " > ";
                    for (Method m : testMethods(c)) {
                        Case k = new Case(rel, prefix + m.getName());
                        if (!only.isEmpty() && !only.contains(rel + "#" + k.name)) {
                            continue;
                        }
                        if (!list) {
                            run(c, m, k, timeout);
                        }
                        cases.add(k);
                        if (!"pass".equals(k.status)) {
                            System.err.println("FAIL " + rel + " " + k.name + ": " + k.message);
                        }
                    }
                }
            }
        }
        System.out.print(xml(cases, broken));
        System.out.flush();
        System.err.printf(Locale.ROOT, "%d tests, %d failed, %d files did not compile%n", cases.size(),
                cases.stream().filter(k -> !"pass".equals(k.status)).count(), broken.size());
        for (Map.Entry<String, String> b : broken.entrySet()) {
            System.err.println("DID NOT COMPILE " + b.getKey() + "\n" + b.getValue());
        }
        System.exit(list || cases.stream().allMatch(k -> "pass".equals(k.status)) && broken.isEmpty() ? 0 : 1);
    }

    /** A test that calls System.exit would end the whole round with no report: it fails instead, where the JDK
     *  still lets a security manager say no (`-Djava.security.manager=allow`; JDK 24 and later have none). */
    @SuppressWarnings({"removal", "deprecation"})
    private static void noExit() {
        try {
            System.setSecurityManager(new SecurityManager() {
                @Override
                public void checkExit(int status) {
                    if ("tak-test".equals(Thread.currentThread().getName())) {
                        throw new SecurityException("the test called System.exit(" + status + "): a test fails by "
                                + "throwing (AssertionError), it never ends the process");
                    }
                }

                @Override
                public void checkPermission(java.security.Permission p) {
                }

                @Override
                public void checkPermission(java.security.Permission p, Object context) {
                }
            });
        } catch (UnsupportedOperationException | SecurityException e) {
            // this JDK has no security manager: a System.exit in a test ends the round (the rules forbid it)
        }
    }

    private static String rel(Path f) {
        Path cwd = Paths.get("").toAbsolutePath();
        Path a = f.toAbsolutePath().normalize();
        return (a.startsWith(cwd) ? cwd.relativize(a) : a).toString().replace(File.separatorChar, '/');
    }

    /** Compiles test files into a folder: null when it worked, else the compiler's words. */
    private interface Compiler {
        String run(List<Path> files, Path out) throws IOException;
    }

    /** The files that compiled (all of them, or each alone); the others go to `broken` with the compiler's words. */
    private static List<Path> compile(List<Path> files, Path out, Map<String, String> broken, Compiler cc)
            throws IOException {
        if (files.isEmpty()) {
            return files;
        }
        String whole = cc.run(files, out);
        if (whole == null) {
            return files;
        }
        List<Path> good = new ArrayList<>();
        for (Path f : files) {
            Path one = Files.createTempDirectory(out.getParent() == null ? Paths.get(".") : out.getParent(), "one");
            try {
                String err = cc.run(List.of(f), one);
                if (err == null) {
                    good.add(f);
                } else {
                    broken.put(rel(f), err);
                }
            } finally {
                deleteTree(one);
            }
        }
        if (good.size() == files.size()) {    // each compiles alone, not together (two declare one class)
            broken.put(rel(files.get(0)), whole);
            good.clear();
        }
        return good;
    }

    /** null when it compiled, else the errors. The test root is the source path, so tests may use each other. */
    private static String javac(List<Path> files, Path root, Path classes, List<Path> runtime, Path out,
            String release) throws IOException {
        JavaCompiler jc = ToolProvider.getSystemJavaCompiler();
        if (jc == null) {
            throw new IllegalStateException("no Java compiler in this JDK (javax.tools): run with a JDK, not a JRE");
        }
        DiagnosticCollector<JavaFileObject> dc = new DiagnosticCollector<>();
        try (StandardJavaFileManager fm = jc.getStandardFileManager(dc, Locale.ROOT, StandardCharsets.UTF_8)) {
            StringBuilder cp = new StringBuilder(classes.toString());
            for (Path j : runtime) {
                cp.append(File.pathSeparator).append(j);
            }
            List<String> o = new ArrayList<>(Arrays.asList("--release", release, "-encoding", "UTF-8", "-nowarn",
                    "-Xmaxerrs", "100000", "-d", out.toString(), "-cp", cp.toString(), "-sourcepath", root.toString(),
                    "-implicit:class"));
            Iterable<? extends JavaFileObject> units = fm.getJavaFileObjectsFromPaths(files);
            StringWriter w = new StringWriter();
            boolean ok = jc.getTask(w, fm, dc, o, null, units).call();
            if (ok) {
                return null;
            }
            StringBuilder sb = new StringBuilder(w.toString());
            for (Diagnostic<? extends JavaFileObject> d : dc.getDiagnostics()) {
                if (d.getKind() == Diagnostic.Kind.ERROR) {
                    String src = d.getSource() == null ? "" : rel(Paths.get(d.getSource().toUri()));
                    sb.append(src).append(':').append(d.getLineNumber()).append(": error: ")
                            .append(d.getMessage(Locale.ROOT)).append('\n');
                }
            }
            return sb.toString();
        }
    }

    /** Another language's compiler, by the command given with --compile (sh -c, in the target root). */
    private static String command(String template, List<Path> files, Path classes, List<Path> runtime, Path out)
            throws IOException {
        Files.createDirectories(out);
        StringBuilder cp = new StringBuilder(classes.toString());
        for (Path j : runtime) {
            cp.append(File.pathSeparator).append(j);
        }
        String fs = files.stream().map(f -> "'" + f.toString().replace("'", "'\\''") + "'")
                .collect(Collectors.joining(" "));
        String cmd = template.replace("@out@", "'" + out + "'").replace("@cp@", "'" + cp + "'").replace("@files@", fs);
        Process p = new ProcessBuilder("sh", "-c", cmd).redirectErrorStream(true).start();
        String said = new String(p.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
        try {
            return p.waitFor() == 0 ? null : (said.isBlank() ? "the compiler failed (exit " + p.exitValue() + ")" : said);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return "interrupted";
        }
    }

    /** The classes compiled from one test file: its package's folder in `out`, the files named after it. */
    private static List<String> classNames(Path out, Path f, String ext) throws IOException {
        String pkg = "";
        for (String line : Files.readAllLines(f, StandardCharsets.UTF_8)) {
            String t = line.trim();
            if (t.startsWith("package ")) {        // `package a.b;` (Java), `package a.b` (Kotlin, Scala)
                pkg = t.substring(8).replaceFirst(";.*$", "").trim();
                break;
            }
        }
        String stem = f.getFileName().toString();
        stem = stem.substring(0, stem.length() - ext.length());
        Path dir = pkg.isEmpty() ? out : out.resolve(pkg.replace('.', File.separatorChar));
        List<String> names = new ArrayList<>();
        if (!Files.isDirectory(dir)) {
            return names;
        }
        try (Stream<Path> s = Files.list(dir)) {
            for (Path c : s.sorted(Comparator.comparing(Path::toString)).collect(Collectors.toList())) {
                String n = c.getFileName().toString();
                if (n.endsWith(".class") && (n.equals(stem + ".class") || n.startsWith(stem + "$"))) {
                    String cn = n.substring(0, n.length() - 6);
                    names.add(pkg.isEmpty() ? cn : pkg + "." + cn);
                }
            }
        }
        return names;
    }

    private static boolean isTestClass(Class<?> c) {
        int m = c.getModifiers();
        if (!c.getSimpleName().endsWith("Test") || Modifier.isAbstract(m) || c.isInterface()
                || (c.getEnclosingClass() != null && !Modifier.isStatic(m)) || c.isAnonymousClass()) {
            return false;
        }
        try {
            c.getDeclaredConstructor();
            return true;
        } catch (NoSuchMethodException e) {
            return false;
        }
    }

    private static String nestedName(Class<?> c) {
        List<String> parts = new ArrayList<>();
        for (Class<?> k = c; k.getEnclosingClass() != null; k = k.getEnclosingClass()) {
            parts.add(0, k.getSimpleName());
        }
        return String.join(" > ", parts);
    }

    /** public void testX() of the class and its superclasses, in the order the class file lists them. */
    private static List<Method> testMethods(Class<?> c) {
        Map<String, Method> found = new LinkedHashMap<>();
        for (Class<?> k = c; k != null && k != Object.class; k = k.getSuperclass()) {
            for (Method m : k.getDeclaredMethods()) {
                int mod = m.getModifiers();
                if (m.getName().startsWith("test") && m.getParameterCount() == 0 && m.getReturnType() == void.class
                        && Modifier.isPublic(mod) && !Modifier.isStatic(mod) && !m.isSynthetic()) {
                    found.putIfAbsent(m.getName(), m);
                }
            }
        }
        return new ArrayList<>(found.values());
    }

    private static Method hook(Class<?> c, String name) {
        for (Class<?> k = c; k != null && k != Object.class; k = k.getSuperclass()) {
            try {
                Method m = k.getDeclaredMethod(name);
                m.setAccessible(true);
                return m;
            } catch (NoSuchMethodException e) {
                // look in the superclass
            }
        }
        return null;
    }

    private static void run(Class<?> c, Method m, Case k, long timeout) {
        PrintStream so = System.out;
        PrintStream se = System.err;
        ByteArrayOutputStream buf = new ByteArrayOutputStream();
        PrintStream cap = new PrintStream(buf, true, StandardCharsets.UTF_8);
        ExecutorService ex = Executors.newSingleThreadExecutor(r -> {
            Thread t = new Thread(r, "tak-test");
            t.setDaemon(true);
            return t;
        });
        long t0 = System.nanoTime();
        System.setOut(cap);
        System.setErr(cap);
        try {
            Future<?> f = ex.submit(() -> {
                Object o = c.getDeclaredConstructor().newInstance();
                Method setUp = hook(c, "setUp");
                Method tearDown = hook(c, "tearDown");
                if (setUp != null) {
                    setUp.invoke(o);
                }
                try {
                    m.setAccessible(true);
                    m.invoke(o);
                } finally {
                    if (tearDown != null) {
                        tearDown.invoke(o);
                    }
                }
                return null;
            });
            f.get(timeout, TimeUnit.SECONDS);
        } catch (TimeoutException e) {
            k.status = "error";
            k.message = "the test ran longer than " + timeout + " s (stopped)";
        } catch (ExecutionException e) {
            Throwable t = e.getCause();
            while (t instanceof InvocationTargetException && t.getCause() != null) {
                t = t.getCause();
            }
            k.status = t instanceof AssertionError ? "failure" : "error";
            k.message = String.valueOf(t);
            StringWriter w = new StringWriter();
            t.printStackTrace(new java.io.PrintWriter(w));
            StringBuilder d = new StringBuilder();       // the trace down to the test, not the runner's frames
            for (String line : w.toString().split("\n")) {
                if (line.contains("jdk.internal.reflect.") || line.contains("at TakTest")) {
                    break;
                }
                d.append(line).append('\n');
            }
            k.detail = d.toString();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            k.status = "error";
            k.message = "interrupted";
        } finally {
            System.setOut(so);
            System.setErr(se);
            ex.shutdownNow();
            k.seconds = (System.nanoTime() - t0) / 1e9;
            k.out = buf.toString(StandardCharsets.UTF_8);
        }
    }

    private static String esc(String s) {
        StringBuilder b = new StringBuilder();
        s.codePoints().forEach(cp -> {
            switch (cp) {
                case '&': b.append("&amp;"); break;
                case '<': b.append("&lt;"); break;
                case '>': b.append("&gt;"); break;
                case '"': b.append("&quot;"); break;
                default:
                    if (cp == '\n' || cp == '\t' || cp == '\r' || (cp >= 0x20 && cp != 0xFFFE && cp != 0xFFFF
                            && !(cp >= 0xD800 && cp <= 0xDFFF))) {
                        b.appendCodePoint(cp);
                    } else {
                        b.append(String.format(Locale.ROOT, "\\u%04x", cp));
                    }
            }
        });
        return b.toString();
    }

    private static String cut(String s, int n) {
        return s.length() <= n ? s : "..." + s.substring(s.length() - n);
    }

    private static String xml(List<Case> cases, Map<String, String> broken) {
        StringBuilder x = new StringBuilder("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<testsuites>\n");
        for (Map.Entry<String, String> b : broken.entrySet()) {     // a file that did not compile: no suite of its own
            x.append("  <testcase name=\"").append(esc(b.getKey())).append("\" file=\"").append(esc(b.getKey()))
                    .append("\"><failure message=\"the test file does not compile\">")
                    .append(esc(cut(b.getValue(), 6000))).append("</failure></testcase>\n");
        }
        Map<String, List<Case>> byFile = new LinkedHashMap<>();
        for (Case k : cases) {
            byFile.computeIfAbsent(k.file, f -> new ArrayList<>()).add(k);
        }
        for (Map.Entry<String, List<Case>> e : byFile.entrySet()) {
            x.append("  <testsuite name=\"").append(esc(e.getKey())).append("\" tests=\"").append(e.getValue().size())
                    .append("\">\n");
            for (Case k : e.getValue()) {
                x.append("    <testcase name=\"").append(esc(k.name)).append("\" classname=\"").append(esc(k.file))
                        .append("\" file=\"").append(esc(k.file)).append("\" time=\"")
                        .append(String.format(Locale.ROOT, "%.3f", k.seconds)).append("\">");
                if (!"pass".equals(k.status)) {
                    x.append('<').append(k.status).append(" message=\"").append(esc(cut(k.message, 2000)))
                            .append("\">").append(esc(cut(k.detail, 4000))).append("</").append(k.status).append('>');
                }
                if (!k.out.isEmpty()) {
                    x.append("<system-out>").append(esc(cut(k.out, 3000))).append("</system-out>");
                }
                x.append("</testcase>\n");
            }
            x.append("  </testsuite>\n");
        }
        return x.append("</testsuites>\n").toString();
    }

    private static void deleteTree(Path p) throws IOException {
        if (!Files.exists(p)) {
            return;
        }
        try (Stream<Path> s = Files.walk(p)) {
            for (Path q : s.sorted(Comparator.reverseOrder()).collect(Collectors.toList())) {
                Files.deleteIfExists(q);
            }
        }
    }
}
