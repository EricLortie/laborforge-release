package appservice

import (
	"fmt"
	"sync"
)

// The Wails bridge dispatches every frontend call on its own goroutine, so
// nothing upstream serializes mutating operations — two clicks can mean two
// concurrent `lf launch` runs against one Postgres. exclusiveGate is the
// backend-side guard: every stack-mutating journey claims the single slot and
// anything else mutating fails fast with a message naming what's running.
// Read-only views (Status, Snapshot, OpStatus, …) never take it.
type exclusiveGate struct {
	mu   sync.Mutex
	name string // human label of the operation in flight ("" = idle)
}

// begin claims the slot for name. It returns a release func on success, or an
// error naming the operation already in flight — the caller returns that error
// verbatim so the UI can tell the operator exactly why the click was refused.
func (g *exclusiveGate) begin(name string) (func(), error) {
	g.mu.Lock()
	defer g.mu.Unlock()
	if g.name != "" {
		return nil, fmt.Errorf("cannot start %s: %s is already running — wait for it to finish", name, g.name)
	}
	g.name = name
	return func() {
		g.mu.Lock()
		g.name = ""
		g.mu.Unlock()
	}, nil
}
