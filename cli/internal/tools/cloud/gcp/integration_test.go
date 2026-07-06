package gcp

import (
	"os"
	"testing"

	"github.com/laborforge/cli/internal/tools"
	tt "github.com/laborforge/cli/internal/tools/testing"
)

// TestAllGCPToolsRegistered verifies all GCP tools are registered
func TestAllGCPToolsRegistered(t *testing.T) {
	// Get tools from the global registry
	registry := tools.Global()

	expectedTools := []string{
		"gcp_vm_deploy",
		"gcp_machine_types",
		"gcp_lb_setup",
		"gcp_lb_status",
		"gcs_bucket_create",
		"gcs_bucket_list",
		"gcs_configure_vm",
	}

	for _, name := range expectedTools {
		t.Run(name, func(t *testing.T) {
			tool, ok := registry.Get(name)
			if !ok {
				t.Errorf("Tool %s not registered", name)
				return
			}
			if tool.Name() != name {
				t.Errorf("Tool name mismatch: got %s, want %s", tool.Name(), name)
			}
		})
	}
}

// TestAllGCPToolsHaveCloudCategory verifies all GCP tools have the Cloud category
func TestAllGCPToolsHaveCloudCategory(t *testing.T) {
	registry := tools.Global()
	cloudTools := registry.ListByCategory(tools.CategoryCloud)

	gcpTools := []string{
		"gcp_vm_deploy",
		"gcp_machine_types",
		"gcp_lb_setup",
		"gcp_lb_status",
		"gcs_bucket_create",
		"gcs_bucket_list",
		"gcs_configure_vm",
	}

	toolSet := make(map[string]bool)
	for _, name := range cloudTools {
		toolSet[name] = true
	}

	for _, name := range gcpTools {
		if !toolSet[name] {
			t.Errorf("Tool %s should be in Cloud category", name)
		}
	}
}

// TestAllGCPToolsRequireDocker verifies all GCP tools require Docker
func TestAllGCPToolsRequireDocker(t *testing.T) {
	registry := tools.Global()

	gcpTools := []string{
		"gcp_vm_deploy",
		"gcp_machine_types",
		"gcp_lb_setup",
		"gcp_lb_status",
		"gcs_bucket_create",
		"gcs_bucket_list",
		"gcs_configure_vm",
	}

	for _, name := range gcpTools {
		t.Run(name, func(t *testing.T) {
			meta, ok := registry.GetMetadata(name)
			if !ok {
				t.Skipf("No metadata for %s", name)
				return
			}
			if !meta.RequiresDocker {
				t.Errorf("Tool %s should require Docker", name)
			}
		})
	}
}

// TestGCPToolContracts runs contract tests on all GCP tools
func TestGCPToolContracts(t *testing.T) {
	gcpTools := []tools.Tool{
		&VMDeployTool{},
		&VMListMachineTypesTool{},
		&LoadBalancerSetupTool{},
		&LoadBalancerStatusTool{},
		&GCSBucketCreateTool{},
		&GCSBucketListTool{},
		&GCSConfigureVMTool{},
	}

	for _, tool := range gcpTools {
		t.Run(tool.Name(), func(t *testing.T) {
			tt.NewToolContract(t, tool).RunAll()
		})
	}
}

// Integration tests that require GCloud credentials
// These are skipped by default and run with: go test -tags=integration

func TestIntegration_VMDeploy(t *testing.T) {
	tt.SkipIfNoGCloud(t)
	tt.SkipIfNoDocker(t)

	if os.Getenv("GCP_TEST_PROJECT") == "" {
		t.Skip("Set GCP_TEST_PROJECT to run integration tests")
	}

	// This test would actually deploy a VM - only run in CI with proper credentials
	t.Skip("Full integration test - run manually with proper setup")
}

func TestIntegration_BucketOperations(t *testing.T) {
	tt.SkipIfNoGCloud(t)
	tt.SkipIfNoDocker(t)

	if os.Getenv("GCP_TEST_PROJECT") == "" {
		t.Skip("Set GCP_TEST_PROJECT to run integration tests")
	}

	// This test would actually create/list buckets
	t.Skip("Full integration test - run manually with proper setup")
}

func TestIntegration_LoadBalancer(t *testing.T) {
	tt.SkipIfNoGCloud(t)
	tt.SkipIfNoDocker(t)

	if os.Getenv("GCP_TEST_PROJECT") == "" {
		t.Skip("Set GCP_TEST_PROJECT to run integration tests")
	}

	// This test would actually set up a load balancer
	t.Skip("Full integration test - run manually with proper setup")
}

// Benchmark tests

func BenchmarkToolRegistration(b *testing.B) {
	for i := 0; i < b.N; i++ {
		registry := tools.NewRegistry()
		registry.Register(&VMDeployTool{})
		registry.Register(&VMListMachineTypesTool{})
		registry.Register(&LoadBalancerSetupTool{})
		registry.Register(&LoadBalancerStatusTool{})
		registry.Register(&GCSBucketCreateTool{})
		registry.Register(&GCSBucketListTool{})
		registry.Register(&GCSConfigureVMTool{})
	}
}

func BenchmarkToolLookup(b *testing.B) {
	registry := tools.NewRegistry()
	registry.Register(&VMDeployTool{})
	registry.Register(&VMListMachineTypesTool{})
	registry.Register(&LoadBalancerSetupTool{})
	registry.Register(&LoadBalancerStatusTool{})
	registry.Register(&GCSBucketCreateTool{})
	registry.Register(&GCSBucketListTool{})
	registry.Register(&GCSConfigureVMTool{})

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		registry.Get("gcs_bucket_create")
	}
}

func BenchmarkGetDefinitions(b *testing.B) {
	registry := tools.NewRegistry()
	registry.Register(&VMDeployTool{})
	registry.Register(&VMListMachineTypesTool{})
	registry.Register(&LoadBalancerSetupTool{})
	registry.Register(&LoadBalancerStatusTool{})
	registry.Register(&GCSBucketCreateTool{})
	registry.Register(&GCSBucketListTool{})
	registry.Register(&GCSConfigureVMTool{})

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		registry.GetDefinitions()
	}
}
