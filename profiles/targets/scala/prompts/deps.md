- A target package is a JVM library (`{"name": "org:name", "version": "1.2.3"}`), named in `build.sbt` as
  `libraryDependencies += "org" %% "name" % "1.2.3"` (`%%` adds the Scala 3 ending `_3`; `%` names the artifact as it
  is, a Java library's): the kit fetches the libraries those lines name with Maven and puts them on scalac's class
  path (no sbt runs). The spike is that `build.sbt` and a `.scala` file with a `main`. A std_only run uses the Scala
  standard library and the JDK only (scala.collection, scala.util, scala.io, java.nio, java.time).
