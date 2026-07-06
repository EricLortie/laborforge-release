// Package logging provides structured logging for the CLI
package logging

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"sync"
	"time"
)

// Level represents log levels
type Level int

const (
	LevelDebug Level = iota
	LevelInfo
	LevelWarn
	LevelError
	LevelFatal
)

func (l Level) String() string {
	switch l {
	case LevelDebug:
		return "DEBUG"
	case LevelInfo:
		return "INFO"
	case LevelWarn:
		return "WARN"
	case LevelError:
		return "ERROR"
	case LevelFatal:
		return "FATAL"
	default:
		return "UNKNOWN"
	}
}

// Color returns the ANSI color code for the level
func (l Level) Color() string {
	switch l {
	case LevelDebug:
		return "\033[36m" // Cyan
	case LevelInfo:
		return "\033[32m" // Green
	case LevelWarn:
		return "\033[33m" // Yellow
	case LevelError:
		return "\033[31m" // Red
	case LevelFatal:
		return "\033[35m" // Magenta
	default:
		return "\033[0m"
	}
}

// ParseLevel parses a level from string
func ParseLevel(s string) Level {
	switch s {
	case "debug", "DEBUG":
		return LevelDebug
	case "info", "INFO":
		return LevelInfo
	case "warn", "WARN", "warning", "WARNING":
		return LevelWarn
	case "error", "ERROR":
		return LevelError
	case "fatal", "FATAL":
		return LevelFatal
	default:
		return LevelInfo
	}
}

// Fields represents structured log fields
type Fields map[string]any

// Entry represents a log entry
type Entry struct {
	Time     time.Time `json:"time"`
	Level    Level     `json:"-"`
	LevelStr string    `json:"level"`
	Message  string    `json:"message"`
	Fields   Fields    `json:"fields,omitempty"`
	Error    string    `json:"error,omitempty"`
}

// Logger defines the logging interface
type Logger interface {
	// Debug logs at debug level
	Debug(msg string, fields ...Fields)

	// Info logs at info level
	Info(msg string, fields ...Fields)

	// Warn logs at warn level
	Warn(msg string, fields ...Fields)

	// Error logs at error level
	Error(msg string, fields ...Fields)

	// Fatal logs at fatal level and exits
	Fatal(msg string, fields ...Fields)

	// Debugf logs formatted message at debug level
	Debugf(format string, args ...any)

	// Infof logs formatted message at info level
	Infof(format string, args ...any)

	// Warnf logs formatted message at warn level
	Warnf(format string, args ...any)

	// Errorf logs formatted message at error level
	Errorf(format string, args ...any)

	// Fatalf logs formatted message at fatal level and exits
	Fatalf(format string, args ...any)

	// WithFields returns a new logger with additional fields
	WithFields(fields Fields) Logger

	// WithField returns a new logger with an additional field
	WithField(key string, value any) Logger

	// WithError returns a new logger with an error attached
	WithError(err error) Logger

	// SetLevel sets the minimum log level
	SetLevel(level Level)

	// Level returns the current log level
	Level() Level
}

// ConsoleLogger is a console logger with color support
type ConsoleLogger struct {
	mu       sync.Mutex
	level    Level
	output   io.Writer
	fields   Fields
	err      error
	colorize bool
	json     bool
}

// NewConsoleLogger creates a new console logger
func NewConsoleLogger() *ConsoleLogger {
	return &ConsoleLogger{
		level:    LevelInfo,
		output:   os.Stderr,
		fields:   make(Fields),
		colorize: true,
		json:     false,
	}
}

// NewConsoleLoggerWithOptions creates a console logger with options
func NewConsoleLoggerWithOptions(opts ...ConsoleOption) *ConsoleLogger {
	l := NewConsoleLogger()
	for _, opt := range opts {
		opt(l)
	}
	return l
}

// ConsoleOption is a functional option for ConsoleLogger
type ConsoleOption func(*ConsoleLogger)

// WithOutput sets the output writer
func WithOutput(w io.Writer) ConsoleOption {
	return func(l *ConsoleLogger) {
		l.output = w
	}
}

