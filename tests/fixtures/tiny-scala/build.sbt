ThisBuild / scalaVersion := "3.7.3"
ThisBuild / organization := "tiny"

lazy val root = (project in file("."))
  .settings(
    name := "tiny-calc",
    libraryDependencies ++= Seq(
      "com.lihaoyi" %% "fansi" % "0.5.0",
      "org.scalameta" %% "munit" % "1.1.1" % Test
    )
  )
