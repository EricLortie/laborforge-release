// Package output provides polished terminal output formatting for the LaborForge CLI.
package output

import (
	"bufio"
	"fmt"
	"io"
	"os"
	"runtime"
	"strings"
	"sync"
	"time"

	"golang.org/x/term"
)

// ANSI escape codes for cursor control
const (
	CursorUp      = "\033[%dA"
	CursorDown    = "\033[%dB"
	ClearLine     = "\033[2K"
	CursorStart   = "\033[0G"
	CursorSave    = "\033[s"
	CursorRestore = "\033[u"
	HideCursor    = "\033[?25l"
	ShowCursor    = "\033[?25h"
)

// LogWindow displays subprocess output in a scrolling fixed-height window
// similar to Docker's build output display.
type LogWindow struct {
	mu              sync.Mutex
	lines           []string
	maxLines        int
	title           string
	showTimestamp   bool
	lastUpdate      time.Time
	updateRate      time.Duration
	rendered        int // number of lines currently rendered
	started         bool
	done            chan struct{}
	spinner         int
	spinnerChars    []rune
	simpleMode      bool // fallback for non-TTY or Windows cmd.exe
	lastPrintedLine int  // for simple mode: track last printed line
	startTime       time.Time
}

// isTerminalCapable checks if the terminal supports ANSI escape codes
func isTerminalCapable() bool {
	// Check if stdout is a terminal
	if !term.IsTerminal(int(os.Stdout.Fd())) {
		return false
	}

	// Check for environment variables that indicate limited terminal
	if os.Getenv("LABORFORGE_SIMPLE_OUTPUT") == "1" {
		return false
	}
	if os.Getenv("CI") == "true" {
		return false
	}

	// On Windows, check for ConEmu, Windows Terminal, or other capable terminals
	if runtime.GOOS == "windows" {
		// Windows Terminal sets WT_SESSION
		if os.Getenv("WT_SESSION") != "" {
			return true
		}
		// ConEmu sets ConEmuANSI
		if os.Getenv("ConEmuANSI") == "ON" {
			return true
		}
		// ANSICON provides ANSI support for cmd.exe
		if os.Getenv("ANSICON") != "" {
			return true
		}
		// VS Code terminal sets TERM_PROGRAM
		if os.Getenv("TERM_PROGRAM") != "" {
			return true
		}
		// Check for TERM variable (set by Git Bash, MSYS2, etc.)
		termEnv := os.Getenv("TERM")
		if termEnv != "" && termEnv != "dumb" {
			return true
		}
		// Windows 10 1903+ supports ANSI by default, but detection is unreliable
		// Default to simple mode on Windows unless we detect a capable terminal
		return false
	}

	return true
}

// LogWindowConfig configures the log window behavior
type LogWindowConfig struct {
	MaxLines      int           // Maximum number of visible lines (default: 8)
	Title         string        // Title shown above the window
	ShowTimestamp bool          // Show elapsed time in header
	UpdateRate    time.Duration // Minimum time between redraws (default: 100ms)
}

// DefaultLogWindowConfig returns sensible defaults
func DefaultLogWindowConfig() LogWindowConfig {
	return LogWindowConfig{
		MaxLines:      8,
		Title:         "Output",
		ShowTimestamp: true,
		UpdateRate:    100 * time.Millisecond,
	}
}

// NewLogWindow creates a new log window with the given configuration
func NewLogWindow(config LogWindowConfig) *LogWindow {
	if config.MaxLines <= 0 {
		config.MaxLines = 8
	}
	if config.UpdateRate <= 0 {
		config.UpdateRate = 100 * time.Millisecond
	}

	return &LogWindow{
		lines:         make([]string, 0),
		maxLines:      config.MaxLines,
		title:         config.Title,
		showTimestamp: config.ShowTimestamp,
		lastUpdate:    time.Now(),
		updateRate:    config.UpdateRate,
		done:          make(chan struct{}),
		spinnerChars:  []rune{'⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏'},
		simpleMode:    !isTerminalCapable(),
		startTime:     time.Now(),
	}
}

// Start begins displaying the log window
func (lw *LogWindow) Start() {
	lw.mu.Lock()
	defer lw.mu.Unlock()

	if lw.started {
		return
	}
	lw.started = true
	lw.startTime = time.Now()
	lw.lastUpdate = time.Now()

	if lw.simpleMode {
		// Simple mode: just print a header
		fmt.Printf("  %s%s %s...%s\n", Cyan, IconBullet, lw.title, Reset)
		return
	}

	// Hide cursor during display
	fmt.Print(HideCursor)

	// Draw initial frame
	lw.drawFrame()

	// Start spinner goroutine
	go lw.runSpinner()
}

