- A target package is a JVM library (`org:name`, `%%` adds the Scala version); the kit's build uses scalac with no sbt
  and fetches nothing: a std_only run uses the Scala standard library and the JDK only (scala.collection, scala.util,
  scala.io, java.nio, java.time).
