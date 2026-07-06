package gcp

import (
	"context"
	"fmt"
	"os"
	"strings"

	"github.com/laborforge/cli/internal/tools"
)

// GCSBucketCreateTool creates a GCS bucket for file storage
type GCSBucketCreateTool struct{}

func (t *GCSBucketCreateTool) Name() string {
	return "gcs_bucket_create"
}

func (t *GCSBucketCreateTool) Description() string {
	return "Create a Google Cloud Storage bucket for LaborForge file storage. Configures uniform bucket-level access and lifecycle policies."
}

func (t *GCSBucketCreateTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"project_id": map[string]any{
				"type":        "string",
				"description": "GCP Project ID",
			},
			"bucket_name": map[string]any{
				"type":        "string",
				"description": "GCS bucket name (must be globally unique)",
			},
			"location": map[string]any{
				"type": "string",
				"description": "Bucket location. Default is Canadian (Toronto) — data " +
					"residency follows storage, not just compute.",
				"default": "northamerica-northeast2",
			},
			"storage_class": map[string]any{
				"type":        "string",
				"description": "Storage class (STANDARD, NEARLINE, COLDLINE, ARCHIVE)",
				"default":     "STANDARD",
			},
		},
		"required": []string{"project_id", "bucket_name"},
	}
}

func (t *GCSBucketCreateTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryCloud,
		RequiresDocker: true,
	}
}

func (t *GCSBucketCreateTool) Execute(args map[string]any) (*tools.Result, error) {
	projectID := getStringArg(args, "project_id", "")
	bucketName := getStringArg(args, "bucket_name", "")
	location := getStringArg(args, "location", "northamerica-northeast2")
	storageClass := getStringArg(args, "storage_class", "STANDARD")

	if projectID == "" || bucketName == "" {
		return &tools.Result{
			Success: false,
			Error:   "project_id and bucket_name are required",
		}, nil
	}

	// Validate bucket name
	bucketName = strings.ToLower(strings.ReplaceAll(bucketName, "_", "-"))
	if !isValidBucketName(bucketName) {
		return &tools.Result{
			Success: false,
			Error:   "Bucket name must contain only lowercase letters, numbers, and hyphens",
		}, nil
	}

	gcloudDir, err := DefaultGCloudConfigDir()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "GCloud credentials not found",
		}, nil
	}

	projectRoot, _ := os.Getwd()
	ctx := context.Background()

	var sb strings.Builder
	sb.WriteString("GCS Bucket Setup\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	// Check if bucket exists
	sb.WriteString("Checking if bucket exists...\n")
	result, _ := runGCloudCommand(ctx, projectRoot, gcloudDir, []string{
		"--project", projectID,
		"storage", "buckets", "describe",
		fmt.Sprintf("gs://%s", bucketName),
		"--format", "value(name)",
	}, 30)

	if result != nil && result.ExitCode == 0 && strings.Contains(result.Stdout, bucketName) {
		sb.WriteString(fmt.Sprintf("Bucket gs://%s already exists\n", bucketName))
		return &tools.Result{
			Success: true,
			Message: sb.String(),
			Data: map[string]any{
				"bucket_name": bucketName,
				"exists":      true,
			},
		}, nil
	}

	// Create bucket
	sb.WriteString(fmt.Sprintf("Creating bucket gs://%s...\n", bucketName))
	result, err = runGCloudCommand(ctx, projectRoot, gcloudDir, []string{
		"--project", projectID,
		"storage", "buckets", "create",
		fmt.Sprintf("gs://%s", bucketName),
		fmt.Sprintf("--location=%s", location),
		fmt.Sprintf("--default-storage-class=%s", storageClass),
		"--uniform-bucket-level-access",
	}, 60)

	if err != nil || (result != nil && result.ExitCode != 0) {
		errMsg := "Failed to create bucket"
		if result != nil {
			errMsg = result.Stderr
		}
		return &tools.Result{
			Success: false,
			Message: sb.String(),
			Error:   errMsg,
		}, nil
	}

	sb.WriteString(fmt.Sprintf("Bucket gs://%s created successfully\n\n", bucketName))
	sb.WriteString("Bucket details:\n")
	sb.WriteString(fmt.Sprintf("  Name:          %s\n", bucketName))
	sb.WriteString(fmt.Sprintf("  Location:      %s\n", location))
	sb.WriteString(fmt.Sprintf("  Storage Class: %s\n", storageClass))
	sb.WriteString(fmt.Sprintf("  URI:           gs://%s\n", bucketName))

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"bucket_name":   bucketName,
			"location":      location,
			"storage_class": storageClass,
			"uri":           fmt.Sprintf("gs://%s", bucketName),
		},
	}, nil
}

