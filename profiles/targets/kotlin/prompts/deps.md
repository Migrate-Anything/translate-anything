- A target package is a Maven library (`{"name": "group:artifact", "version": "1.2.3"}`), named in `build.gradle.kts`
  as `implementation("group:artifact:1.2.3")`: the kit fetches the libraries those lines name with Maven and puts
  them on kotlinc's class path (no Gradle runs, so a multiplatform library is named by its JVM artifact: `okio-jvm`).
  The spike is that `build.gradle.kts` and a `.kt` file with `fun main()`. A std_only run uses the Kotlin standard
  library and the JDK only (kotlin.collections, kotlin.text, kotlin.io, java.util, java.nio, java.time).
