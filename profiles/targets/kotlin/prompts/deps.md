- A target package is a Maven library (`group:artifact`); the kit's build uses kotlinc with no Gradle and fetches
  nothing: a std_only run uses the Kotlin standard library and the JDK only (kotlin.collections, kotlin.text,
  kotlin.io, java.util, java.nio, java.time).
