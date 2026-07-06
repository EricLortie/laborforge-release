package catalog

import (
	"fmt"
	"os"
	"path/filepath"

	"gopkg.in/yaml.v3"
)

// Index represents the main catalog index.yaml
type Index struct {
	CatalogVersion  string                   `yaml:"catalog_version"`
	FormatVersion   string                   `yaml:"format_version"`
	ComponentTypes  []string                 `yaml:"component_types"`
	Sources         Sources                  `yaml:"sources"`
	Ecosystems      map[string]Ecosystem     `yaml:"ecosystems"`
	AgentCategories map[string]AgentCategory `yaml:"agent_categories"`
	Integrations    map[string]Integration   `yaml:"integrations"`
	Bundles         map[string]BundleSpec    `yaml:"bundles"`
}

// Sources defines where actual data lives
type Sources struct {
	Packages     string `yaml:"packages"`
	Integrations string `yaml:"integrations"`
}

// Ecosystem represents an ecosystem definition in the catalog
type Ecosystem struct {
	DisplayName string   `yaml:"display_name"`
	Description string   `yaml:"description"`
	Category    string   `yaml:"category"`
	Required    bool     `yaml:"required"`
	Path        string   `yaml:"path"`
	Source      string   `yaml:"source"`
	AgentsCount int      `yaml:"agents_count"`
	Features    []string `yaml:"features"`
}

// AgentCategory groups agents by purpose
type AgentCategory struct {
	DisplayName string   `yaml:"display_name"`
	Description string   `yaml:"description"`
	Agents      []string `yaml:"agents"`
}

// Integration represents an external service integration
type Integration struct {
	DisplayName       string   `yaml:"display_name"`
	Description       string   `yaml:"description"`
	Path              string   `yaml:"path"`
	Source            string   `yaml:"source"`
	RequiresContainer bool     `yaml:"requires_container"`
	RequiresAPIKey    bool     `yaml:"requires_api_key"`
	Features          []string `yaml:"features"`
}

// BundleSpec represents a pre-configured installation bundle
type BundleSpec struct {
	DisplayName    string   `yaml:"display_name"`
	Description    string   `yaml:"description"`
	Ecosystems     []string `yaml:"ecosystems"`
	Integrations   []string `yaml:"integrations"`
	RecommendedFor []string `yaml:"recommended_for"`
	Default        bool     `yaml:"default"`
	MergeStrategy  string   `yaml:"merge_strategy,omitempty"`
}

// Manifest represents an individual component manifest
type Manifest struct {
	Name          string               `yaml:"name"`
	DisplayName   string               `yaml:"display_name"`
	Description   string               `yaml:"description"`
	Version       string               `yaml:"version"`
	Dependencies  []string             `yaml:"dependencies,omitempty"`
	Configuration map[string]any       `yaml:"configuration,omitempty"`
	Features      []string             `yaml:"features,omitempty"`
	Resources     ResourceRequirements `yaml:"resources,omitempty"`
}

// ResourceRequirements defines minimum resource needs
type ResourceRequirements struct {
	MinRAM      string `yaml:"min_ram"`
	MinDisk     string `yaml:"min_disk"`
	MinCPU      int    `yaml:"min_cpu"`
	GPURequired bool   `yaml:"gpu_required"`
}

// Loader handles loading catalog data from YAML files
type Loader struct {
	catalogPath string
	index       *Index
}

// NewLoader creates a new catalog loader
func NewLoader(catalogPath string) *Loader {
	return &Loader{
		catalogPath: catalogPath,
	}
}

// DefaultLoader creates a loader with the default catalog path
func DefaultLoader() *Loader {
	// Look for catalog in common locations
	paths := []string{
		"imports/catalog",
		"../imports/catalog",
		"../../imports/catalog",
	}

	for _, p := range paths {
		if _, err := os.Stat(filepath.Join(p, "index.yaml")); err == nil {
			absPath, _ := filepath.Abs(p)
			return NewLoader(absPath)
		}
	}

	// Fallback to relative path
	return NewLoader("imports/catalog")
}

// Load reads and parses the catalog index
func (l *Loader) Load() (*Index, error) {
	if l.index != nil {
		return l.index, nil
	}

	indexPath := filepath.Join(l.catalogPath, "index.yaml")
	data, err := os.ReadFile(indexPath)
	if err != nil {
		return nil, fmt.Errorf("failed to read catalog index: %w", err)
	}

	var index Index
	if err := yaml.Unmarshal(data, &index); err != nil {
		return nil, fmt.Errorf("failed to parse catalog index: %w", err)
	}

	l.index = &index
	return l.index, nil
}

// GetBundle returns a bundle by name
func (l *Loader) GetBundle(name string) (*BundleSpec, error) {
	index, err := l.Load()
	if err != nil {
		return nil, err
	}

	bundle, ok := index.Bundles[name]
	if !ok {
		return nil, fmt.Errorf("bundle not found: %s", name)
	}

	return &bundle, nil
}

