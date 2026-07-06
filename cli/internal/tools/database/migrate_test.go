package database

import (
	"errors"
	"strings"
	"testing"
)

func TestExtractRevisionToken(t *testing.T) {
	cases := []struct {
		name string
		in   string
		want string
	}{
		{
			name: "alembic current with INFO prefix lines",
			in: `INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Will assume transactional DDL.
d7e2f1a9c4b3`,
			want: "d7e2f1a9c4b3",
		},
		{
			name: "alembic current at head",
			in: `INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
a8b4c2d6e9f1 (head)`,
			want: "a8b4c2d6e9f1",
		},
		{
			name: "alembic heads single",
			in:   "a8b4c2d6e9f1 (head)",
			want: "a8b4c2d6e9f1",
		},
		{
			name: "empty output",
			in:   "",
			want: "",
		},
		{
			name: "only INFO lines (no current revision yet)",
			in: `INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Will assume transactional DDL.`,
			want: "",
		},
		{
			name: "leading whitespace + trailing junk",
			in:   "   d7e2f1a9c4b3   \n",
			want: "d7e2f1a9c4b3",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got := extractRevisionToken(tc.in)
			if got != tc.want {
				t.Errorf("extractRevisionToken(%q) = %q, want %q", tc.in, got, tc.want)
			}
		})
	}
}

func TestFormatExecError_NilErrPassesThrough(t *testing.T) {
	if got := formatExecError("stdout", "stderr", nil); got != nil {
		t.Errorf("nil err should produce nil result, got %v", got)
	}
}

func TestFormatExecError_FoldsStderr(t *testing.T) {
	// The bug-of-the-day: this exact stderr line was being dropped by
	// the old ``cmd.Output()`` path, leaving the operator with a bare
	// "exit status 1" and no way to diagnose.
	base := errors.New("exit status 1")
	got := formatExecError("", "ERROR: must be a member of pg_signal_backend", base)
	if got == nil {
		t.Fatal("expected error, got nil")
	}
	msg := got.Error()
	if !strings.Contains(msg, "exit status 1") {
		t.Errorf("error should wrap the original: %q", msg)
	}
	if !strings.Contains(msg, "must be a member of pg_signal_backend") {
		t.Errorf("error should fold stderr: %q", msg)
	}
	// errors.Is must still match the wrapped error so typed handling
	// in callers (today or future) keeps working.
	if !errors.Is(got, base) {
		t.Errorf("errors.Is should still find base error: %q", msg)
	}
}

func TestFormatExecError_FallsBackToStdoutWhenStderrEmpty(t *testing.T) {
	// psql -tA quiet mode sometimes routes the diagnostic to stdout
	// instead of stderr. Don't lose the message.
	base := errors.New("exit status 2")
	got := formatExecError("psql: error: connection refused", "", base)
	if got == nil {
		t.Fatal("expected error, got nil")
	}
	if !strings.Contains(got.Error(), "connection refused") {
		t.Errorf("error should fall back to stdout: %q", got)
	}
}

func TestFormatExecError_ReturnsRawWhenBothBuffersEmpty(t *testing.T) {
	// OOM-killed processes (exit 137) often produce no output at all.
	// Don't fabricate a message.
	base := errors.New("exit status 137")
	got := formatExecError("", "", base)
	if got != base {
		t.Errorf("with empty buffers, should return raw err, got %v", got)
	}
}

func TestFormatExecError_TrimsWhitespace(t *testing.T) {
	base := errors.New("exit status 1")
	got := formatExecError("", "\n  some error  \n\n", base)
	if got == nil {
		t.Fatal("expected error, got nil")
	}
	msg := got.Error()
	if strings.Contains(msg, "  some error") || strings.Contains(msg, "some error  ") {
		t.Errorf("error message should have trimmed whitespace: %q", msg)
	}
	if !strings.Contains(msg, "some error") {
		t.Errorf("error should still contain the trimmed message: %q", msg)
	}
}
