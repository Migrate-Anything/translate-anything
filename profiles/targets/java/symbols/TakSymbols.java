// The items Java code defines, as the JDK's own parser reads them (com.sun.source: tak/testing/target/symbols.py, reader
// tak_json): every .java file under the folder given (tests, examples and module-info.java too; folders starting
// with . and the -skip folders left out), one JSON object on stdout:
//
//   {"files": [files read], "items": [{name, kind, parent, file, line, col, end_line, end_col}]}
//
// A file that does not parse is not in "files" (tak reads the profile's regexes for it). Syntax only: javac parses,
// it does not resolve names or check types, so a type error does not stop it. Bodies are not read: a class declared
// in a method, an initializer block or an anonymous class is no item. A constructor is a `fn` named after its class.
// JDK only, run by the source launcher: `java TakSymbols.java [-skip a,b] <root>`.

import com.sun.source.tree.ClassTree;
import com.sun.source.tree.CompilationUnitTree;
import com.sun.source.tree.LineMap;
import com.sun.source.tree.MethodTree;
import com.sun.source.tree.Tree;
import com.sun.source.tree.VariableTree;
import com.sun.source.util.JavacTask;
import com.sun.source.util.SourcePositions;
import com.sun.source.util.Trees;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.FileVisitResult;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import javax.tools.Diagnostic;
import javax.tools.DiagnosticCollector;
import javax.tools.JavaCompiler;
import javax.tools.JavaFileObject;
import javax.tools.StandardJavaFileManager;
import javax.tools.ToolProvider;

public class TakSymbols {
    static final StringBuilder items = new StringBuilder();
    static boolean first = true;

    static String q(String s) {
        StringBuilder b = new StringBuilder("\"");
        for (char c : s.toCharArray()) {
            if (c == '"' || c == '\\') b.append('\\').append(c);
            else if (c < 0x20) b.append(String.format("\\u%04x", (int) c));
            else b.append(c);
        }
        return b.append('"').toString();
    }

    public static void main(String[] args) throws IOException {
        Set<String> skip = new HashSet<>();
        String root = ".";
        for (int i = 0; i < args.length; i++) {
            if (args[i].equals("-skip") && i + 1 < args.length) {
                for (String s : args[++i].split(",")) if (!s.isEmpty()) skip.add(s);
            } else {
                root = args[i];
            }
        }
        Path top = Paths.get(root).toAbsolutePath().normalize();
        List<Path> paths = new ArrayList<>();
        Files.walkFileTree(top, new SimpleFileVisitor<Path>() {
            @Override
            public FileVisitResult preVisitDirectory(Path d, BasicFileAttributes a) {
                String n = d.getFileName() == null ? "" : d.getFileName().toString();
                return !d.equals(top) && (skip.contains(n) || n.startsWith(".")) ? FileVisitResult.SKIP_SUBTREE
                                                                                  : FileVisitResult.CONTINUE;
            }

            @Override
            public FileVisitResult visitFile(Path f, BasicFileAttributes a) {
                if (a.isRegularFile() && f.toString().endsWith(".java")) paths.add(f);
                return FileVisitResult.CONTINUE;
            }

            @Override
            public FileVisitResult visitFileFailed(Path f, IOException e) {
                return FileVisitResult.CONTINUE;
            }
        });
        paths.sort(null);
        JavaCompiler javac = ToolProvider.getSystemJavaCompiler();
        DiagnosticCollector<JavaFileObject> diags = new DiagnosticCollector<>();
        TreeSet<String> files = new TreeSet<>();
        if (!paths.isEmpty()) {
            try (StandardJavaFileManager fm = javac.getStandardFileManager(diags, null, StandardCharsets.UTF_8)) {
                Iterable<? extends JavaFileObject> objs = fm.getJavaFileObjectsFromPaths(paths);
                JavacTask task = (JavacTask) javac.getTask(null, fm, diags, List.of("-proc:none"), null, objs);
                Iterable<? extends CompilationUnitTree> units = task.parse();
                Set<String> broken = new HashSet<>();
                for (Diagnostic<? extends JavaFileObject> d : diags.getDiagnostics()) {
                    if (d.getKind() == Diagnostic.Kind.ERROR && d.getSource() != null) broken.add(d.getSource().toUri().toString());
                }
                SourcePositions sp = Trees.instance(task).getSourcePositions();
                for (CompilationUnitTree cu : units) {
                    if (broken.contains(cu.getSourceFile().toUri().toString())) continue;
                    String rel = top.relativize(Paths.get(cu.getSourceFile().toUri())).toString().replace('\\', '/');
                    files.add(rel);
                    for (Tree t : cu.getTypeDecls()) {
                        if (t instanceof ClassTree c) type(c, "", rel, cu, sp);
                    }
                }
            }
        }
        StringBuilder out = new StringBuilder("{\"files\": [");
        boolean f1 = true;
        for (String f : files) {
            out.append(f1 ? "" : ", ").append(q(f));
            f1 = false;
        }
        out.append("], \"items\": [").append(items).append("]}");
        System.out.println(out);
    }

    static void add(String name, String kind, String parent, String file, Tree t, CompilationUnitTree cu,
                    SourcePositions sp) {
        long a = sp.getStartPosition(cu, t), b = sp.getEndPosition(cu, t);
        if (name.isEmpty() || a < 0 || b < 0) return;
        LineMap lm = cu.getLineMap();
        long l1 = lm.getLineNumber(a), l2 = lm.getLineNumber(b);
        long c1 = a - lm.getStartPosition(l1) + 1, c2 = b - lm.getStartPosition(l2) + 1;   // characters, no tab stops
        items.append(first ? "" : ", ").append(String.format(
            "{\"name\": %s, \"kind\": %s, \"parent\": %s, \"file\": %s, \"line\": %d, \"col\": %d, \"end_line\": %d, \"end_col\": %d}",
            q(name), q(kind), q(parent), q(file), l1, c1, l2, c2));
        first = false;
    }

    static void type(ClassTree c, String parent, String file, CompilationUnitTree cu, SourcePositions sp) {
        String name = c.getSimpleName().toString();
        add(name, "type", parent, file, c, cu, sp);
        boolean isEnum = c.getKind() == Tree.Kind.ENUM;
        for (Tree m : c.getMembers()) {
            if (m instanceof ClassTree inner) {
                type(inner, name, file, cu, sp);
            } else if (m instanceof MethodTree mt) {
                String n = mt.getName().toString();
                add(n.equals("<init>") ? name : n, "fn", name, file, mt, cu, sp);
            } else if (m instanceof VariableTree v) {
                // an enum's constant: javac gives it the modifiers `public static final` of no text of their own
                // and an initializer that creates it (code cannot `new` an enum, so no field looks like that)
                boolean constant = isEnum && v.getInitializer() != null
                    && v.getInitializer().getKind() == Tree.Kind.NEW_CLASS
                    && sp.getStartPosition(cu, v.getModifiers()) < 0
                    && v.getModifiers().getFlags().contains(javax.lang.model.element.Modifier.STATIC);
                add(v.getName().toString(), constant ? "variant" : "field", name, file, v, cu, sp);
            }
        }
    }
}
