package export

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"
)

// validNamePattern matches safe export names (alphanumeric, hyphens, underscores, dots)
var validNamePattern = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9._-]*$`)

// validateExportName ensures the export name is safe (no path traversal)
func validateExportName(name string) error {
	if name == "" {
		return fmt.Errorf("export name cannot be empty")
	}
	if len(name) > 255 {
		return fmt.Errorf("export name too long (max 255 characters)")
	}
	if strings.Contains(name, "/") || strings.Contains(name, "\\") {
		return fmt.Errorf("export name cannot contain path separators")
	}
	if strings.Contains(name, "..") {
		return fmt.Errorf("export name cannot contain '..'")
	}
	if !validNamePattern.MatchString(name) {
		return fmt.Errorf("export name contains invalid characters")
	}
	return nil
}

// validateEnv ensures the environment name is safe
func validateEnv(env string) error {
	if env != "dev" && env != "prod" {
		return fmt.Errorf("env must be 'dev' or 'prod'")
	}
	return nil
}

// ListExports retrieves available exports from the container
func ListExports(ctx context.Context, exportType ExportType, env string) ([]ExportInfo, error) {
	containerPath := ContainerPaths[exportType]
	if containerPath == "" {
		containerPath = ContainerPaths[ExportTypeEcosystem]
	}

	// Python script to list exports with metadata
	script := fmt.Sprintf(`
import os
import json
from pathlib import Path
from datetime import datetime

export_dir = Path("%s")
if not export_dir.exists():
    print(json.dumps([]))