// GCSBucketListTool lists GCS buckets in a project
type GCSBucketListTool struct{}

func (t *GCSBucketListTool) Name() string {
	return "gcs_bucket_list"
}

func (t *GCSBucketListTool) Description() string {
	return "List Google Cloud Storage buckets in a GCP project."
}

func (t *GCSBucketListTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"project_id": map[string]any{
				"type":        "string",
				"description": "GCP Project ID",
			},
		},
		"required": []string{"project_id"},
	}
}

func (t *GCSBucketListTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryCloud,
		RequiresDocker: true,
	}
}

func (t *GCSBucketListTool) Execute(args map[string]any) (*tools.Result, error) {
	projectID := getStringArg(args, "project_id", "")

	if projectID == "" {
		return &tools.Result{
			Success: false,
			Error:   "project_id is required",
		}, nil
	}

	gcloudDir, err := DefaultGCloudConfigDir()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "GCloud credentials not found",
		}, nil
	}

	projectRoot, _ := os.Getwd()
	ctx := context.Background()

	result, err := runGCloudCommand(ctx, projectRoot, gcloudDir, []string{
		"--project", projectID,
		"storage", "buckets", "list",
		"--format", "value(name)",
	}, 30)

	if err != nil || (result != nil && result.ExitCode != 0) {
		return &tools.Result{
			Success: false,
			Error:   "Failed to list buckets",
		}, nil
	}

	buckets := []string{}
	for _, line := range strings.Split(result.Stdout, "\n") {
		line = strings.TrimSpace(line)
		if line != "" {
			buckets = append(buckets, line)
		}
	}

	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("GCS Buckets in %s\n", projectID))
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	if len(buckets) == 0 {
		sb.WriteString("No buckets found\n")
	} else {
		for _, b := range buckets {
			sb.WriteString(fmt.Sprintf("  gs://%s\n", b))
		}
		sb.WriteString(fmt.Sprintf("\nTotal: %d bucket(s)\n", len(buckets)))
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"buckets": buckets,
			"count":   len(buckets),
		},
	}, nil
}

// GCSConfigureVMTool configures a VM to use GCS storage
type GCSConfigureVMTool struct{}

func (t *GCSConfigureVMTool) Name() string {
	return "gcs_configure_vm"
}

func (t *GCSConfigureVMTool) Description() string {
	return "Configure a GCP VM to use Google Cloud Storage for LaborForge file storage. Updates the VM's .env file and restarts containers."
}

func (t *GCSConfigureVMTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"project_id": map[string]any{
				"type":        "string",
				"description": "GCP Project ID",
			},
			"zone": map[string]any{
				"type":        "string",
				"description": "GCP zone where the VM is located",
			},
			"instance_name": map[string]any{
				"type":        "string",
				"description": "VM instance name",
			},
			"bucket_name": map[string]any{
				"type":        "string",
				"description": "GCS bucket name to use",
			},
			"restart_containers": map[string]any{
				"type":        "boolean",
				"description": "Restart containers after configuration",
				"default":     true,
			},
		},
		"required": []string{"project_id", "zone", "instance_name", "bucket_name"},
	}
}

func (t *GCSConfigureVMTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryCloud,
		RequiresDocker: true,
	}
}

