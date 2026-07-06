package export

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/tools"
)

// ListExportsTool lists available exports in the container
type ListExportsTool struct{}

func (t *ListExportsTool) Name() string        { return "export_list" }
func (t *ListExportsTool) Description() string { return "List available exports in the container" }
func (t *ListExportsTool) Parameters() map[string]any {
	return map[string]any{
		"type": map[string]any{
			"type":        "string",
			"description": "Export type: ecosystem, diagnostic, or test_results",
			"default":     "ecosystem",
		},
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *ListExportsTool) Execute(args map[string]any) (*tools.Result, error) {
	exportTypeStr, _ := args["type"].(string)
	env, _ := args["env"].(string)

	if exportTypeStr == "" {
		exportTypeStr = "ecosystem"
	}
	if env == "" {
		env = "dev"
	}

	exportType := ExportType(exportTypeStr)

	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()

	exports, err := ListExports(ctx, exportType, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	if len(exports) == 0 {
		return &tools.Result{
			Success: true,
			Message: fmt.Sprintf("No %s exports found in container", exportTypeStr),
			Data:    exports,
		}, nil
	}

	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("Available %s exports (%d found)\n", exportTypeStr, len(exports)))
	sb.WriteString(strings.Repeat("=", 60) + "\n\n")

	for i, export := range exports {
		sb.WriteString(fmt.Sprintf("%d. %s\n", i+1, export.Name))
		sb.WriteString(fmt.Sprintf("   Size: %s (%d files)\n", export.SizeHuman, export.FileCount))
		sb.WriteString(fmt.Sprintf("   Modified: %s\n", export.ModifiedAt.Format("2006-01-02 15:04:05")))
		sb.WriteString("\n")
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    exports,
	}, nil
}

// DownloadExportTool downloads a specific export
type DownloadExportTool struct{}

func (t *DownloadExportTool) Name() string { return "export_download" }
func (t *DownloadExportTool) Description() string {
	return "Download a specific export from the container"
}
func (t *DownloadExportTool) Parameters() map[string]any {
	return map[string]any{
		"name": map[string]any{
			"type":        "string",
			"description": "Name of the export to download",
		},
		"type": map[string]any{
			"type":        "string",
			"description": "Export type: ecosystem, diagnostic, or test_results",
			"default":     "ecosystem",
		},
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
		"destination": map[string]any{
			"type":        "string",
			"description": "Local destination directory",
			"default":     "",
		},
	}
}

func (t *DownloadExportTool) Execute(args map[string]any) (*tools.Result, error) {
	name, _ := args["name"].(string)
	exportTypeStr, _ := args["type"].(string)
	env, _ := args["env"].(string)
	destination, _ := args["destination"].(string)

	if name == "" {
		return &tools.Result{
			Success: false,
			Error:   "export name is required",
		}, nil
	}

	if exportTypeStr == "" {
		exportTypeStr = "ecosystem"
	}
	if env == "" {
		env = "dev"
	}

	exportType := ExportType(exportTypeStr)

	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Minute)
	defer cancel()

	result, err := DownloadExport(ctx, name, exportType, env, destination)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	if !result.Success {
		return &tools.Result{
			Success: false,
			Error:   result.Error,
			Data:    result,
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Downloaded %s (%s) to %s in %dms",
			result.ExportName, result.SizeHuman, result.LocalPath, result.DurationMs),
		Data: result,
	}, nil
}

// DownloadAllExportsTool downloads all recent exports
type DownloadAllExportsTool struct{}

func (t *DownloadAllExportsTool) Name() string { return "export_download_all" }
func (t *DownloadAllExportsTool) Description() string {
	return "Download all recent exports from the container"
}
func (t *DownloadAllExportsTool) Parameters() map[string]any {
	return map[string]any{
		"type": map[string]any{
			"type":        "string",
			"description": "Export type: ecosystem, diagnostic, or test_results",
			"default":     "ecosystem",
		},
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
		"max": map[string]any{
			"type":        "integer",
			"description": "Maximum number of exports to download",
			"default":     5,
		},
		"destination": map[string]any{
			"type":        "string",
			"description": "Local destination directory",
			"default":     "",
		},
	}
}

