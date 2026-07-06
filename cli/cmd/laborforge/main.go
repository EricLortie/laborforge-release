package main

import (
	"fmt"
	"os"
	"path/filepath"

	"github.com/laborforge/cli/internal/cli"
	"github.com/laborforge/cli/internal/logging"
)

var (
	version = "dev"
	commit  = "none"
	date    = "unknown"
)

func main() {
	guiChild := os.Getenv("LF_GUI_CHILD") == "1"

	// Set up file logging to capture errors even when TUI is active
	logPath := getLogPath()
	fileLogger, err := logging.NewFileLogger(logPath, logging.WithFileLevel(logging.LevelDebug))
	if err == nil {
		if guiChild {
			// Spawned by the desktop Console — log to file only; stdout/stderr go to the GUI pipe.
			logging.SetDefaultLogger(fileLogger)
		} else {
			// Use multi-logger: console (for non-TUI) + file (always)
			consoleLogger := logging.NewConsoleLogger()
			multiLogger := logging.NewMultiLogger(consoleLogger, fileLogger)
			logging.SetDefaultLogger(multiLogger)
		}
		logging.Debug("CLI starting", logging.Fields{
			"version":    version,
			"log_path":   logPath,
			"gui_child":  guiChild,
		})
	}

	app := cli.New(cli.BuildInfo{
		Version: version,
		Commit:  commit,
		Date:    date,
	})

	if err := app.Execute(); err != nil {
		logging.Error("CLI exited with error", logging.Fields{"error": err.Error()})
		if !guiChild {
			fmt.Fprintf(os.Stderr, "Error: %v\n", err)
		}
		os.Exit(1)
	}
}

// getLogPath returns the path for the CLI log file
func getLogPath() string {
	// Try to use home directory
	if home, err := os.UserHomeDir(); err == nil {
		logDir := filepath.Join(home, ".laborforge", "logs")
		return filepath.Join(logDir, "cli.log")
	}
	// Fallback to current directory
	return "laborforge-cli.log"
}
