package tiny.calc

@main def tinycalc(args: String*): Unit =
  args.headOption match
    case None =>
      System.err.println("usage: tinycalc LIST")
      sys.exit(2)
    case Some(list) =>
      Calc.show(list) match
        case Right(text) => println(text)
        case Left(err) =>
          System.err.println(s"error: $err")
          sys.exit(1)
