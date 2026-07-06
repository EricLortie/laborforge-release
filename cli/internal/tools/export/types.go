// Package export provides tools for managing and downloading exports from LaborForge containers.
// It supports both local Docker environments and remote GCP deployments.
package export

import (
	"fmt"
	"time"
)

// ExportType represents the type of export
type ExportType string

const (
	ExportTypeEcosystem  ExportType = "ecosystem"
	ExportTypeDiagnostic ExportType = "diagnostic"
	ExportTypeTestResult ExportType = "test_results"
)

// ContainerPaths maps export types to their container paths
var ContainerPaths = map[ExportType]string{
	ExportTypeEcosystem:  "/app/logs/exports",
	ExportTypeDiagnostic: "/app/logs/diagnostic_exports",
	ExportTypeTestResult: "/app/logs/test_results",
}

// LocalExportBase is the default local destination directory
const LocalExportBase = "exports/downloads"

// ExportInfo represents metadata about an export in the container
type ExportInfo struct {
	Name       string    `json:"name"`
	Path       string    `json:"path"`
	SizeBytes  int64     `json:"size_bytes"`
	SizeHuman  string    `json:"size_human"`
	ModifiedAt time.Time `json:"modified_at"`
	FileCount  int       `json:"file_count,omitempty"`
}

// DownloadResult represents the result of a download operation
type DownloadResult struct {
	Success    bool   `json:"success"`
	ExportName string `json:"export_name"`
	LocalPath  string `json:"local_path,omitempty"`
	SizeBytes  int64  `json:"size_bytes,omitempty"`
	SizeHuman  string `json:"size_human,omitempty"`
	Error      string `json:"error,omitempty"`
	DurationMs int64  `json:"duration_ms"`
}

// BulkDownloadResult represents results from downloading multiple exports
type BulkDownloadResult struct {
	Success    bool             `json:"success"`
	Downloaded []DownloadResult `json:"downloaded"`
	Errors     []DownloadResult `json:"errors"`
	TotalSize  string           `json:"total_size"`
	DurationMs int64            `json:"duration_ms"`
}

// ExportManifest records metadata about downloaded exports
type ExportManifest struct {
	CreatedAt time.Time        `json:"created_at"`
	Source    string           `json:"source"` // "local" or "remote:{instance}"
	Exports   []DownloadResult `json:"exports"`
	TotalSize int64            `json:"total_size_bytes"`
}

// RemoteConfig holds configuration for remote GCP operations
type RemoteConfig struct {
	ProjectID string
	Zone      string
	Instance  string
	GCloudDir string // Path to gcloud config directory
}

// String returns a human-readable size string
func HumanSize(bytes int64) string {
	const unit = 1024
	if bytes < unit {
		return formatSize(float64(bytes), "B")
	}
	div, exp := int64(unit), 0
	for n := bytes / unit; n >= unit; n /= unit {
		div *= unit
		exp++
	}
	units := []string{"KB", "MB", "GB", "TB"}
	return formatSize(float64(bytes)/float64(div), units[exp])
}

func formatSize(size float64, unit string) string {
	if size == float64(int64(size)) {
		return fmt.Sprintf("%d %s", int64(size), unit)
	}
	return fmt.Sprintf("%.1f %s", size, unit)
}
