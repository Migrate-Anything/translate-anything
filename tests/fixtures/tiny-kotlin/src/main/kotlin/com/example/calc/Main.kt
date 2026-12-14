package com.example.calc

import kotlin.system.exitProcess

fun main(args: Array<String>) {
    val list = args.firstOrNull() ?: run {
        System.err.println("usage: tinycalc LIST")
        exitProcess(2)
    }
    try {
        println(Calc.show(list))
    } catch (e: IllegalArgumentException) {
        System.err.println("error: ${e.message}")
        exitProcess(1)
    }
}
