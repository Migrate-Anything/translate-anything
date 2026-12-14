package com.example.calc.text

import kotlin.math.abs

object Fmt {
    fun total(x: Long): String = if (x < 0) "-${abs(x)}" else "$x"
}
