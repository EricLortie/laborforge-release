package gcp

import (
	"strings"
	"testing"

	"github.com/laborforge/cli/internal/tools"
	tt "github.com/laborforge/cli/internal/tools/testing"
)

func TestVMDeployTool_Contract(t *testing.T) {
	tool := &VMDeployTool{}
	tt.NewToolContract(t, tool).RunAll()
}

func TestVMListMachineTypesTool_Contract(t *testing.T) {
	tool := &VMListMachineTypesTool{}
	tt.NewToolContract(t, tool).RunAll()
}

func TestVMDeployTool_Name(t *testing.T) {
	tool := &VMDeployTool{}
	if got := tool.Name(); got != "gcp_vm_deploy" {
		t.Errorf("Name() = %q, want %q", got, "gcp_vm_deploy")
	}
}

func TestVMDeployTool_Description(t *testing.T) {
	tool := &VMDeployTool{}
	desc := tool.Description()
	if desc == "" {
		t.Error("Description should not be empty")
	}
	if len(desc) < 20 {
		t.Error("Description should be meaningful")
	}
}

func TestVMDeployTool_Metadata(t *testing.T) {
	tool := &VMDeployTool{}
	meta := tool.Metadata()

	if meta.Category != tools.CategoryCloud {
		t.Errorf("Category = %q, want %q", meta.Category, tools.CategoryCloud)
	}
	if !meta.RequiresDocker {
		t.Error("RequiresDocker should be true")
	}
}

func TestVMDeployTool_Parameters(t *testing.T) {
	tool := &VMDeployTool{}
	tt.NewToolTest(t, tool).
		AssertHasParameters("project_id", "zone", "instance_name", "machine_type", "network_tag", "run_update", "run_migrations", "run_seed",
							"seed_ecosystem_slugs", "seed_profile", "seeding_strategy", "compose_profiles").
		AssertRequiredParameters("project_id") // zone now defaults to the Canadian region
}

// TestBuildComposeProfilesEnvCmd pins the remote .env merge: strip any prior
// COMPOSE_PROFILES line, then append the shell-quoted value in the docker dir.
func TestBuildComposeProfilesEnvCmd(t *testing.T) {
	cmd := buildComposeProfilesEnvCmd("voice,ops_ui")
	if !strings.Contains(cmd, "grep -v '^COMPOSE_PROFILES=' .env") {
		t.Errorf("should strip the existing COMPOSE_PROFILES line: %s", cmd)
	}
	if !strings.Contains(cmd, "'voice,ops_ui'") {
		t.Errorf("value should be shell-quoted: %s", cmd)
	}
	if !strings.Contains(cmd, "cd /opt/laborforge/docker") {
		t.Errorf("should operate in the VM docker dir: %s", cmd)
	}
}

