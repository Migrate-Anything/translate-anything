package tiny.calc.text

object Fmt:
  def total(x: Long): String = fansi.Color.Green(x.toString).plainText
