- A target package is a Java module from outside, as a jar; tak cannot fetch one (no Maven): a std_only run uses the
  JDK only, and most helpers of the source need nothing more (java.util, java.nio, java.util.regex, java.time).
