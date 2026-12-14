package com.example.calc

import com.example.calc.text.Fmt
import com.google.gson.Gson

/** Adds the numbers in a comma-separated list ("1,2,3" -> 6). */
object Calc {
    fun sum(list: String): Long = list.split(",").sumOf { item ->
        item.trim().toLongOrNull() ?: throw IllegalArgumentException("bad number: \"$item\"")
    }

    fun toJson(xs: List<Int>): String = Gson().toJson(xs)

    fun show(list: String): String = Fmt.total(sum(list))
}
