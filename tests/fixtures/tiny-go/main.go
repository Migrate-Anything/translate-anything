package main

import (
	"fmt"
	"os"

	"example.com/tinycalc/calc"
)

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: tinycalc LIST")
		os.Exit(2)
	}
	total, err := calc.Sum(os.Args[1])
	if err != nil {
		fmt.Fprintln(os.Stderr, "error:", err)
		os.Exit(1)
	}
	fmt.Println(total)
}
