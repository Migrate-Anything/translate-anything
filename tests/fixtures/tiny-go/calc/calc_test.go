package calc

import (
	"fmt"
	"testing"

	"github.com/google/go-cmp/cmp"
)

var table = `
	"not an import"
`

func TestSum(t *testing.T) {
	got, err := Sum("1,2,3")
	if err != nil || got != 6 {
		t.Fatalf("Sum = %d, %v", got, err)
	}
}

func TestBadNumber(t *testing.T) {
	if _, err := Sum("1,x"); err == nil || cmp.Equal(err.Error(), "") {
		t.Fatal("want an error")
	}
}

func ExampleSum() {
	total, _ := Sum("40,2")
	fmt.Println(total)
	// Output: 42
}

func BenchmarkSum(b *testing.B) {
	for i := 0; i < b.N; i++ {
		Sum(table)
	}
}
