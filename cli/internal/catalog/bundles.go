package catalog

import (
	_ "embed"
	"encoding/json"
)

// Bundle represents an installation bundle
type Bundle struct {
	Name        string   `json:"name"`
	Description string   `json:"description"`
	Services    []string `json:"services"`
	Features    []string `json:"features"`
	Resources   struct {
		MinRAM  string `json:"min_ram"`
		MinDisk string `json:"min_disk"`
		MinCPU  int    `json:"min_cpu"`
	} `json:"resources"`
}

// Bundles holds all available bundles
var Bundles = map[string]Bundle{
	"minimal": {
		Name:        "minimal",
		Description: "Basic LaborForge with essential services only",
		Services:    []string{"api", "postgres", "redis"},
		Features: []string{
			"REST API",
			"Basic agent execution",
			"PostgreSQL database",
			"Redis cache",
		},
		Resources: struct {
			MinRAM  string `json:"min_ram"`
			MinDisk string `json:"min_disk"`
			MinCPU  int    `json:"min_cpu"`
		}{
			MinRAM:  "2GB",
			MinDisk: "10GB",
			MinCPU:  2,
		},
	},
	"standard": {
		Name:        "standard",
		Description: "Full LaborForge with web UI and background workers",
		Services:    []string{"api", "frontend", "worker", "postgres", "redis", "chroma"},
		Features: []string{
			"REST API",
			"React Web UI",
			"Background workers (Celery)",
			"Vector database (ChromaDB)",
			"Full agent execution",
			"Memory system",
			"Document processing",
		},
		Resources: struct {
			MinRAM  string `json:"min_ram"`
			MinDisk string `json:"min_disk"`
			MinCPU  int    `json:"min_cpu"`
		}{
			MinRAM:  "4GB",
			MinDisk: "20GB",
			MinCPU:  4,
		},
	},
	"full": {
		Name:        "full",
		Description: "Complete LaborForge with MCP gateway and all features",
		Services:    []string{"api", "frontend", "worker", "worker-low", "celery-beat", "mcp-gateway", "postgres", "redis", "chroma"},
		Features: []string{
			"Everything in Standard",
			"MCP Gateway (Node.js)",
			"Multiple worker queues",
			"Scheduled tasks (Celery Beat)",
			"Full MCP tool integration",
			"Advanced workflows",
		},
		Resources: struct {
			MinRAM  string `json:"min_ram"`
			MinDisk string `json:"min_disk"`
			MinCPU  int    `json:"min_cpu"`
		}{
			MinRAM:  "8GB",
			MinDisk: "40GB",
			MinCPU:  4,
		},
	},
}

// GetBundle returns a bundle by name
func GetBundle(name string) (Bundle, bool) {
	bundle, ok := Bundles[name]
	return bundle, ok
}

// ListBundles returns all bundle names
func ListBundles() []string {
	names := make([]string, 0, len(Bundles))
	for name := range Bundles {
		names = append(names, name)
	}
	return names
}

// GetBundleJSON returns bundle info as JSON
func GetBundleJSON(name string) (string, error) {
	bundle, ok := GetBundle(name)
	if !ok {
		return "", nil
	}
	data, err := json.MarshalIndent(bundle, "", "  ")
	if err != nil {
		return "", err
	}
	return string(data), nil
}
