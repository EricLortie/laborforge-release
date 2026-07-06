package catalog

import (
	"testing"
)

func TestGetBundle(t *testing.T) {
	tests := []struct {
		name     string
		expected bool
	}{
		{"minimal", true},
		{"standard", true},
		{"full", true},
		{"nonexistent", false},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			bundle, ok := GetBundle(tt.name)
			if ok != tt.expected {
				t.Errorf("GetBundle(%q) returned ok=%v, want %v", tt.name, ok, tt.expected)
			}
			if ok && bundle.Name != tt.name {
				t.Errorf("GetBundle(%q).Name = %q, want %q", tt.name, bundle.Name, tt.name)
			}
		})
	}
}

func TestListBundles(t *testing.T) {
	bundles := ListBundles()
	if len(bundles) != 3 {
		t.Errorf("ListBundles() returned %d bundles, want 3", len(bundles))
	}
}

func TestGetBundleJSON(t *testing.T) {
	json, err := GetBundleJSON("standard")
	if err != nil {
		t.Fatalf("GetBundleJSON failed: %v", err)
	}
	if json == "" {
		t.Error("GetBundleJSON returned empty string")
	}
}

func TestBundleServices(t *testing.T) {
	minimal, _ := GetBundle("minimal")
	standard, _ := GetBundle("standard")
	full, _ := GetBundle("full")

	if len(minimal.Services) >= len(standard.Services) {
		t.Error("minimal should have fewer services than standard")
	}
	if len(standard.Services) >= len(full.Services) {
		t.Error("standard should have fewer services than full")
	}
}
