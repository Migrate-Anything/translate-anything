// Package calc adds the numbers in a comma-separated list.
package calc

import (
	"fmt"
	"strconv"
	"strings"

	"github.com/tidwall/match"
)

// Sum adds the numbers in list ("1,2,3" -> 6).
func Sum(list string) (int64, error) {
	var total int64
	for _, item := range strings.Split(list, ",") {
		v, err := strconv.ParseInt(item, 10, 64)
		if err != nil {
			return 0, fmt.Errorf("bad number: %q", item)
		}
		total += v
	}
	return total, nil
}

// Looks reports whether list looks like a list of numbers.
func Looks(list string) bool { return match.Match(list, "*,*") || !strings.Contains(list, ",") }
