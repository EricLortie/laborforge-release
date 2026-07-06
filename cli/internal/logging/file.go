package logging

import (
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"time"
)

// FileLogger logs to a file
type FileLogger struct {
	mu       sync.Mutex
	level    Level
	file     *os.File
	path     string
	fields   Fields
	err      error
	maxSize  int64 // Max file size in bytes (0 = no limit)
	maxAge   int   // Max age in days (0 = no limit)
	compress bool  // Compress rotated files
}

// FileOption is a functional option for FileLogger
type FileOption func(*FileLogger)

// WithFileLevel sets the log level
func WithFileLevel(level Level) FileOption {
	return func(l *FileLogger) {
		l.level = level
	}
}

// WithMaxSize sets the max file size for rotation (in bytes)
func WithMaxSize(size int64) FileOption {
	return func(l *FileLogger) {
		l.maxSize = size
	}
}

// WithMaxAge sets the max age for log files (in days)
func WithMaxAge(days int) FileOption {
	return func(l *FileLogger) {
		l.maxAge = days
	}
}

// NewFileLogger creates a new file logger
func NewFileLogger(path string, opts ...FileOption) (*FileLogger, error) {
	// Ensure directory exists
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0755); err != nil {
		return nil, fmt.Errorf("failed to create log directory: %w", err)
	}

	// Open file for appending
	file, err := os.OpenFile(path, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0644)
	if err != nil {
		return nil, fmt.Errorf("failed to open log file: %w", err)
	}

	l := &FileLogger{
		level:  LevelInfo,
		file:   file,
		path:   path,
		fields: make(Fields),
	}

	for _, opt := range opts {
		opt(l)
	}

	return l, nil
}

// Close closes the log file
func (l *FileLogger) Close() error {
	l.mu.Lock()
	defer l.mu.Unlock()

	if l.file != nil {
		return l.file.Close()
	}
	return nil
}

func (l *FileLogger) log(level Level, msg string, fields ...Fields) {
	if level < l.level {
		return
	}

	l.mu.Lock()
	defer l.mu.Unlock()

	// Check for rotation
	if l.maxSize > 0 {
		if info, err := l.file.Stat(); err == nil && info.Size() >= l.maxSize {
			l.rotate()
		}
	}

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

	// Format timestamp
	timestamp := time.Now().Format("2006-01-02T15:04:05.000Z07:00")

	// Build log line
	line := fmt.Sprintf("%s [%s] %s", timestamp, level.String(), msg)

	// Add error if present
	if l.err != nil {
		line += fmt.Sprintf(" error=%v", l.err)
	}

	// Add fields if present
	if len(mergedFields) > 0 {
		line += " "
		for k, v := range mergedFields {
			line += fmt.Sprintf("%s=%v ", k, v)
		}
	}

	_, _ = fmt.Fprintln(l.file, line)
}

func (l *FileLogger) rotate() {
	// Close current file
	l.file.Close()

	// Rename to timestamped backup
	timestamp := time.Now().Format("20060102-150405")
	ext := filepath.Ext(l.path)
	base := l.path[:len(l.path)-len(ext)]
	backupPath := fmt.Sprintf("%s.%s%s", base, timestamp, ext)

	_ = os.Rename(l.path, backupPath)

	// Open new file
	l.file, _ = os.OpenFile(l.path, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0644)

	// Clean old files if maxAge is set
	if l.maxAge > 0 {
		l.cleanOldFiles()
	}
}

func (l *FileLogger) cleanOldFiles() {
	dir := filepath.Dir(l.path)
	base := filepath.Base(l.path)
	ext := filepath.Ext(base)
	prefix := base[:len(base)-len(ext)]

	cutoff := time.Now().AddDate(0, 0, -l.maxAge)

	entries, err := os.ReadDir(dir)
	if err != nil {
		return
	}

	for _, entry := range entries {
		if entry.IsDir() {
			continue
		}

		name := entry.Name()
		// Check if it's a rotated log file
		if len(name) <= len(prefix) || name[:len(prefix)] != prefix {
			continue
		}

		info, err := entry.Info()
		if err != nil {
			continue
		}

		if info.ModTime().Before(cutoff) {
			_ = os.Remove(filepath.Join(dir, name))
		}
	}
}

// Debug logs at debug level
func (l *FileLogger) Debug(msg string, fields ...Fields) {
	l.log(LevelDebug, msg, fields...)
}

// Info logs at info level
func (l *FileLogger) Info(msg string, fields ...Fields) {
	l.log(LevelInfo, msg, fields...)
}

// Warn logs at warn level
func (l *FileLogger) Warn(msg string, fields ...Fields) {
	l.log(LevelWarn, msg, fields...)
}

// Error logs at error level
func (l *FileLogger) Error(msg string, fields ...Fields) {
	l.log(LevelError, msg, fields...)
}