// WithLevel sets the log level
func WithLevel(level Level) ConsoleOption {
	return func(l *ConsoleLogger) {
		l.level = level
	}
}

// WithColorize enables/disables color output
func WithColorize(colorize bool) ConsoleOption {
	return func(l *ConsoleLogger) {
		l.colorize = colorize
	}
}

// WithJSON enables JSON output format
func WithJSON(jsonFormat bool) ConsoleOption {
	return func(l *ConsoleLogger) {
		l.json = jsonFormat
		if jsonFormat {
			l.colorize = false // Disable colors for JSON
		}
	}
}

func (l *ConsoleLogger) log(level Level, msg string, fields ...Fields) {
	if level < l.level {
		return
	}

	l.mu.Lock()
	defer l.mu.Unlock()

	// Merge fields
	mergedFields := make(Fields)
	for k, v := range l.fields {
		mergedFields[k] = v
	}
	for _, f := range fields {
		for k, v := range f {
			mergedFields[k] = v
		}
	}

	now := time.Now()

	if l.json {
		l.logJSON(level, msg, mergedFields, now)
	} else {
		l.logText(level, msg, mergedFields, now)
	}

	// Handle fatal by exiting
	if level == LevelFatal {
		os.Exit(1)
	}
}

func (l *ConsoleLogger) logText(level Level, msg string, fields Fields, t time.Time) {
	// Format timestamp
	timestamp := t.Format("15:04:05")

	// Format level with color if enabled
	levelStr := level.String()
	if l.colorize {
		levelStr = l.colorLevel(level)
	}

	// Build log line
	line := fmt.Sprintf("%s %s %s", timestamp, levelStr, msg)

	// Add error if present
	if l.err != nil {
		line += fmt.Sprintf(" error=%v", l.err)
	}

	// Add fields if present
	if len(fields) > 0 {
		line += " "
		for k, v := range fields {
			line += fmt.Sprintf("%s=%v ", k, v)
		}
	}

	_, _ = fmt.Fprintln(l.output, line)
}

func (l *ConsoleLogger) logJSON(level Level, msg string, fields Fields, t time.Time) {
	entry := Entry{
		Time:     t,
		Level:    level,
		LevelStr: level.String(),
		Message:  msg,
		Fields:   fields,
	}

	if l.err != nil {
		entry.Error = l.err.Error()
	}

	data, _ := json.Marshal(entry)
	_, _ = fmt.Fprintln(l.output, string(data))
}

func (l *ConsoleLogger) colorLevel(level Level) string {
	reset := "\033[0m"
	return fmt.Sprintf("%s%-5s%s", level.Color(), level.String(), reset)
}

// Debug logs at debug level
func (l *ConsoleLogger) Debug(msg string, fields ...Fields) {
	l.log(LevelDebug, msg, fields...)
}

// Info logs at info level
func (l *ConsoleLogger) Info(msg string, fields ...Fields) {
	l.log(LevelInfo, msg, fields...)
}

// Warn logs at warn level
func (l *ConsoleLogger) Warn(msg string, fields ...Fields) {
	l.log(LevelWarn, msg, fields...)
}

// Error logs at error level
func (l *ConsoleLogger) Error(msg string, fields ...Fields) {
	l.log(LevelError, msg, fields...)
}

// Fatal logs at fatal level and exits
func (l *ConsoleLogger) Fatal(msg string, fields ...Fields) {
	l.log(LevelFatal, msg, fields...)
}

// Debugf logs formatted message at debug level
func (l *ConsoleLogger) Debugf(format string, args ...any) {
	l.Debug(fmt.Sprintf(format, args...))
}

// Infof logs formatted message at info level
func (l *ConsoleLogger) Infof(format string, args ...any) {
	l.Info(fmt.Sprintf(format, args...))
}

// Warnf logs formatted message at warn level
func (l *ConsoleLogger) Warnf(format string, args ...any) {
	l.Warn(fmt.Sprintf(format, args...))
}

