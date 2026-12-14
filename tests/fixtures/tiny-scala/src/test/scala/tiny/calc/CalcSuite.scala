package tiny.calc

import munit.FunSuite

class CalcSuite extends FunSuite:
  // not an import: "import not.a.real.pkg"
  val note = "import also.not.real"

  test("sums a list") {
    assertEquals(Calc.sum("1, 2,3"), Right(6L))
  }

  test("a bad number is an error") {
    assert(Calc.sum("1,x").isLeft)
    assert(note.nonEmpty)
  }
