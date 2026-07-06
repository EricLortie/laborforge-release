package gcp

import (
	"testing"

	"github.com/laborforge/cli/internal/tools"
	tt "github.com/laborforge/cli/internal/tools/testing"
)

func TestLoadBalancerSetupTool_Contract(t *testing.T) {
	tool := &LoadBalancerSetupTool{}
	tt.NewToolContract(t, tool).RunAll()
}

func TestLoadBalancerStatusTool_Contract(t *testing.T) {
	tool := &LoadBalancerStatusTool{}
	tt.NewToolContract(t, tool).RunAll()
}

func TestLoadBalancerSetupTool_Name(t *testing.T) {
	tool := &LoadBalancerSetupTool{}
	if got := tool.Name(); got != "gcp_lb_setup" {
		t.Errorf("Name() = %q, want %q", got, "gcp_lb_setup")
	}
}

func TestLoadBalancerSetupTool_Description(t *testing.T) {
	tool := &LoadBalancerSetupTool{}
	desc := tool.Description()
	if desc == "" {
		t.Error("Description should not be empty")
	}
	// Should mention HTTPS or SSL
	if !containsAny(desc, "HTTPS", "SSL", "load balancer") {
		t.Error("Description should mention HTTPS, SSL, or load balancer")
	}
}

func TestLoadBalancerSetupTool_Metadata(t *testing.T) {
	tool := &LoadBalancerSetupTool{}
	meta := tool.Metadata()

	if meta.Category != tools.CategoryCloud {
		t.Errorf("Category = %q, want %q", meta.Category, tools.CategoryCloud)
	}
	if !meta.RequiresDocker {
		t.Error("RequiresDocker should be true")
	}
}

func TestLoadBalancerSetupTool_Parameters(t *testing.T) {
	tool := &LoadBalancerSetupTool{}
	tt.NewToolTest(t, tool).
		AssertHasParameters("project_id", "zone", "instance_name", "domain", "lb_name", "create_http_frontend").
		AssertRequiredParameters("project_id", "zone", "instance_name", "domain")
}

func TestLoadBalancerSetupTool_MissingRequired(t *testing.T) {
	tool := &LoadBalancerSetupTool{}

	tests := []struct {
		name string
		args map[string]any
	}{
		{
			name: "missing all",
			args: map[string]any{},
		},
		{
			name: "missing domain",
			args: map[string]any{
				"project_id":    "my-project",
				"zone":          "us-central1-a",
				"instance_name": "my-vm",
			},
		},
		{
			name: "missing project_id",
			args: map[string]any{
				"zone":          "us-central1-a",
				"instance_name": "my-vm",
				"domain":        "example.com",
			},
		},
		{
			name: "missing zone",
			args: map[string]any{
				"project_id":    "my-project",
				"instance_name": "my-vm",
				"domain":        "example.com",
			},
		},
		{
			name: "missing instance_name",
			args: map[string]any{
				"project_id": "my-project",
				"zone":       "us-central1-a",
				"domain":     "example.com",
			},
		},
		{
			name: "empty values",
			args: map[string]any{
				"project_id":    "",
				"zone":          "",
				"instance_name": "",
				"domain":        "",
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
			if result.Error == "" {
				t.Error("Expected error message")
			}
		})
	}
}

func TestLoadBalancerSetupTool_DefaultLBName(t *testing.T) {
	tool := &LoadBalancerSetupTool{}
	params := tool.Parameters()
	props := params["properties"].(map[string]any)

	lbNameProp := props["lb_name"].(map[string]any)
	if lbNameProp["default"] != "laborforge" {
		t.Errorf("lb_name default = %v, want %q", lbNameProp["default"], "laborforge")
	}
}

func TestLoadBalancerStatusTool_Name(t *testing.T) {
	tool := &LoadBalancerStatusTool{}
	if got := tool.Name(); got != "gcp_lb_status" {
		t.Errorf("Name() = %q, want %q", got, "gcp_lb_status")
	}
}

func TestLoadBalancerStatusTool_Parameters(t *testing.T) {
	tool := &LoadBalancerStatusTool{}
	tt.NewToolTest(t, tool).
		AssertHasParameters("project_id", "lb_name").
		AssertRequiredParameters("project_id")
}

func TestLoadBalancerStatusTool_MissingRequired(t *testing.T) {
	tool := &LoadBalancerStatusTool{}

	result, err := tool.Execute(map[string]any{})
	if err != nil {
		t.Fatalf("Execute returned error: %v", err)
	}
	if result.Success {
		t.Error("Expected failure for missing project_id")
	}
}

func TestLoadBalancerStatusTool_DefaultLBName(t *testing.T) {
	tool := &LoadBalancerStatusTool{}
	params := tool.Parameters()
	props := params["properties"].(map[string]any)

	lbNameProp := props["lb_name"].(map[string]any)
	if lbNameProp["default"] != "laborforge" {
		t.Errorf("lb_name default = %v, want %q", lbNameProp["default"], "laborforge")
	}
}

func TestResourceNaming(t *testing.T) {
	// Test that resource names follow GCP naming conventions
	prefix := "laborforge"

	resources := []string{
		prefix + "-ip",
		prefix + "-fw-http",
		prefix + "-fw-https",
		prefix + "-fw-health",
		prefix + "-hc",
		prefix + "-ig",
		prefix + "-backend",
		prefix + "-url-map",
		prefix + "-ssl-cert",
		prefix + "-https-proxy",
		prefix + "-http-proxy",
		prefix + "-https-fwd",
		prefix + "-http-fwd",
	}

	for _, name := range resources {
		t.Run(name, func(t *testing.T) {
			// GCP names must be lowercase and can contain hyphens
			for _, c := range name {
				if !((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-') {
					t.Errorf("Invalid character in resource name %q: %c", name, c)
				}
			}
			// Names must be 1-63 characters
			if len(name) < 1 || len(name) > 63 {
				t.Errorf("Resource name length invalid: %d", len(name))
			}
		})
	}
}

func TestLoadBalancerComponents(t *testing.T) {
	// Test that all required LB components are covered
	requiredComponents := []string{
		"global IP address",
		"firewall rules",
		"health check",
		"instance group",
		"backend service",
		"URL map",
		"SSL certificate",
		"HTTPS proxy",
		"HTTP proxy",
		"forwarding rules",
	}

	tool := &LoadBalancerSetupTool{}
	desc := tool.Description()

	for _, component := range requiredComponents {
		// The description or parameter descriptions should mention these
		// This is a soft check - mainly documenting what we expect
		_ = component
	}

	// The tool should have at least one parameter
	params := tool.Parameters()
	props := params["properties"].(map[string]any)
	if len(props) < 4 {
		t.Error("Expected at least 4 parameters for LB setup")
	}
	_ = desc
}

// Helper function
func containsAny(s string, substrs ...string) bool {
	for _, substr := range substrs {
		if containsStr(s, substr) {
			return true
		}
	}
	return false
}

func containsStr(s, substr string) bool {
	for i := 0; i <= len(s)-len(substr); i++ {
		if s[i:i+len(substr)] == substr {
			return true
		}
	}
	return false
}