// Fatal logs at fatal level
func (l *FileLogger) Fatal(msg string, fields ...Fields) {
	l.log(LevelFatal, msg, fields...)
	os.Exit(1)
}

// Debugf logs formatted message at debug level
func (l *FileLogger) Debugf(format string, args ...any) {
	l.Debug(fmt.Sprintf(format, args...))
}

// Infof logs formatted message at info level
func (l *FileLogger) Infof(format string, args ...any) {
	l.Info(fmt.Sprintf(format, args...))
}

// Warnf logs formatted message at warn level
func (l *FileLogger) Warnf(format string, args ...any) {
	l.Warn(fmt.Sprintf(format, args...))
}

// Errorf logs formatted message at error level
func (l *FileLogger) Errorf(format string, args ...any) {
	l.Error(fmt.Sprintf(format, args...))
}

// Fatalf logs formatted message at fatal level
func (l *FileLogger) Fatalf(format string, args ...any) {
	l.Fatal(fmt.Sprintf(format, args...))
}

// WithFields returns a new logger with additional fields
func (l *FileLogger) WithFields(fields Fields) Logger {
	newFields := make(Fields)
	for k, v := range l.fields {
		newFields[k] = v
	}
	for k, v := range fields {
		newFields[k] = v
	}

	return &FileLogger{
		level:   l.level,
		file:    l.file,
		path:    l.path,
		fields:  newFields,
		err:     l.err,
		maxSize: l.maxSize,
		maxAge:  l.maxAge,
	}
}

// WithField returns a new logger with an additional field
func (l *FileLogger) WithField(key string, value any) Logger {
	return l.WithFields(Fields{key: value})
}

// WithError returns a new logger with an error attached
func (l *FileLogger) WithError(err error) Logger {
	return &FileLogger{
		level:   l.level,
		file:    l.file,
		path:    l.path,
		fields:  l.fields,
		err:     err,
		maxSize: l.maxSize,
		maxAge:  l.maxAge,
	}
}

// SetLevel sets the minimum log level
func (l *FileLogger) SetLevel(level Level) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.level = level
}

// Level returns the current log level
func (l *FileLogger) Level() Level {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.level
}

// MultiLogger logs to multiple loggers
type MultiLogger struct {
	loggers []Logger
	level   Level
}

// NewMultiLogger creates a logger that writes to multiple destinations
func NewMultiLogger(loggers ...Logger) *MultiLogger {
	return &MultiLogger{
		loggers: loggers,
		level:   LevelInfo,
	}
}

func (l *MultiLogger) Debug(msg string, fields ...Fields) {
	for _, logger := range l.loggers {
		logger.Debug(msg, fields...)
	}
}

func (l *MultiLogger) Info(msg string, fields ...Fields) {
	for _, logger := range l.loggers {
		logger.Info(msg, fields...)
	}
}

func (l *MultiLogger) Warn(msg string, fields ...Fields) {
	for _, logger := range l.loggers {
		logger.Warn(msg, fields...)
	}
}

func (l *MultiLogger) Error(msg string, fields ...Fields) {
	for _, logger := range l.loggers {
		logger.Error(msg, fields...)
	}
}

func (l *MultiLogger) Fatal(msg string, fields ...Fields) {
	for _, logger := range l.loggers {
		logger.Fatal(msg, fields...)
	}
}

func (l *MultiLogger) Debugf(format string, args ...any) {
	l.Debug(fmt.Sprintf(format, args...))
}

func (l *MultiLogger) Infof(format string, args ...any) {
	l.Info(fmt.Sprintf(format, args...))
}

func (l *MultiLogger) Warnf(format string, args ...any) {
	l.Warn(fmt.Sprintf(format, args...))
}

func (l *MultiLogger) Errorf(format string, args ...any) {
	l.Error(fmt.Sprintf(format, args...))
}

func (l *MultiLogger) Fatalf(format string, args ...any) {
	l.Fatal(fmt.Sprintf(format, args...))
}

func (l *MultiLogger) WithFields(fields Fields) Logger {
	newLoggers := make([]Logger, len(l.loggers))
	for i, logger := range l.loggers {
		newLoggers[i] = logger.WithFields(fields)
	}
	return &MultiLogger{loggers: newLoggers, level: l.level}
}

func (l *MultiLogger) WithField(key string, value any) Logger {
	return l.WithFields(Fields{key: value})
}

func (l *MultiLogger) WithError(err error) Logger {
	newLoggers := make([]Logger, len(l.loggers))
	for i, logger := range l.loggers {
		newLoggers[i] = logger.WithError(err)
	}
	return &MultiLogger{loggers: newLoggers, level: l.level}
}

func (l *MultiLogger) SetLevel(level Level) {
	l.level = level
	for _, logger := range l.loggers {
		logger.SetLevel(level)
	}
}

func (l *MultiLogger) Level() Level {
	return l.level
}
