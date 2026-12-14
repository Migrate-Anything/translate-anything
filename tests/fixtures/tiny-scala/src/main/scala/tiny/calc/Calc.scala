package tiny.calc

import scala.util.Try

import tiny.calc.text.Fmt

/** Adds the numbers in a comma-separated list ("1,2,3" -> 6). */
object Calc:
  def sum(list: String): Either[String, Long] =
    list.split(",").toList.foldLeft[Either[String, Long]](Right(0L)) { (acc, item) =>
      acc.flatMap(total => Try(item.trim.toLong).toOption.map(total + _).toRight(s"bad number: \"$item\""))
    }

  def show(list: String): Either[String, String] = sum(list).map(Fmt.total)
