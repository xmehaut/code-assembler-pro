package kept

import "fmt"

// Kept1 is a point.
type Kept1 struct{ X, Y int }

type Kept2 interface {
	Kept3(x int) (string, error)
}

func Kept4(x int) int { return hidden(x) }

func (p *Kept1) Kept5(x int) (y int, err error) {
	// hidden
	defer func() { hidden(x) }()
	return hidden(x), nil
}

func Kept6[T any](x T) T {
	return hidden(x)
}

var Kept7 = func(x int) int { return hidden(x) }

func Kept8()