// Errorf logs formatted message at error level
func (l *ConsoleLogger) Errorf(format string, args ...any) {
	l.Error(fmt.Sprintf(format, args...))
}

// Fatalf logs formatted message at fatal level and exits
func (l *ConsoleLogger) Fatalf(format string, args ...any) {
	l.Fatal(fmt.Sprintf(format, args...))
}

// WithFields returns a new logger with additional fields
func (l *ConsoleLogger) WithFields(fields Fields) Logger {
	newFields := make(Fields)
	for k, v := range l.fields {
		newFields[k] = v
	}
	for k, v := range fields {
		newFields[k] = v
	}

	return &ConsoleLogger{
		level:    l.level,
		output:   l.output,
		fields:   newFields,
		err:      l.err,
		colorize: l.colorize,
		json:     l.json,
	}
}

// WithField returns a new logger with an additional field
func (l *ConsoleLogger) WithField(key string, value any) Logger {
	return l.WithFields(Fields{key: value})
}

// WithError returns a new logger with an error attached
func (l *ConsoleLogger) WithError(err error) Logger {
	return &ConsoleLogger{
		level:    l.level,
		output:   l.output,
		fields:   l.fields,
		err:      err,
		colorize: l.colorize,
		json:     l.json,
	}
}

// SetLevel sets the minimum log level
func (l *ConsoleLogger) SetLevel(level Level) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.level = level
}

// Level returns the current log level
func (l *ConsoleLogger) Level() Level {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.level
}

// NopLogger is a no-op logger that discards all logs
type NopLogger struct{}

// NewNopLogger creates a new no-op logger
func NewNopLogger() *NopLogger {
	return &NopLogger{}
}

func (l *NopLogger) Debug(msg string, fields ...Fields)     {}
func (l *NopLogger) Info(msg string, fields ...Fields)      {}
func (l *NopLogger) Warn(msg string, fields ...Fields)      {}
func (l *NopLogger) Error(msg string, fields ...Fields)     {}
func (l *NopLogger) Fatal(msg string, fields ...Fields)     {}
func (l *NopLogger) Debugf(format string, args ...any)      {}
func (l *NopLogger) Infof(format string, args ...any)       {}
func (l *NopLogger) Warnf(format string, args ...any)       {}
func (l *NopLogger) Errorf(format string, args ...any)      {}
func (l *NopLogger) Fatalf(format string, args ...any)      {}
func (l *NopLogger) WithFields(fields Fields) Logger        { return l }
func (l *NopLogger) WithField(key string, value any) Logger { return l }
func (l *NopLogger) WithError(err error) Logger             { return l }
func (l *NopLogger) SetLevel(level Level)                   {}
func (l *NopLogger) Level() Level                           { return LevelInfo }

// Global logger instance
var defaultLogger Logger = NewConsoleLogger()

// SetDefaultLogger sets the global logger
func SetDefaultLogger(l Logger) {
	defaultLogger = l
}

// Default returns the default logger
func Default() Logger {
	return defaultLogger
}

// Package-level logging functions using default logger

// Debug logs at debug level
func Debug(msg string, fields ...Fields) {
	defaultLogger.Debug(msg, fields...)
}

// Info logs at info level
func Info(msg string, fields ...Fields) {
	defaultLogger.Info(msg, fields...)
}

// Warn logs at warn level
func Warn(msg string, fields ...Fields) {
	defaultLogger.Warn(msg, fields...)
}

// Error logs at error level
func Error(msg string, fields ...Fields) {
	defaultLogger.Error(msg, fields...)
}

// Fatal logs at fatal level
func Fatal(msg string, fields ...Fields) {
	defaultLogger.Fatal(msg, fields...)
}

// Context key for logger
type contextKey struct{}

// WithContext adds a logger to context
func WithContext(ctx context.Context, l Logger) context.Context {
	return context.WithValue(ctx, contextKey{}, l)
}

// FromContext retrieves the logger from context
func FromContext(ctx context.Context) Logger {
	if l, ok := ctx.Value(contextKey{}).(Logger); ok {
		return l
	}
	return Default()
}
