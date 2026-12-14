package com.example.calc.text

import com.example.calc.Calc
import kotlin.math.abs

fun fmt(x: Int): String = if (x < 0) "-${abs(x)}" else "$x"

fun sum(a: Int, b: Int): String = fmt(Calc.add(a, b))
