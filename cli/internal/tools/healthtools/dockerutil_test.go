package healthtools

import (
	"errors"
	"strings"
	"testing"
)

// Same shape as cli/internal/tools/database/migrate_test.go.  The two
// helpers are independent copies for now (see dockerutil.go comment) so
// the test coverage has to live with each.

func TestHealthtoolsFormatExecError_NilErr(t *testing.T) {
	if got := formatExecError("stdout", "stderr", nil); got != nil {
		t.Errorf("nil err should produce nil result, got %v", got)
	}
}

func TestHealthtoolsFormatExecError_FoldsStderr(t *testing.T) {
	base := errors.New("exit status 1")
	got := formatExecError("", "psql: error: connection to server failed", base)
	if got == nil {
		t.Fatal("expected error, got nil")
	}
	if !strings.Contains(got.Error(), "exit status 1") {
		t.Errorf("error should wrap base: %q", got)
	}
	if !strings.Contains(got.Error(), "connection to server failed") {
		t.Errorf("error should fold stderr: %q", got)
	}
	if !errors.Is(got, base) {
		t.Errorf("errors.Is should still match base: %q", got)
	}
}

func TestHealthtoolsFormatExecError_FallsBackToStdout(t *testing.T) {
	// psql ``-tA`` quiet mode sometimes routes diagnostics to stdout.
	base := errors.New("exit status 2")
	got := formatExecError("relation does not exist", "", base)
	if got == nil {
		t.Fatal("expected error, got nil")
	}
	if !strings.Contains(got.Error(), "relation does not exist") {
		t.Errorf("expected stdout fallback in error, got %q", got)
	}
}

func TestHealthtoolsFormatExecError_BareErrorOnEmptyBuffers(t *testing.T) {
	base := errors.New("exit status 137") // OOM-killed
	got := formatExecError("", "", base)
	if got != base {
		t.Errorf("with empty buffers, should return raw err, got %v", got)
	}
}