// Stop ends the log window display and shows final state
func (lw *LogWindow) Stop() {
	lw.mu.Lock()
	defer lw.mu.Unlock()

	if !lw.started {
		return
	}

	lw.started = false

	if lw.simpleMode {
		// Simple mode: print elapsed time summary
		elapsed := formatDuration(time.Since(lw.startTime))
		fmt.Printf("  %s%s %s completed (%s, %d lines)%s\n",
			Dim, IconBullet, lw.title, elapsed, len(lw.lines), Reset)
		return
	}

	close(lw.done)

	// Clear the dynamic area and redraw as static
	lw.clearDisplay()

	// Show cursor again
	fmt.Print(ShowCursor)
}

// AddLine adds a new line to the log window
func (lw *LogWindow) AddLine(line string) {
	lw.mu.Lock()
	defer lw.mu.Unlock()

	// Truncate very long lines
	if len(line) > 120 {
		line = line[:117] + "..."
	}

	lw.lines = append(lw.lines, line)

	// Keep only the last maxLines * 2 lines in memory (for scrollback)
	if len(lw.lines) > lw.maxLines*10 {
		lw.lines = lw.lines[len(lw.lines)-lw.maxLines*5:]
	}

	if lw.simpleMode {
		// Simple mode: print new lines directly with rate limiting
		// Only print important lines (errors, warnings, success) or rate-limit others
		isError := strings.Contains(line, "ERROR") || strings.Contains(line, "FAIL") || strings.Contains(line, "Exception")
		isWarning := strings.Contains(line, "WARNING") || strings.Contains(line, "WARN")
		isSuccess := strings.Contains(line, "SUCCESS") || strings.Contains(line, "✓") || strings.Contains(line, "Complete")
		isMilestone := strings.Contains(line, "Seeding ") || strings.Contains(line, "Creating ") ||
			strings.Contains(line, "Importing ") || strings.Contains(line, "Starting ") ||
			strings.Contains(line, "Finished ") || strings.Contains(line, "Running ")

		// Print immediately: errors, warnings, success, milestones
		// Rate limit: everything else (including verbose INFO logs)
		shouldPrint := isError || isWarning || isSuccess || isMilestone ||
			time.Since(lw.lastUpdate) >= 500*time.Millisecond // Show progress every 500ms

		if shouldPrint {
			// Color based on content
			lineColor := Dim
			if isError {
				lineColor = Red
			} else if isWarning {
				lineColor = Yellow
			} else if isSuccess {
				lineColor = Green
			} else if isMilestone {
				lineColor = Cyan
			}

			// Truncate long lines for display
			displayLine := line
			if len(displayLine) > 100 {
				displayLine = displayLine[:97] + "..."
			}

			fmt.Printf("    %s%s%s\n", lineColor, displayLine, Reset)
			lw.lastUpdate = time.Now()
			lw.lastPrintedLine = len(lw.lines) - 1
		}
		return
	}

	// Redraw if enough time has passed
	if time.Since(lw.lastUpdate) >= lw.updateRate && lw.started {
		lw.redraw()
		lw.lastUpdate = time.Now()
	}
}

// StreamFrom reads from a reader and adds lines to the window
// Returns the full output as a string when the reader is closed
func (lw *LogWindow) StreamFrom(reader io.Reader) string {
	var output strings.Builder
	scanner := bufio.NewScanner(reader)

	// Buffer for long lines
	buf := make([]byte, 64*1024)
	scanner.Buffer(buf, len(buf))

	for scanner.Scan() {
		line := scanner.Text()
		output.WriteString(line + "\n")
		lw.AddLine(line)
	}

	return output.String()
}

// runSpinner updates the spinner animation
func (lw *LogWindow) runSpinner() {
	ticker := time.NewTicker(80 * time.Millisecond)
	defer ticker.Stop()

	for {
		select {
		case <-lw.done:
			return
		case <-ticker.C:
			lw.mu.Lock()
			if lw.started {
				lw.spinner = (lw.spinner + 1) % len(lw.spinnerChars)
				lw.redraw()
			}
			lw.mu.Unlock()
		}
	}
}

// drawFrame draws the initial window frame
func (lw *LogWindow) drawFrame() {
	width := 80

	// Top border with title
	elapsed := ""
	if lw.showTimestamp {
		elapsed = fmt.Sprintf(" %s ", formatDuration(time.Since(lw.lastUpdate)))
	}
	titleLen := len(lw.title) + 4 + len(elapsed)
	leftPad := (width - titleLen) / 2

	fmt.Printf("  %s┌%s %s%s%s %s%s┐%s\n",
		Dim, strings.Repeat("─", leftPad-1),
		Cyan, lw.title, Reset+Dim, elapsed,
		strings.Repeat("─", width-titleLen-leftPad), Reset)

	// Empty content lines
	for i := 0; i < lw.maxLines; i++ {
		fmt.Printf("  %s│%s%s%s│%s\n",
			Dim, Reset, strings.Repeat(" ", width-2), Dim, Reset)
	}

	// Bottom border
	fmt.Printf("  %s└%s┘%s\n", Dim, strings.Repeat("─", width-2), Reset)

	lw.rendered = lw.maxLines + 2 // header + content + footer
}

