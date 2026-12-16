- A target package is a Maven library (`{"name": "group:artifact", "version": "1.2.3"}`), named as a `<dependency>` of
  a `pom.xml` at the root: the kit fetches the libraries it names with Maven and puts them on javac's class path (no
  Maven build runs). They are on the class path, not the module path: module-info.java gets no `requires` line for
  a library, only for the JDK modules the code uses. The spike is that `pom.xml`, a `src/main/java/module-info.java`
  and a class with `main`. A std_only run uses the JDK only, and most helpers of the source need nothing more
  (java.util, java.nio, java.util.regex, java.time).
