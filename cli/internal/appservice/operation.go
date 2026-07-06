package appservice

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"time"
)

// A streamed mutating operation (reset / bootstrap / smoke / rebuild / pull /
// update) is long-running and its progress must NOT live only in the webview.
// Two durability layers:
//   - every line is written to a log FILE as it streams — the complete, durable
//     record, exactly like any terminal tool; it survives anything the UI does.
//   - the Go process also keeps a capped in-memory tail for the live panel.
// The work runs to completion in the Go process regardless of the window, and
// "Open full log" always has everything.

const opLogCap = 2000 // in-memory tail for the live panel; the file is complete

// OpView is the current or most-recent streamed operation.
type OpView struct {
	Kind        string   `json:"kind"`  // "reset" | "bootstrap" | "smoke" | "rebuild" | "pull" | "update"
	Label       string   `json:"label"` // human label for the header
	Running     bool     `json:"running"`
	OK          bool     `json:"ok"`
	Lines       []string `json:"lines"`    // capped in-memory tail
	LogPath     string   `json:"log_path"` // complete on-disk record
	StartedUnix int64    `json:"started_unix"`
}

type opTracker struct {
	mu   sync.Mutex
	cur  *OpView
	file *os.File
}

// start begins a new operation, opens its own log file, and returns the line
// recorder. The in-memory panel buffer ACCUMULATES across runs in a session —
// the previous run's lines are kept and a separator added — so switching
// workflows doesn't wipe what you were reading. (Each run still gets its own
// complete log file; the panel is a capped session tail.)
func (t *opTracker) start(kind, label string) func(string) {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.file != nil {
		_ = t.file.Close()
		t.file = nil
	}
	ts := time.Now()
	logPath := ""
	if home, err := os.UserHomeDir(); err == nil {
		dir := filepath.Join(home, ".laborforge", "logs")
		if os.MkdirAll(dir, 0o755) == nil {
			p := filepath.Join(dir, fmt.Sprintf("%s-%d.log", kind, ts.Unix()))
			if f, err := os.Create(p); err == nil {
				t.file = f
				logPath = p
			}
		}
	}
	var lines []string
	if t.cur != nil && len(t.cur.Lines) > 0 {
		lines = append(t.cur.Lines, "", "──────── "+label+" ────────")
	} else {
		lines = []string{"──────── " + label + " ────────"}
	}
	if n := len(lines); n > opLogCap {
		lines = append([]string(nil), lines[n-opLogCap:]...)
	}
	t.cur = &OpView{Kind: kind, Label: label, Running: true, Lines: lines, LogPath: logPath, StartedUnix: ts.Unix()}
	return t.line
}

func (t *opTracker) line(s string) {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.file != nil {
		_, _ = t.file.WriteString(s + "\n") // complete durable record
	}
	if t.cur == nil {
		return
	}
	t.cur.Lines = append(t.cur.Lines, s)
	if n := len(t.cur.Lines); n > opLogCap {
		t.cur.Lines = append([]string(nil), t.cur.Lines[n-opLogCap:]...)
	}
}

func (t *opTracker) finish(ok bool) {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.cur != nil {
		t.cur.Running = false
		t.cur.OK = ok
	}
	if t.file != nil {
		_ = t.file.Sync()
		_ = t.file.Close()
		t.file = nil
	}
}

func (t *opTracker) snapshot() *OpView {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.cur == nil {
		return nil
	}
	cp := *t.cur
	cp.Lines = append([]string(nil), t.cur.Lines...)
	return &cp
}

// OpStatus returns the current/last streamed operation so the UI can recover
// progress after a webview reload (nil when none has run).
func (s *Service) OpStatus(_ context.Context) *OpView { return s.ops.snapshot() }