func (t *DownloadAllExportsTool) Execute(args map[string]any) (*tools.Result, error) {
	exportTypeStr, _ := args["type"].(string)
	env, _ := args["env"].(string)
	maxExports := 5
	if m, ok := args["max"].(float64); ok {
		maxExports = int(m)
	}
	destination, _ := args["destination"].(string)

	if exportTypeStr == "" {
		exportTypeStr = "ecosystem"
	}
	if env == "" {
		env = "dev"
	}

	exportType := ExportType(exportTypeStr)

	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Minute)
	defer cancel()

	result, err := DownloadAllExports(ctx, exportType, env, maxExports, destination)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	var sb strings.Builder
	sb.WriteString("Bulk Download Results\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	if len(result.Downloaded) > 0 {
		sb.WriteString(fmt.Sprintf("Downloaded %d export(s):\n", len(result.Downloaded)))
		for _, dl := range result.Downloaded {
			sb.WriteString(fmt.Sprintf("  [OK] %s (%s)\n", dl.ExportName, dl.SizeHuman))
		}
		sb.WriteString("\n")
	}

	if len(result.Errors) > 0 {
		sb.WriteString(fmt.Sprintf("Failed %d export(s):\n", len(result.Errors)))
		for _, dl := range result.Errors {
			sb.WriteString(fmt.Sprintf("  [X] %s: %s\n", dl.ExportName, dl.Error))
		}
		sb.WriteString("\n")
	}

	sb.WriteString(fmt.Sprintf("Total size: %s | Duration: %dms\n", result.TotalSize, result.DurationMs))

	return &tools.Result{
		Success: result.Success,
		Message: sb.String(),
		Data:    result,
	}, nil
}

// DeleteExportTool deletes an export from the container
type DeleteExportTool struct{}

func (t *DeleteExportTool) Name() string        { return "export_delete" }
func (t *DeleteExportTool) Description() string { return "Delete an export from the container" }
func (t *DeleteExportTool) Parameters() map[string]any {
	return map[string]any{
		"name": map[string]any{
			"type":        "string",
			"description": "Name of the export to delete",
		},
		"type": map[string]any{
			"type":        "string",
			"description": "Export type: ecosystem, diagnostic, or test_results",
			"default":     "ecosystem",
		},
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *DeleteExportTool) Execute(args map[string]any) (*tools.Result, error) {
	name, _ := args["name"].(string)
	exportTypeStr, _ := args["type"].(string)
	env, _ := args["env"].(string)

	if name == "" {
		return &tools.Result{
			Success: false,
			Error:   "export name is required",
		}, nil
	}

	if exportTypeStr == "" {
		exportTypeStr = "ecosystem"
	}
	if env == "" {
		env = "dev"
	}

	exportType := ExportType(exportTypeStr)

	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()

	if err := DeleteExport(ctx, name, exportType, env); err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Deleted export: %s", name),
	}, nil
}

// CleanupExportsTool removes old exports from the container
type CleanupExportsTool struct{}

func (t *CleanupExportsTool) Name() string { return "export_cleanup" }
func (t *CleanupExportsTool) Description() string {
	return "Remove exports older than specified duration"
}
func (t *CleanupExportsTool) Parameters() map[string]any {
	return map[string]any{
		"type": map[string]any{
			"type":        "string",
			"description": "Export type: ecosystem, diagnostic, or test_results",
			"default":     "ecosystem",
		},
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
		"max_age_days": map[string]any{
			"type":        "integer",
			"description": "Delete exports older than this many days",
			"default":     7,
		},
	}
}

func (t *CleanupExportsTool) Execute(args map[string]any) (*tools.Result, error) {
	exportTypeStr, _ := args["type"].(string)
	env, _ := args["env"].(string)
	maxAgeDays := 7
	if d, ok := args["max_age_days"].(float64); ok {
		maxAgeDays = int(d)
	}

	if exportTypeStr == "" {
		exportTypeStr = "ecosystem"
	}
	if env == "" {
		env = "dev"
	}

	exportType := ExportType(exportTypeStr)
	maxAge := time.Duration(maxAgeDays) * 24 * time.Hour

	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()

	deleted, err := CleanupOldExports(ctx, exportType, env, maxAge)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Cleaned up %d export(s) older than %d days", deleted, maxAgeDays),
		Data: map[string]any{
			"deleted_count": deleted,
			"max_age_days":  maxAgeDays,
		},
	}, nil
}