func TestVMDeployTool_MissingRequired(t *testing.T) {
	tool := &VMDeployTool{}

	// NOTE: zone cases are intentionally absent — zone now defaults to the
	// Canadian region (northamerica-northeast2-a), and getStringArg resolves
	// even an explicitly-empty zone to that default. Any case with a valid
	// project_id would therefore pass validation and proceed into REAL gcloud
	// calls, which unit tests must never do.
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
			args: map[string]any{"zone": "us-central1-a"},
		},
		{
			name: "empty project_id",
			args: map[string]any{"project_id": "", "zone": "us-central1-a"},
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

func TestVMDeployTool_DefaultValues(t *testing.T) {
	// Test that defaults are applied correctly
	tool := &VMDeployTool{}
	params := tool.Parameters()
	props := params["properties"].(map[string]any)

	// Check instance_name default — matches the ACTUAL prod VM name; the old
	// "laborforge-prod" default made a bare deploy create a second VM.
	instanceProp := props["instance_name"].(map[string]any)
	if instanceProp["default"] != "laborforge" {
		t.Errorf("instance_name default = %v, want %q", instanceProp["default"], "laborforge")
	}

	// Check zone default — Canadian region per the data-residency objective.
	zoneProp := props["zone"].(map[string]any)
	if zoneProp["default"] != "northamerica-northeast2-a" {
		t.Errorf("zone default = %v, want %q", zoneProp["default"], "northamerica-northeast2-a")
	}

	// Check machine_type default — 32GB class; the stack's working set (~16GB)
	// does not fit e2-standard-4.
	machineTypeProp := props["machine_type"].(map[string]any)
	if machineTypeProp["default"] != "e2-standard-8" {
		t.Errorf("machine_type default = %v, want %q", machineTypeProp["default"], "e2-standard-8")
	}

	// Check run_update default — the code-sync/build step is on by default.
	updateProp := props["run_update"].(map[string]any)
	if updateProp["default"] != true {
		t.Errorf("run_update default = %v, want true", updateProp["default"])
	}

	// Check run_migrations default
	migrationsProp := props["run_migrations"].(map[string]any)
	if migrationsProp["default"] != true {
		t.Errorf("run_migrations default = %v, want true", migrationsProp["default"])
	}

	// Check run_seed default
	seedProp := props["run_seed"].(map[string]any)
	if seedProp["default"] != false {
		t.Errorf("run_seed default = %v, want false", seedProp["default"])
	}
}

func TestVMListMachineTypesTool_Name(t *testing.T) {
	tool := &VMListMachineTypesTool{}
	if got := tool.Name(); got != "gcp_machine_types" {
		t.Errorf("Name() = %q, want %q", got, "gcp_machine_types")
	}
}

func TestVMListMachineTypesTool_Parameters(t *testing.T) {
	tool := &VMListMachineTypesTool{}
	tt.NewToolTest(t, tool).
		AssertHasParameters("project_id", "zone").
		AssertRequiredParameters("project_id", "zone")
}

func TestVMListMachineTypesTool_MissingRequired(t *testing.T) {
	tool := &VMListMachineTypesTool{}

	tests := []struct {
		name string
		args map[string]any
	}{
		{
			name: "missing both",
			args: map[string]any{},
		},
		{
			name: "missing zone",
			args: map[string]any{"project_id": "my-project"},
		},
		{
			name: "missing project_id",
			args: map[string]any{"zone": "us-central1-a"},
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

func TestZoneToRegion(t *testing.T) {
	tests := []struct {
		zone   string
		region string
	}{
		{"us-central1-a", "us-central1"},
		{"us-central1-b", "us-central1"},
		{"us-east1-b", "us-east1"},
		{"europe-west1-c", "europe-west1"},
		{"asia-northeast1-a", "asia-northeast1"},
		{"invalid", "invalid"},
		{"", ""},
	}

	for _, tc := range tests {
		t.Run(tc.zone, func(t *testing.T) {
			got := ZoneToRegion(tc.zone)
			if got != tc.region {
				t.Errorf("ZoneToRegion(%q) = %q, want %q", tc.zone, got, tc.region)
			}
		})
	}
}

func TestTryDetectPublicIP(t *testing.T) {
	tt.SkipIfNoNetwork(t)

	// This test requires network access
	ip := TryDetectPublicIP()

	// Should return empty string or a valid IP
	if ip != "" {
		// Basic validation - should look like an IP
		parts := 0
		for _, c := range ip {
			if c == '.' {
				parts++
			}
		}
		if parts != 3 {
			t.Errorf("TryDetectPublicIP() returned invalid IP: %q", ip)
		}
	}
}

func TestDefaultGCloudConfigDir(t *testing.T) {
	// This test checks the function works without panicking
	// The actual result depends on the system
	_, err := DefaultGCloudConfigDir()

	// Either we find a config dir or we get an error
	// Both are valid outcomes depending on the system
	_ = err
}

func TestCommandResult(t *testing.T) {
	tests := []struct {
		name     string
		result   CommandResult
		isOK     bool
		hasError bool
	}{
		{
			name:     "success",
			result:   CommandResult{ExitCode: 0, Success: true, Stdout: "output"},
			isOK:     true,
			hasError: false,
		},
		{
			name:     "failure",
			result:   CommandResult{ExitCode: 1, Success: false, Stderr: "error"},
			isOK:     false,
			hasError: true,
		},
		{
			name:     "exit code mismatch",
			result:   CommandResult{ExitCode: 0, Success: false},
			isOK:     false,
			hasError: false,
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			if tc.result.Success != tc.isOK {
				t.Errorf("Success = %v, want %v", tc.result.Success, tc.isOK)
			}
			if (tc.result.Stderr != "") != tc.hasError {
				t.Errorf("HasError = %v, want %v", tc.result.Stderr != "", tc.hasError)
			}
		})
	}
}