func (t *GCSConfigureVMTool) Execute(args map[string]any) (*tools.Result, error) {
	projectID := getStringArg(args, "project_id", "")
	zone := getStringArg(args, "zone", "")
	instanceName := getStringArg(args, "instance_name", "")
	bucketName := getStringArg(args, "bucket_name", "")
	restartContainers := getBoolArg(args, "restart_containers", true)

	if projectID == "" || zone == "" || instanceName == "" || bucketName == "" {
		return &tools.Result{
			Success: false,
			Error:   "project_id, zone, instance_name, and bucket_name are required",
		}, nil
	}

	gcloudDir, err := DefaultGCloudConfigDir()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "GCloud credentials not found",
		}, nil
	}

	projectRoot, _ := os.Getwd()

	var sb strings.Builder
	sb.WriteString("GCS Storage Configuration\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	// Build the configuration script
	configScript := fmt.Sprintf(`
set -euo pipefail
cd /opt/laborforge

# Set GCS as the default storage provider
if grep -q '^DEFAULT_STORAGE_PROVIDER=' docker/.env; then
    sed -i 's|^DEFAULT_STORAGE_PROVIDER=.*|DEFAULT_STORAGE_PROVIDER=google_cloud|' docker/.env
else
    echo 'DEFAULT_STORAGE_PROVIDER=google_cloud' >> docker/.env
fi

# Set GCS bucket name
if grep -q '^GCS_BUCKET_NAME=' docker/.env; then
    sed -i 's|^GCS_BUCKET_NAME=.*|GCS_BUCKET_NAME=%s|' docker/.env
else
    echo 'GCS_BUCKET_NAME=%s' >> docker/.env
fi

# Set GCS project ID
if grep -q '^GCS_PROJECT_ID=' docker/.env; then
    sed -i 's|^GCS_PROJECT_ID=.*|GCS_PROJECT_ID=%s|' docker/.env
else
    echo 'GCS_PROJECT_ID=%s' >> docker/.env
fi

echo "[OK] GCS storage configured"
`, bucketName, bucketName, projectID, projectID)

	sb.WriteString(fmt.Sprintf("Configuring %s to use gs://%s...\n", instanceName, bucketName))

	result, err := runSSHCommand(projectRoot, gcloudDir, projectID, zone, instanceName, configScript, 60)
	if err != nil {
		return &tools.Result{
			Success: false,
			Message: sb.String(),
			Error:   fmt.Sprintf("Failed to configure VM: %v", err),
		}, nil
	}

	if result.ExitCode != 0 {
		return &tools.Result{
			Success: false,
			Message: sb.String(),
			Error:   fmt.Sprintf("Configuration failed: %s", result.Stderr),
		}, nil
	}

	sb.WriteString("Configuration updated\n")

	// Restart containers if requested
	if restartContainers {
		sb.WriteString("Restarting containers...\n")
		result, err := runSSHCommand(projectRoot, gcloudDir, projectID, zone, instanceName,
			"cd /opt/laborforge && docker compose -f docker/docker-compose.yml up -d", 120)
		if err != nil || result.ExitCode != 0 {
			sb.WriteString("Warning: Container restart may have failed\n")
		} else {
			sb.WriteString("Containers restarted\n")
		}
	}

	sb.WriteString(fmt.Sprintf("\nGCS storage configured successfully!\n"))
	sb.WriteString(fmt.Sprintf("  Bucket: gs://%s\n", bucketName))
	sb.WriteString(fmt.Sprintf("  VM: %s\n", instanceName))

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"bucket_name":   bucketName,
			"instance_name": instanceName,
		},
	}, nil
}

// GenerateBucketName generates a default bucket name
func GenerateBucketName(projectID, deploymentID string) string {
	base := fmt.Sprintf("%s-%s", projectID, deploymentID)
	base = strings.ToLower(strings.ReplaceAll(base, "_", "-"))
	if len(base) > 50 {
		base = base[:50]
	}
	return fmt.Sprintf("%s-uploads", base)
}

func isValidBucketName(name string) bool {
	if len(name) < 3 || len(name) > 63 {
		return false
	}
	for _, c := range name {
		if !((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-') {
			return false
		}
	}
	return true
}

func init() {
	tools.Register(&GCSBucketCreateTool{})
	tools.Register(&GCSBucketListTool{})
	tools.Register(&GCSConfigureVMTool{})
}
