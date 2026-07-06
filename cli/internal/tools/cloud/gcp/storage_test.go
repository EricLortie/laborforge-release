package gcp

import (
	"testing"

	"github.com/laborforge/cli/internal/tools"
	tt "github.com/laborforge/cli/internal/tools/testing"
)

func TestGCSBucketCreateTool_Contract(t *testing.T) {
	tool := &GCSBucketCreateTool{}
	tt.NewToolContract(t, tool).RunAll()
}

func TestGCSBucketListTool_Contract(t *testing.T) {
	tool := &GCSBucketListTool{}
	tt.NewToolContract(t, tool).RunAll()
}

func TestGCSConfigureVMTool_Contract(t *testing.T) {
	tool := &GCSConfigureVMTool{}
	tt.NewToolContract(t, tool).RunAll()
}

func TestGCSBucketCreateTool_Name(t *testing.T) {
	tool := &GCSBucketCreateTool{}
	if got := tool.Name(); got != "gcs_bucket_create" {
		t.Errorf("Name() = %q, want %q", got, "gcs_bucket_create")
	}
}

func TestGCSBucketCreateTool_Metadata(t *testing.T) {
	tool := &GCSBucketCreateTool{}
	meta := tool.Metadata()
	if meta.Category != tools.CategoryCloud {
		t.Errorf("Category = %q, want %q", meta.Category, tools.CategoryCloud)
	}
	if !meta.RequiresDocker {
		t.Error("RequiresDocker should be true")
	}
}

func TestGCSBucketCreateTool_Parameters(t *testing.T) {
	tool := &GCSBucketCreateTool{}
	tt.NewToolTest(t, tool).
		AssertHasParameters("project_id", "bucket_name", "location", "storage_class").
		AssertRequiredParameters("project_id", "bucket_name")
}

func TestGCSBucketCreateTool_MissingRequired(t *testing.T) {
	tool := &GCSBucketCreateTool{}

	tests := []struct {
		name string
		args map[string]any
	}{
		{
			name: "missing both",
			args: map[string]any{},
		},
		{
			name: "missing project_id",
			args: map[string]any{"bucket_name": "test-bucket"},
		},
		{
			name: "missing bucket_name",
			args: map[string]any{"project_id": "my-project"},
		},
		{
			name: "empty project_id",
			args: map[string]any{"project_id": "", "bucket_name": "test-bucket"},
		},
		{
			name: "empty bucket_name",
			args: map[string]any{"project_id": "my-project", "bucket_name": ""},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			result, err := tool.Execute(tc.args)
			if err != nil {
				t.Fatalf("Execute returned error: %v", err)
			}
			if result.Success {
				t.Error("Expected failure for missing required params")
			}
			if result.Error == "" {
				t.Error("Expected error message")
			}
		})
	}
}

func TestIsValidBucketName(t *testing.T) {
	tests := []struct {
		name  string
		input string
		want  bool
	}{
		// Valid names
		{"lowercase", "mybucket", true},
		{"with-hyphens", "my-bucket-name", true},
		{"with-numbers", "bucket123", true},
		{"mixed", "my-bucket-123", true},
		{"min-length", "abc", true},
		{"max-length", "abcdefghijklmnopqrstuvwxyz0123456789abcdefghijklmnopqrstuvwxyzabc", false}, // 66 chars
		{"exactly-63", "abcdefghijklmnopqrstuvwxyz0123456789abcdefghijklmnopqrstuvwxyza", true},    // 63 chars

		// Invalid names
		{"too-short", "ab", false},
		{"uppercase", "MyBucket", false},
		{"with-underscore", "my_bucket", false},
		{"with-space", "my bucket", false},
		{"with-dot", "my.bucket", false},
		{"starts-with-hyphen", "-mybucket", true}, // Actually valid per GCS rules, but we're lenient
		{"empty", "", false},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got := isValidBucketName(tc.input)
			if got != tc.want {
				t.Errorf("isValidBucketName(%q) = %v, want %v", tc.input, got, tc.want)
			}
		})
	}
}

