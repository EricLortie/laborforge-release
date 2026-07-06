package database

import (
	"fmt"
	"time"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/laborforge/cli/internal/tools"
)

// BackupTool creates a backup of the database
type BackupTool struct{}

func (t *BackupTool) Name() string { return "db_backup" }

func (t *BackupTool) Description() string {
	return "Create a backup of the LaborForge PostgreSQL database"
}

func (t *BackupTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"output": map[string]any{
				"type":        "string",
				"description": "Output file path (default: laborforge-backup-{timestamp}.dump)",
			},
			"format": map[string]any{
				"type":        "string",
				"description": "Backup format",
				"enum":        []string{"custom", "plain", "tar"},
				"default":     "custom",
			},
		},
	}
}

func (t *BackupTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryDatabase,
		RequiresDocker: true,
	}
}

func (t *BackupTool) Execute(args map[string]any) (*tools.Result, error) {
	output, _ := args["output"].(string)
	format, _ := args["format"].(string)
	if format == "" {
		format = "custom"
	}

	if output == "" {
		timestamp := time.Now().Format("20060102_150405")
		ext := ".dump"
		if format == "plain" {
			ext = ".sql"
		} else if format == "tar" {
			ext = ".tar"
		}
		output = fmt.Sprintf("laborforge-backup-%s%s", timestamp, ext)
	}

	// Map format to pg_dump flag
	formatFlag := "c" // custom
	switch format {
	case "plain":
		formatFlag = "p"
	case "tar":
		formatFlag = "t"
	}

	pgContainer := compose.DefaultContainerName("postgres")

	// Create backup using pg_dump
	cmd := executil.Command("docker", "exec", pgContainer,
		"pg_dump", "-U", "postgres", "-d", "app_db", "-F", formatFlag, "-f", "/tmp/backup.dump")

	if err := cmd.Run(); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to create database backup: " + err.Error(),
		}, nil
	}

	// Copy backup out of container
	copyCmd := executil.Command("docker", "cp", pgContainer+":/tmp/backup.dump", output)
	if err := copyCmd.Run(); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to copy backup: " + err.Error(),
		}, nil
	}

	// Clean up temp file in container
	executil.Command("docker", "exec", pgContainer, "rm", "/tmp/backup.dump").Run()

	return &tools.Result{
		Success: true,
		Message: "Backup created: " + output,
		Data: map[string]any{
			"output": output,
			"format": format,
		},
	}, nil
}

// RestoreTool restores a database backup
type RestoreTool struct{}

func (t *RestoreTool) Name() string { return "db_restore" }

func (t *RestoreTool) Description() string {
	return "Restore the LaborForge database from a backup file"
}

func (t *RestoreTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"input": map[string]any{
				"type":        "string",
				"description": "Input backup file path",
			},
			"clean": map[string]any{
				"type":        "boolean",
				"description": "Drop existing objects before restoring",
				"default":     true,
			},
		},
		"required": []string{"input"},
	}
}

func (t *RestoreTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryDatabase,
		RequiresDocker: true,
		Dangerous:      true,
	}
}

func (t *RestoreTool) Execute(args map[string]any) (*tools.Result, error) {
	input, ok := args["input"].(string)
	if !ok || input == "" {
		return &tools.Result{
			Success: false,
			Error:   "Input file path is required",
		}, nil
	}

	clean, _ := args["clean"].(bool)
	pgContainer := compose.DefaultContainerName("postgres")

	// Copy backup into container
	copyCmd := executil.Command("docker", "cp", input, pgContainer+":/tmp/restore.dump")
	if err := copyCmd.Run(); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to copy backup file: " + err.Error(),
		}, nil
	}

	// Restore using pg_restore
	restoreArgs := []string{"exec", pgContainer,
		"pg_restore", "-U", "postgres", "-d", "app_db"}
	if clean {
		restoreArgs = append(restoreArgs, "--clean")
	}
	restoreArgs = append(restoreArgs, "/tmp/restore.dump")

	cmd := executil.Command("docker", restoreArgs...)
	if err := cmd.Run(); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to restore database: " + err.Error(),
		}, nil
	}

	// Clean up temp file
	executil.Command("docker", "exec", pgContainer, "rm", "/tmp/restore.dump").Run()

	return &tools.Result{
		Success: true,
		Message: "Database restored from: " + input,
		Data: map[string]any{
			"input": input,
			"clean": clean,
		},
	}, nil
}