else:
    exports = []
    for item in sorted(export_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if item.is_dir():
            total_size = sum(f.stat().st_size for f in item.rglob("*") if f.is_file())
            file_count = sum(1 for f in item.rglob("*") if f.is_file())
            exports.append({
                "name": item.name,
                "path": str(item),
                "size_bytes": total_size,
                "modified_at": datetime.fromtimestamp(item.stat().st_mtime).isoformat(),
                "file_count": file_count,
            })
    print(json.dumps(exports[:20]))
`, containerPath)

	containerName := fmt.Sprintf("laborforge-%s-api-1", env)
	cmd := executil.CommandContext(ctx, "docker", "exec", containerName, "python", "-c", script)

	output, err := cmd.Output()
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			return nil, fmt.Errorf("failed to list exports: %s", string(exitErr.Stderr))
		}
		return nil, fmt.Errorf("failed to execute docker command: %w", err)
	}

	var exports []ExportInfo
	if err := json.Unmarshal(output, &exports); err != nil {
		return nil, fmt.Errorf("failed to parse export list: %w", err)
	}

	// Add human-readable sizes
	for i := range exports {
		exports[i].SizeHuman = HumanSize(exports[i].SizeBytes)
	}

	return exports, nil
}

// DownloadExport downloads a specific export from the container
func DownloadExport(ctx context.Context, exportName string, exportType ExportType, env string, destDir string) (*DownloadResult, error) {
	startTime := time.Now()
	result := &DownloadResult{
		ExportName: exportName,
	}

	// Validate inputs
	if err := validateExportName(exportName); err != nil {
		result.Error = err.Error()
		result.DurationMs = time.Since(startTime).Milliseconds()
		return result, nil
	}
	if err := validateEnv(env); err != nil {
		result.Error = err.Error()
		result.DurationMs = time.Since(startTime).Milliseconds()
		return result, nil
	}

	containerPath := ContainerPaths[exportType]
	if containerPath == "" {
		containerPath = ContainerPaths[ExportTypeEcosystem]
	}

	sourcePath := fmt.Sprintf("%s/%s", containerPath, exportName)
	containerName := fmt.Sprintf("laborforge-%s-api-1", env)

	// Determine destination
	if destDir == "" {
		destDir = LocalExportBase
	}
	localPath := filepath.Join(destDir, exportName)

	// Ensure destination directory exists
	if err := os.MkdirAll(filepath.Dir(localPath), 0755); err != nil {
		result.Error = fmt.Sprintf("failed to create destination directory: %v", err)
		result.DurationMs = time.Since(startTime).Milliseconds()
		return result, nil
	}

	// Use docker cp to copy the export
	cmd := executil.CommandContext(ctx, "docker", "cp",
		fmt.Sprintf("%s:%s", containerName, sourcePath),
		localPath,
	)

	if output, err := cmd.CombinedOutput(); err != nil {
		result.Error = fmt.Sprintf("docker cp failed: %s", strings.TrimSpace(string(output)))
		result.DurationMs = time.Since(startTime).Milliseconds()
		return result, nil
	}

	// Calculate downloaded size
	size, err := calculateDirSize(localPath)
	if err != nil {
		result.Error = fmt.Sprintf("download completed but failed to verify: %v", err)
		result.DurationMs = time.Since(startTime).Milliseconds()
		return result, nil
	}

	result.Success = true
	result.LocalPath = localPath
	result.SizeBytes = size
	result.SizeHuman = HumanSize(size)
	result.DurationMs = time.Since(startTime).Milliseconds()

	return result, nil
}

// DownloadAllExports downloads multiple exports from the container
func DownloadAllExports(ctx context.Context, exportType ExportType, env string, maxExports int, destDir string) (*BulkDownloadResult, error) {
	startTime := time.Now()
	result := &BulkDownloadResult{
		Downloaded: []DownloadResult{},
		Errors:     []DownloadResult{},
	}

	// List available exports
	exports, err := ListExports(ctx, exportType, env)
	if err != nil {
		return nil, fmt.Errorf("failed to list exports: %w", err)
	}

	if len(exports) == 0 {
		result.DurationMs = time.Since(startTime).Milliseconds()
		return result, nil
	}

	// Limit number of exports
	if maxExports > 0 && len(exports) > maxExports {
		exports = exports[:maxExports]
	}

	var totalSize int64

	// Download each export
	for _, export := range exports {
		dlResult, err := DownloadExport(ctx, export.Name, exportType, env, destDir)
		if err != nil {
			dlResult = &DownloadResult{
				ExportName: export.Name,
				Error:      err.Error(),
			}
		}

		if dlResult.Success {
			result.Downloaded = append(result.Downloaded, *dlResult)
			totalSize += dlResult.SizeBytes
		} else {
			result.Errors = append(result.Errors, *dlResult)
		}
	}

	result.Success = len(result.Errors) == 0
	result.TotalSize = HumanSize(totalSize)
	result.DurationMs = time.Since(startTime).Milliseconds()

	return result, nil
}

// DeleteExport removes an export from the container
func DeleteExport(ctx context.Context, exportName string, exportType ExportType, env string) error {
	// Validate inputs
	if err := validateExportName(exportName); err != nil {
		return err
	}
	if err := validateEnv(env); err != nil {
		return err
	}

	containerPath := ContainerPaths[exportType]
	if containerPath == "" {
		containerPath = ContainerPaths[ExportTypeEcosystem]
	}

	targetPath := fmt.Sprintf("%s/%s", containerPath, exportName)
	containerName := fmt.Sprintf("laborforge-%s-api-1", env)

	cmd := executil.CommandContext(ctx, "docker", "exec", containerName,
		"rm", "-rf", targetPath,
	)

	if output, err := cmd.CombinedOutput(); err != nil {
		return fmt.Errorf("failed to delete export: %s", strings.TrimSpace(string(output)))
	}

	return nil
}

// CleanupOldExports removes exports older than the specified duration
func CleanupOldExports(ctx context.Context, exportType ExportType, env string, maxAge time.Duration) (int, error) {
	exports, err := ListExports(ctx, exportType, env)
	if err != nil {
		return 0, err
	}

	cutoff := time.Now().Add(-maxAge)
	deleted := 0

	for _, export := range exports {
		if export.ModifiedAt.Before(cutoff) {
			if err := DeleteExport(ctx, export.Name, exportType, env); err != nil {
				continue // Log but don't fail on individual delete errors
			}
			deleted++
		}
	}

	return deleted, nil
}

// SaveManifest creates a manifest file documenting downloaded exports
func SaveManifest(destDir string, results []DownloadResult, source string) error {
	var totalSize int64
	for _, r := range results {
		totalSize += r.SizeBytes
	}

	manifest := ExportManifest{
		CreatedAt: time.Now(),
		Source:    source,
		Exports:   results,
		TotalSize: totalSize,
	}

	manifestPath := filepath.Join(destDir, "manifest.json")
	data, err := json.MarshalIndent(manifest, "", "  ")
	if err != nil {
		return fmt.Errorf("failed to marshal manifest: %w", err)
	}

	if err := os.WriteFile(manifestPath, data, 0644); err != nil {
		return fmt.Errorf("failed to write manifest: %w", err)
	}

	return nil
}

// calculateDirSize recursively calculates directory size
func calculateDirSize(path string) (int64, error) {
	var size int64

	err := filepath.Walk(path, func(_ string, info os.FileInfo, err error) error {
		if err != nil {
			return err
		}
		if !info.IsDir() {
			size += info.Size()
		}
		return nil
	})

	return size, err
}