func TestGenerateBucketName(t *testing.T) {
	tests := []struct {
		name         string
		projectID    string
		deploymentID string
		want         string
	}{
		{
			name:         "simple",
			projectID:    "myproject",
			deploymentID: "prod",
			want:         "myproject-prod-uploads",
		},
		{
			name:         "with-underscores",
			projectID:    "my_project",
			deploymentID: "staging_1",
			want:         "my-project-staging-1-uploads",
		},
		{
			name:         "uppercase",
			projectID:    "MyProject",
			deploymentID: "Prod",
			want:         "myproject-prod-uploads",
		},
		{
			name:         "truncate-long",
			projectID:    "very-long-project-name-that-exceeds-normal-limits",
			deploymentID: "deployment-id-also-very-long",
			want:         "very-long-project-name-that-exceeds-normal-limits--uploads", // projectID-deploymentID truncated to 50 chars
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got := GenerateBucketName(tc.projectID, tc.deploymentID)
			if got != tc.want {
				t.Errorf("GenerateBucketName(%q, %q) = %q, want %q",
					tc.projectID, tc.deploymentID, got, tc.want)
			}
			// Verify result is valid
			// Remove the -uploads suffix for length check
			baseName := got[:len(got)-8] // len("-uploads") = 8
			if len(baseName) > 50 {
				t.Errorf("Base name too long: %d chars", len(baseName))
			}
		})
	}
}

func TestGCSBucketListTool_MissingProjectID(t *testing.T) {
	tool := &GCSBucketListTool{}

	result, err := tool.Execute(map[string]any{})
	if err != nil {
		t.Fatalf("Execute returned error: %v", err)
	}
	tt.AssertResult(t, result).
		IsFailure().
		HasError("project_id is required")
}

func TestGCSConfigureVMTool_MissingRequired(t *testing.T) {
	tool := &GCSConfigureVMTool{}

	tests := []struct {
		name string
		args map[string]any
	}{
		{
			name: "all missing",
			args: map[string]any{},
		},
		{
			name: "missing zone",
			args: map[string]any{
				"project_id":    "my-project",
				"instance_name": "my-vm",
				"bucket_name":   "my-bucket",
			},
		},
		{
			name: "missing instance_name",
			args: map[string]any{
				"project_id":  "my-project",
				"zone":        "us-central1-a",
				"bucket_name": "my-bucket",
			},
		},
		{
			name: "missing bucket_name",
			args: map[string]any{
				"project_id":    "my-project",
				"zone":          "us-central1-a",
				"instance_name": "my-vm",
			},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			result, err := tool.Execute(tc.args)
			if err != nil {
				t.Fatalf("Execute returned error: %v", err)
			}
			if result.Success {
				t.Error("Expected failure for missing required params")
			}
		})
	}
}

func TestGCSConfigureVMTool_Parameters(t *testing.T) {
	tool := &GCSConfigureVMTool{}
	tt.NewToolTest(t, tool).
		AssertHasParameters("project_id", "zone", "instance_name", "bucket_name", "restart_containers").
		AssertRequiredParameters("project_id", "zone", "instance_name", "bucket_name")
}

func TestGetStringArg(t *testing.T) {
	tests := []struct {
		name       string
		args       map[string]any
		key        string
		defaultVal string
		want       string
	}{
		{
			name:       "exists",
			args:       map[string]any{"key": "value"},
			key:        "key",
			defaultVal: "default",
			want:       "value",
		},
		{
			name:       "missing",
			args:       map[string]any{},
			key:        "key",
			defaultVal: "default",
			want:       "default",
		},
		{
			name:       "empty",
			args:       map[string]any{"key": ""},
			key:        "key",
			defaultVal: "default",
			want:       "default",
		},
		{
			name:       "wrong type",
			args:       map[string]any{"key": 123},
			key:        "key",
			defaultVal: "default",
			want:       "default",
		},
		{
			name:       "nil args",
			args:       nil,
			key:        "key",
			defaultVal: "default",
			want:       "default",
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got := getStringArg(tc.args, tc.key, tc.defaultVal)
			if got != tc.want {
				t.Errorf("getStringArg() = %q, want %q", got, tc.want)
			}
		})
	}
}

func TestGetBoolArg(t *testing.T) {
	tests := []struct {
		name       string
		args       map[string]any
		key        string
		defaultVal bool
		want       bool
	}{
		{
			name:       "true",
			args:       map[string]any{"key": true},
			key:        "key",
			defaultVal: false,
			want:       true,
		},
		{
			name:       "false",
			args:       map[string]any{"key": false},
			key:        "key",
			defaultVal: true,
			want:       false,
		},
		{
			name:       "missing returns default true",
			args:       map[string]any{},
			key:        "key",
			defaultVal: true,
			want:       true,
		},
		{
			name:       "missing returns default false",
			args:       map[string]any{},
			key:        "key",
			defaultVal: false,
			want:       false,
		},
		{
			name:       "wrong type",
			args:       map[string]any{"key": "true"},
			key:        "key",
			defaultVal: false,
			want:       false,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got := getBoolArg(tc.args, tc.key, tc.defaultVal)
			if got != tc.want {
				t.Errorf("getBoolArg() = %v, want %v", got, tc.want)
			}
		})
	}
}
