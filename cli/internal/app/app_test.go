package app

import (
	"bytes"
	"errors"
	"io"
	"os"
	"strings"
	"testing"

	"github.com/laborforge/cli/internal/tools"
)

// stubTool is a minimal Tool implementation that lets each test inject a
// canned response.  Used to exercise runStepTool without depending on any
// real tool's side effects.
type stubTool struct {
	name string
	run  func(args map[string]any) (*tools.Result, error)
}

func (s *stubTool) Name() string               { return s.name }
func (s *stubTool) Description() string        { return "" }
func (s *stubTool) Parameters() map[string]any { return nil }
func (s *stubTool) Execute(args map[string]any) (*tools.Result, error) {
	return s.run(args)
}

// withCapturedStdout swaps os.Stdout for a pipe, runs fn, and returns
// what fn wrote.  Used to assert that runStepTool actually prints the
// success Message (the load-bearing UX win this PR adds).
func withCapturedStdout(t *testing.T, fn func()) string {
	t.Helper()
	orig := os.Stdout
	r, w, err := os.Pipe()
	if err != nil {
		t.Fatalf("os.Pipe: %v", err)
	}
	os.Stdout = w
	done := make(chan struct{})
	var buf bytes.Buffer
	go func() {
		_, _ = io.Copy(&buf, r)
		close(done)
	}()

	defer func() {
		_ = w.Close()
		<-done
		os.Stdout = orig
	}()

	fn()
	_ = w.Close()
	<-done
	os.Stdout = orig
	// Re-create the pipe write side so the deferred close doesn't double-fire.
	w = nil
	return buf.String()
}

func TestRunStepTool_PrintsMessageOnSuccess(t *testing.T) {
	registry := tools.NewRegistry()
	registry.Register(&stubTool{
		name: "happy",
		run: func(args map[string]any) (*tools.Result, error) {
			return &tools.Result{
				Success: true,
				Message: "Already at head (abc); no migrations to apply.",
			}, nil
		},
	})

	out := withCapturedStdout(t, func() {
		if err := runStepTool(registry, "happy", nil, "label"); err != nil {
			t.Errorf("unexpected error: %v", err)
		}
	})

	if !strings.Contains(out, "Already at head (abc); no migrations to apply.") {
		t.Errorf("expected success Message in stdout, got %q", out)
	}
}

func TestRunStepTool_NoMessageStaysQuiet(t *testing.T) {
	// A tool that returns Success=true but no Message should produce
	// no stdout output — the caller's outer ``fmt.Println("Step X...")``
	// is the only visible line.
	registry := tools.NewRegistry()
	registry.Register(&stubTool{
		name: "quiet",
		run: func(args map[string]any) (*tools.Result, error) {
			return &tools.Result{Success: true}, nil
		},
	})

	out := withCapturedStdout(t, func() {
		if err := runStepTool(registry, "quiet", nil, "label"); err != nil {
			t.Errorf("unexpected error: %v", err)
		}
	})

	if strings.TrimSpace(out) != "" {
		t.Errorf("expected no output, got %q", out)
	}
}

func TestRunStepTool_TransportErrorPreservedViaErrorsIs(t *testing.T) {
	// When ``registry.Execute`` returns err != nil, runStepTool wraps it
	// with %w so errors.Is still finds the original.  This matters for
	// callers that do typed handling on a specific underlying error.
	sentinel := errors.New("transport boom")
	registry := tools.NewRegistry()
	registry.Register(&stubTool{
		name: "transport-fail",
		run: func(args map[string]any) (*tools.Result, error) {
			return nil, sentinel
		},
	})

	err := runStepTool(registry, "transport-fail", nil, "pull images")
	if err == nil {
		t.Fatal("expected error, got nil")
	}
	if !errors.Is(err, sentinel) {
		t.Errorf("errors.Is(err, sentinel) should be true; err = %v", err)
	}
	if !strings.Contains(err.Error(), "pull images") {
		t.Errorf("expected label in error message, got %q", err.Error())
	}
}

func TestRunStepTool_ToolReportedFailureSurfacesResultError(t *testing.T) {
	// The previous app.go pattern produced ``failed to pull images: <nil>``
	// when result.Success=false but err=nil — the actual diagnostic in
	// result.Error was silently dropped.  This case is the regression
	// guard for that fix.
	registry := tools.NewRegistry()
	registry.Register(&stubTool{
		name: "tool-fail",
		run: func(args map[string]any) (*tools.Result, error) {
			return &tools.Result{
				Success: false,
				Error:   "image registry returned 503",
			}, nil
		},
	})

	err := runStepTool(registry, "tool-fail", nil, "pull images")
	if err == nil {
		t.Fatal("expected error, got nil")
	}
	msg := err.Error()
	if !strings.Contains(msg, "pull images") {
		t.Errorf("expected label in error message, got %q", msg)
	}
	if !strings.Contains(msg, "image registry returned 503") {
		t.Errorf("expected tool-reported Error in message, got %q", msg)
	}
	if strings.Contains(msg, "<nil>") {
		t.Errorf("error must not contain bare <nil>, got %q", msg)
	}
}

func TestRunStepTool_FailureWithEmptyErrorStillReports(t *testing.T) {
	// Some tools return Success=false with no Error message (sloppy but
	// allowed).  The helper should still produce a non-empty error
	// rather than ``failed to X: ``.
	registry := tools.NewRegistry()
	registry.Register(&stubTool{
		name: "silent-fail",
		run: func(args map[string]any) (*tools.Result, error) {
			return &tools.Result{Success: false}, nil
		},
	})

	err := runStepTool(registry, "silent-fail", nil, "seed database")
	if err == nil {
		t.Fatal("expected error, got nil")
	}
	if !strings.Contains(err.Error(), "seed database failed") {
		t.Errorf("expected ``seed database failed``, got %q", err.Error())
	}
}
