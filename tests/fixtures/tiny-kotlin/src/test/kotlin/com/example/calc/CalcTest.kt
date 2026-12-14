package com.example.calc

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

class CalcTest {
    // text, not an import:
    private val note = """
        import not.a.real.Package
    """

    @Test
    fun sumsAList() {
        assertEquals(6L, Calc.sum("1, 2,3"))
        assertEquals("[1,2]", Calc.toJson(listOf(1, 2)))
    }

    @Test
    fun badNumberThrows() {
        assertFailsWith<IllegalArgumentException> { Calc.sum("1,x") }
        assertEquals(true, note.isNotBlank())
    }
}
