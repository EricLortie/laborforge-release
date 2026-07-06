package logging

import (
	"bytes"
	"context"
	"encoding/json"
	"strings"
	"testing"
)

func TestConsoleLogger(t *testing.T) {
	var buf bytes.Buffer
	logger := NewConsoleLoggerWithOptions(
		WithOutput(&buf),
		WithLevel(LevelDebug),
		WithColorize(false),
	)

	logger.Info("test message")

	output := buf.String()
	if !strings.Contains(output, "INFO") {
		t.Errorf("Expected INFO in output, got: %s", output)
	}
	if !strings.Contains(output, "test message") {
		t.Errorf("Expected 'test message' in output, got: %s", output)
	}
}

func TestConsoleLoggerLevels(t *testing.T) {
	tests := []struct {
		name     string
		logLevel Level
		logFn    func(Logger)
		expected bool
	}{
		{"debug at debug", LevelDebug, func(l Logger) { l.Debug("msg") }, true},
		{"debug at info", LevelInfo, func(l Logger) { l.Debug("msg") }, false},
		{"info at info", LevelInfo, func(l Logger) { l.Info("msg") }, true},
		{"warn at info", LevelInfo, func(l Logger) { l.Warn("msg") }, true},
		{"error at warn", LevelWarn, func(l Logger) { l.Error("msg") }, true},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			var buf bytes.Buffer
			logger := NewConsoleLoggerWithOptions(
				WithOutput(&buf),
				WithLevel(tt.logLevel),
				WithColorize(false),
			)

			tt.logFn(logger)

			hasOutput := buf.Len() > 0
			if hasOutput != tt.expected {
				t.Errorf("Expected output=%v, got=%v", tt.expected, hasOutput)
			}
		})
	}
}

func TestConsoleLoggerWithFields(t *testing.T) {
	var buf bytes.Buffer
	logger := NewConsoleLoggerWithOptions(
		WithOutput(&buf),
		WithColorize(false),
	)

	logger.Info("test", Fields{"key": "value"})

	output := buf.String()
	if !strings.Contains(output, "key=value") {
		t.Errorf("Expected 'key=value' in output, got: %s", output)
	}
}

func TestConsoleLoggerWithFieldsChained(t *testing.T) {
	var buf bytes.Buffer
	logger := NewConsoleLoggerWithOptions(
		WithOutput(&buf),
		WithColorize(false),
	)

	child := logger.WithField("request_id", "123")
	child.Info("test")

	output := buf.String()
	if !strings.Contains(output, "request_id=123") {
		t.Errorf("Expected 'request_id=123' in output, got: %s", output)
	}
}

func TestConsoleLoggerJSON(t *testing.T) {
	var buf bytes.Buffer
	logger := NewConsoleLoggerWithOptions(
		WithOutput(&buf),
		WithJSON(true),
	)

	logger.Info("test message", Fields{"key": "value"})

	var entry map[string]any
	if err := json.Unmarshal(buf.Bytes(), &entry); err != nil {
		t.Fatalf("Failed to parse JSON output: %v", err)
	}

	if entry["message"] != "test message" {
		t.Errorf("Expected message='test message', got=%v", entry["message"])
	}
	if entry["level"] != "INFO" {
		t.Errorf("Expected level='INFO', got=%v", entry["level"])
	}
}

func TestNopLogger(t *testing.T) {
	logger := NewNopLogger()

	// Should not panic
	logger.Debug("test")
	logger.Info("test")
	logger.Warn("test")
	logger.Error("test")
	logger.Debugf("test %s", "arg")
	logger.Infof("test %s", "arg")

	child := logger.WithField("key", "value")
	child.Info("test")
}

func TestLoggerFromContext(t *testing.T) {
	var buf bytes.Buffer
	logger := NewConsoleLoggerWithOptions(
		WithOutput(&buf),
		WithColorize(false),
	)

	ctx := WithContext(context.Background(), logger)
	retrieved := FromContext(ctx)

	retrieved.Info("from context")

	if buf.Len() == 0 {
		t.Error("Expected output from context logger")
	}
}

func TestLoggerFromContextDefault(t *testing.T) {
	ctx := context.Background()
	logger := FromContext(ctx)

	if logger == nil {
		t.Error("Expected non-nil logger from context")
	}
}

func TestParseLevel(t *testing.T) {
	tests := []struct {
		input    string
		expected Level
	}{
		{"debug", LevelDebug},
		{"DEBUG", LevelDebug},
		{"info", LevelInfo},
		{"INFO", LevelInfo},
		{"warn", LevelWarn},
		{"warning", LevelWarn},
		{"error", LevelError},
		{"ERROR", LevelError},
		{"fatal", LevelFatal},
		{"unknown", LevelInfo}, // default
	}

	for _, tt := range tests {
		t.Run(tt.input, func(t *testing.T) {
			level := ParseLevel(tt.input)
			if level != tt.expected {
				t.Errorf("ParseLevel(%q) = %v, want %v", tt.input, level, tt.expected)
			}
		})
	}
}

func TestLevelString(t *testing.T) {
	tests := []struct {
		level    Level
		expected string
	}{
		{LevelDebug, "DEBUG"},
		{LevelInfo, "INFO"},
		{LevelWarn, "WARN"},
		{LevelError, "ERROR"},
		{LevelFatal, "FATAL"},
	}

	for _, tt := range tests {
		t.Run(tt.expected, func(t *testing.T) {
			if got := tt.level.String(); got != tt.expected {
				t.Errorf("Level.String() = %v, want %v", got, tt.expected)
			}
		})
	}
}

func TestLoggerWithError(t *testing.T) {
	var buf bytes.Buffer
	logger := NewConsoleLoggerWithOptions(
		WithOutput(&buf),
		WithColorize(false),
	)

	err := &testError{msg: "test error"}
	child := logger.WithError(err)
	child.Error("operation failed")

	output := buf.String()
	if !strings.Contains(output, "error=test error") {
		t.Errorf("Expected error in output, got: %s", output)
	}
}

type testError struct {
	msg string
}

func (e *testError) Error() string {
	return e.msg
}

func TestLoggerFormattedMethods(t *testing.T) {
	var buf bytes.Buffer
	logger := NewConsoleLoggerWithOptions(
		WithOutput(&buf),
		WithLevel(LevelDebug),
		WithColorize(false),
	)

	logger.Debugf("debug %s", "message")
	logger.Infof("info %d", 42)
	logger.Warnf("warn %v", true)
	logger.Errorf("error %s", "occurred")

	output := buf.String()
	if !strings.Contains(output, "debug message") {
		t.Error("Expected formatted debug message")
	}
	if !strings.Contains(output, "info 42") {
		t.Error("Expected formatted info message")
	}
}

func TestLoggerLevel(t *testing.T) {
	logger := NewConsoleLogger()

	logger.SetLevel(LevelWarn)
	if logger.Level() != LevelWarn {
		t.Errorf("Expected level WARN, got %v", logger.Level())
	}

	logger.SetLevel(LevelDebug)
	if logger.Level() != LevelDebug {
		t.Errorf("Expected level DEBUG, got %v", logger.Level())
	}
}