// GetEcosystem returns an ecosystem by name
func (l *Loader) GetEcosystem(name string) (*Ecosystem, error) {
	index, err := l.Load()
	if err != nil {
		return nil, err
	}

	eco, ok := index.Ecosystems[name]
	if !ok {
		return nil, fmt.Errorf("ecosystem not found: %s", name)
	}

	return &eco, nil
}

// GetIntegration returns an integration by name
func (l *Loader) GetIntegration(name string) (*Integration, error) {
	index, err := l.Load()
	if err != nil {
		return nil, err
	}

	integration, ok := index.Integrations[name]
	if !ok {
		return nil, fmt.Errorf("integration not found: %s", name)
	}

	return &integration, nil
}

// ListBundles returns all bundle names
func (l *Loader) ListBundles() ([]string, error) {
	index, err := l.Load()
	if err != nil {
		return nil, err
	}

	names := make([]string, 0, len(index.Bundles))
	for name := range index.Bundles {
		names = append(names, name)
	}
	return names, nil
}

// ListEcosystems returns all ecosystem names
func (l *Loader) ListEcosystems() ([]string, error) {
	index, err := l.Load()
	if err != nil {
		return nil, err
	}

	names := make([]string, 0, len(index.Ecosystems))
	for name := range index.Ecosystems {
		names = append(names, name)
	}
	return names, nil
}

// ListIntegrations returns all integration names
func (l *Loader) ListIntegrations() ([]string, error) {
	index, err := l.Load()
	if err != nil {
		return nil, err
	}

	names := make([]string, 0, len(index.Integrations))
	for name := range index.Integrations {
		names = append(names, name)
	}
	return names, nil
}

// GetDefaultBundle returns the default bundle
func (l *Loader) GetDefaultBundle() (*BundleSpec, string, error) {
	index, err := l.Load()
	if err != nil {
		return nil, "", err
	}

	for name, bundle := range index.Bundles {
		if bundle.Default {
			return &bundle, name, nil
		}
	}

	// Fallback to standard if no default
	if bundle, ok := index.Bundles["standard"]; ok {
		return &bundle, "standard", nil
	}

	return nil, "", fmt.Errorf("no default bundle found")
}

// LoadManifest loads a specific manifest file
func (l *Loader) LoadManifest(manifestPath string) (*Manifest, error) {
	fullPath := filepath.Join(l.catalogPath, manifestPath)
	data, err := os.ReadFile(fullPath)
	if err != nil {
		return nil, fmt.Errorf("failed to read manifest: %w", err)
	}

	var manifest Manifest
	if err := yaml.Unmarshal(data, &manifest); err != nil {
		return nil, fmt.Errorf("failed to parse manifest: %w", err)
	}

	return &manifest, nil
}

// GetBundleDetails returns full details for a bundle including resolved ecosystems
func (l *Loader) GetBundleDetails(name string) (*BundleDetails, error) {
	bundle, err := l.GetBundle(name)
	if err != nil {
		return nil, err
	}

	details := &BundleDetails{
		Name:           name,
		DisplayName:    bundle.DisplayName,
		Description:    bundle.Description,
		RecommendedFor: bundle.RecommendedFor,
		Default:        bundle.Default,
		Ecosystems:     make([]Ecosystem, 0, len(bundle.Ecosystems)),
		Integrations:   make([]Integration, 0, len(bundle.Integrations)),
	}

	// Resolve ecosystems
	for _, ecoName := range bundle.Ecosystems {
		eco, err := l.GetEcosystem(ecoName)
		if err != nil {
			continue // Skip missing ecosystems
		}
		details.Ecosystems = append(details.Ecosystems, *eco)
	}

	// Resolve integrations
	for _, intName := range bundle.Integrations {
		integration, err := l.GetIntegration(intName)
		if err != nil {
			continue // Skip missing integrations
		}
		details.Integrations = append(details.Integrations, *integration)
	}

	// Calculate resource requirements
	details.Resources = l.calculateBundleResources(bundle)

	return details, nil
}

// BundleDetails contains resolved bundle information
type BundleDetails struct {
	Name           string
	DisplayName    string
	Description    string
	RecommendedFor []string
	Default        bool
	Ecosystems     []Ecosystem
	Integrations   []Integration
	Resources      ResourceRequirements
}

// calculateBundleResources estimates resource needs for a bundle
func (l *Loader) calculateBundleResources(bundle *BundleSpec) ResourceRequirements {
	// Base requirements
	resources := ResourceRequirements{
		MinRAM:  "2GB",
		MinDisk: "10GB",
		MinCPU:  2,
	}

	// Adjust based on ecosystem count
	ecoCount := len(bundle.Ecosystems)
	if ecoCount > 1 {
		resources.MinRAM = "4GB"
		resources.MinDisk = "20GB"
		resources.MinCPU = 4
	}
	if ecoCount > 2 {
		resources.MinRAM = "8GB"
		resources.MinDisk = "40GB"
	}

	// Adjust for integrations
	if len(bundle.Integrations) > 0 {
		resources.MinRAM = "8GB"
		resources.MinDisk = "40GB"
	}

	// Check for GPU requirements
	for _, intName := range bundle.Integrations {
		if intName == "openclaw" {
			resources.GPURequired = false // OpenClaw doesn't require GPU
		}
	}

	return resources
}