// clearDisplay clears the window display
func (lw *LogWindow) clearDisplay() {
	// Move cursor up to the top of our window
	if lw.rendered > 0 {
		fmt.Printf(CursorUp, lw.rendered)
	}

	// Clear each line
	for i := 0; i < lw.rendered; i++ {
		fmt.Print(ClearLine)
		fmt.Println()
	}

	// Move back up
	if lw.rendered > 0 {
		fmt.Printf(CursorUp, lw.rendered)
	}
}

// redraw updates the window content in place
func (lw *LogWindow) redraw() {
	width := 80

	// Calculate which lines to show
	startIdx := 0
	if len(lw.lines) > lw.maxLines {
		startIdx = len(lw.lines) - lw.maxLines
	}
	visibleLines := lw.lines[startIdx:]

	// Move cursor to start of window
	if lw.rendered > 0 {
		fmt.Printf(CursorUp, lw.rendered)
	}

	// Top border with title and elapsed time
	elapsed := ""
	if lw.showTimestamp {
		elapsed = formatDuration(time.Since(lw.lastUpdate))
	}

	spinChar := string(lw.spinnerChars[lw.spinner])
	titleStr := fmt.Sprintf(" %s%s%s %s %s%s%s ",
		Cyan, lw.title, Reset+Dim,
		spinChar,
		Yellow, elapsed, Reset+Dim)

	// Calculate actual display length (without ANSI codes)
	titleDisplayLen := len(lw.title) + 1 + 1 + 1 + len(elapsed) + 2 // spaces and spinner

	leftPad := 2
	rightPad := width - titleDisplayLen - leftPad - 4

	if rightPad < 0 {
		rightPad = 0
	}

	fmt.Print(ClearLine)
	fmt.Printf("  %s┌%s%s%s┐%s\n",
		Dim, strings.Repeat("─", leftPad), titleStr, strings.Repeat("─", rightPad), Reset)

	// Content lines
	for i := 0; i < lw.maxLines; i++ {
		fmt.Print(ClearLine)
		if i < len(visibleLines) {
			line := visibleLines[i]
			// Pad or truncate to fit
			displayLine := line
			if len(displayLine) > width-4 {
				displayLine = displayLine[:width-7] + "..."
			}

			// Color based on content
			lineColor := ""
			if strings.Contains(line, "ERROR") || strings.Contains(line, "FAIL") {
				lineColor = Red
			} else if strings.Contains(line, "WARNING") || strings.Contains(line, "WARN") {
				lineColor = Yellow
			} else if strings.Contains(line, "SUCCESS") || strings.Contains(line, "✓") || strings.Contains(line, "OK") {
				lineColor = Green
			} else if strings.Contains(line, "INFO:") || strings.Contains(line, "Seeding") || strings.Contains(line, "Running") {
				lineColor = Cyan
			}

			padding := width - 4 - len(displayLine)
			if padding < 0 {
				padding = 0
			}
			fmt.Printf("  %s│%s %s%s%s%s %s│%s\n",
				Dim, Reset,
				lineColor, displayLine, Reset,
				strings.Repeat(" ", padding),
				Dim, Reset)
		} else {
			fmt.Printf("  %s│%s%s%s│%s\n",
				Dim, Reset, strings.Repeat(" ", width-4), Dim, Reset)
		}
	}

	// Bottom border with line count
	lineInfo := fmt.Sprintf(" %d lines ", len(lw.lines))
	rightBorder := width - 2 - len(lineInfo)
	if rightBorder < 0 {
		rightBorder = 0
	}

	fmt.Print(ClearLine)
	fmt.Printf("  %s└%s%s%s┘%s\n",
		Dim, strings.Repeat("─", rightBorder), lineInfo, strings.Repeat("─", 0), Reset)

	lw.rendered = lw.maxLines + 2
}

// GetAllLines returns all captured lines
func (lw *LogWindow) GetAllLines() []string {
	lw.mu.Lock()
	defer lw.mu.Unlock()
	result := make([]string, len(lw.lines))
	copy(result, lw.lines)
	return result
}

// GetOutput returns the full output as a string
func (lw *LogWindow) GetOutput() string {
	lw.mu.Lock()
	defer lw.mu.Unlock()
	return strings.Join(lw.lines, "\n")
}

// PrintFinalSummary prints a static summary of the captured output
func (lw *LogWindow) PrintFinalSummary(showLastN int) {
	lines := lw.GetAllLines()
	if len(lines) == 0 {
		return
	}

	startIdx := 0
	if len(lines) > showLastN {
		startIdx = len(lines) - showLastN
	}

	fmt.Printf("  %s%s Last %d lines of output:%s\n", Dim, IconBullet, showLastN, Reset)
	for _, line := range lines[startIdx:] {
		if strings.TrimSpace(line) != "" {
			fmt.Printf("    %s%s%s\n", Dim, line, Reset)
		}
	}
}
