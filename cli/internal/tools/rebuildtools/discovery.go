// Package rebuildtools provides smart rebuild detection for the LaborForge CLI.
package rebuildtools

import (
	"bufio"
	"os"
	"path/filepath"
	"regexp"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"gopkg.in/yaml.v3"
)

// DynamicServiceDef represents a service discovered from docker-compose
type DynamicServiceDef struct {
	Name           string       `json:"name"`
	Image          string       `json:"image,omitempty"`
	Build          *BuildConfig `json:"build,omitempty"`
	DependsOn      []string     `json:"depends_on,omitempty"`
	DependsOnPaths []string     `json:"depends_on_paths,omitempty"`
	IsBuildable    bool         `json:"is_buildable"`
	IsDataStore    bool         `json:"is_data_store"`
	IsMCP          bool         `json:"is_mcp"`
	// ExternalContext is true when the build context escapes the repo (a
	// sibling-repo build like `../hovergame` for liminal-mcp). Such images are
	// owned and built by their own repo's tooling (and, when their tenant is
	// seeded, by the launch/up step) — laborforge's own rebuild must never try
	// to build them, or a full rebuild fails on a repo it doesn't control.
	ExternalContext bool `json:"external_context,omitempty"`
	Priority        int  `json:"priority"`
}

// BuildConfig represents the build configuration for a service
type BuildConfig struct {
	Context    string            `yaml:"context" json:"context,omitempty"`
	Dockerfile string            `yaml:"dockerfile" json:"dockerfile,omitempty"`
	Target     string            `yaml:"target" json:"target,omitempty"`
	Args       map[string]string `yaml:"args" json:"args,omitempty"`
}

// ComposeFile represents a docker-compose.yml structure
type ComposeFile struct {
	Services map[string]ComposeService `yaml:"services"`
}

// ComposeService represents a service in docker-compose
type ComposeService struct {
	Image     string      `yaml:"image"`
	Build     interface{} `yaml:"build"`      // Can be string or BuildConfig
	DependsOn interface{} `yaml:"depends_on"` // Can be []string or map
	Volumes   []string    `yaml:"volumes"`
	Profiles  []string    `yaml:"profiles"`
}

// Data store service names (never need rebuild, skip by default)
var dataStoreServices = map[string]bool{
	"postgres": true, "redis": true, "chroma": true,
	"qdrant": true, "milvus": true, "minio": true,
	"livekit": true,
}

// isExternalContext reports whether a compose build context escapes the repo
// (a sibling-repo build such as ../../hovergame for liminal-mcp). Compose build
// contexts are resolved relative to the directory holding the compose file
// (projectRoot/docker), NOT the repo root — so the in-repo services resolve to
// the repo (api `..` → repo root, `../frontend` → repo/frontend) and only a
// true sibling-repo path resolves above the repo root.
func isExternalContext(projectRoot, context string) bool {
	c := strings.TrimSpace(context)
	if c == "" {
		return false
	}
	composeDir := filepath.Join(projectRoot, "docker")
	abs := filepath.Clean(filepath.Join(composeDir, c))
	rel, err := filepath.Rel(projectRoot, abs)
	if err != nil {
		return true // unresolvable → treat as external (fail-safe: don't build it)
	}
	rel = filepath.ToSlash(rel)
	return rel == ".." || strings.HasPrefix(rel, "../")
}

// DiscoverServices parses docker-compose.yml and returns all services with their dependencies
func DiscoverServices(projectRoot string) (map[string]*DynamicServiceDef, error) {
	composePath := filepath.Join(projectRoot, "docker", "docker-compose.dev.yml")
	if _, err := os.Stat(composePath); os.IsNotExist(err) {
		composePath = filepath.Join(projectRoot, "docker", "docker-compose.yml")
	}

	data, err := os.ReadFile(composePath)
	if err != nil {
		return nil, err
	}

	var compose ComposeFile
	if err := yaml.Unmarshal(data, &compose); err != nil {
		return nil, err
	}

	services := make(map[string]*DynamicServiceDef)
	priority := 10

	for name, svc := range compose.Services {
		def := &DynamicServiceDef{
			Name:     name,
			Image:    svc.Image,
			Priority: priority,
		}
		priority += 1

		// Check if it's a data store
		def.IsDataStore = dataStoreServices[name]

		// Check if it's an MCP service
		def.IsMCP = strings.HasPrefix(name, "mcp-")

		// Parse build config
		if svc.Build != nil {
			def.IsBuildable = true
			def.Build = parseBuildConfig(svc.Build)

			if def.Build != nil {
				def.ExternalContext = isExternalContext(projectRoot, def.Build.Context)
			}

			// Infer dependencies from Dockerfile
			if def.Build != nil && def.Build.Dockerfile != "" {
				dockerfilePath := filepath.Join(projectRoot, def.Build.Context, def.Build.Dockerfile)
				if def.Build.Context == "" || def.Build.Context == "." {
					dockerfilePath = filepath.Join(projectRoot, def.Build.Dockerfile)
				}
				def.DependsOnPaths = inferPathsFromDockerfile(projectRoot, dockerfilePath, def.Build.Context)
			}
		}

		// Parse depends_on
		def.DependsOn = parseDependsOn(svc.DependsOn)

		// Set priority based on type
		if def.IsDataStore {
			def.Priority = 1
		} else if name == "api" {
			def.Priority = 10
		} else if name == "frontend" || name == "web" {
			def.Priority = 20
		} else if strings.HasPrefix(name, "worker") {
			def.Priority = 30
		} else if name == "celery-beat" {
			def.Priority = 31
		} else if def.IsMCP {
			def.Priority = 50
		} else if name == "nginx" {
			def.Priority = 60
		}

		services[name] = def
	}

	// Second pass: add transitive path dependencies
	// If service A depends on service B, and B's paths change, A needs restart
	for _, def := range services {
		for _, depName := range def.DependsOn {
			if depDef, ok := services[depName]; ok {
				// If we depend on a buildable service, we need their paths too (for restart detection)
				if depDef.IsBuildable && len(depDef.DependsOnPaths) > 0 {
					// Mark that changes to dep's paths should restart this service
					// (handled in GetAffectedServicesDynamic)
				}
			}
		}
	}

	return services, nil
}

// parseBuildConfig handles both string and map forms of build config
func parseBuildConfig(build interface{}) *BuildConfig {
	switch v := build.(type) {
	case string:
		return &BuildConfig{Context: v}
	case map[string]interface{}:
		bc := &BuildConfig{}
		if ctx, ok := v["context"].(string); ok {
			bc.Context = ctx
		}
		if df, ok := v["dockerfile"].(string); ok {
			bc.Dockerfile = df
		}
		if target, ok := v["target"].(string); ok {
			bc.Target = target
		}
		return bc
	}
	return nil
}

// parseDependsOn handles both list and map forms of depends_on
func parseDependsOn(dependsOn interface{}) []string {
	var deps []string
	switch v := dependsOn.(type) {
	case []interface{}:
		for _, d := range v {
			if s, ok := d.(string); ok {
				deps = append(deps, s)
			}
		}
	case map[string]interface{}:
		for name := range v {
			deps = append(deps, name)
		}
	}
	return deps
}

// inferPathsFromDockerfile analyzes a Dockerfile to determine which paths it depends on
func inferPathsFromDockerfile(projectRoot, dockerfilePath, buildContext string) []string {
	paths := make(map[string]bool)

	// Always include the Dockerfile itself
	relPath, _ := filepath.Rel(projectRoot, dockerfilePath)
	if relPath != "" {
		paths[relPath] = true
	}

	file, err := os.Open(dockerfilePath)
	if err != nil {
		return mapKeys(paths)
	}
	defer file.Close()

	scanner := bufio.NewScanner(file)
	copyRegex := regexp.MustCompile(`(?i)^(COPY|ADD)\s+(?:--[a-z-]+=\S+\s+)*(.+)\s+\S+\s*$`)

	for scanner.Scan() {
		line := strings.TrimSpace(scanner.Text())

		// Skip comments and empty lines
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}

		// Parse COPY and ADD instructions
		if matches := copyRegex.FindStringSubmatch(line); matches != nil {
			sources := strings.Fields(matches[2])
			// Last element is destination, everything else is source
			if len(sources) > 1 {
				sources = sources[:len(sources)-1]
			}

			for _, src := range sources {
				// Skip --from= references (multi-stage builds)
				if strings.HasPrefix(src, "--") {
					continue
				}
				// Convert to glob pattern
				pattern := normalizePathPattern(buildContext, src)
				if pattern != "" {
					paths[pattern] = true
				}
			}
		}
	}

	// Add common implicit dependencies based on file types
	for path := range paths {
		if strings.HasSuffix(path, "requirements.txt") || strings.HasSuffix(path, "requirements*.txt") {
			paths["requirements*.txt"] = true
		}
		if strings.HasSuffix(path, "package.json") {
			paths["package*.json"] = true
		}
	}

	return mapKeys(paths)
}

// normalizePathPattern converts a COPY source to a glob pattern
func normalizePathPattern(buildContext, src string) string {
	// Remove leading ./
	src = strings.TrimPrefix(src, "./")

	// Handle wildcard patterns
	if strings.Contains(src, "*") {
		if buildContext != "" && buildContext != "." {
			return filepath.Join(buildContext, src)
		}
		return src
	}

	// For directories, add recursive glob
	if !strings.Contains(src, ".") || strings.HasSuffix(src, "/") {
		src = strings.TrimSuffix(src, "/")
		if buildContext != "" && buildContext != "." {
			return filepath.Join(buildContext, src) + "/**/*"
		}
		return src + "/**/*"
	}

	// For specific files
	if buildContext != "" && buildContext != "." {
		return filepath.Join(buildContext, src)
	}
	return src
}

func mapKeys(m map[string]bool) []string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	return keys
}

// GetAffectedServicesDynamic determines which services need rebuild/restart
func GetAffectedServicesDynamic(services map[string]*DynamicServiceDef, changedFiles []string) (toBuild, toRestart map[string]bool) {
	toBuild = make(map[string]bool)
	toRestart = make(map[string]bool)

	// First pass: identify services whose own files changed
	for _, filePath := range changedFiles {
		for serviceName, def := range services {
			if def.IsDataStore {
				continue // Never rebuild data stores
			}

			for _, pattern := range def.DependsOnPaths {
				if FileMatchesPatternImproved(filePath, pattern) {
					if def.IsBuildable {
						toBuild[serviceName] = true
					} else {
						toRestart[serviceName] = true
					}
					break
				}
			}
		}
	}

	// Second pass: cascade to dependent services
	// Keep iterating until no more changes
	changed := true
	for changed {
		changed = false
		for serviceName, def := range services {
			if def.IsDataStore {
				continue
			}
			if toBuild[serviceName] || toRestart[serviceName] {
				continue
			}

			for _, depName := range def.DependsOn {
				if toBuild[depName] {
					// If our dependency needs rebuild, we need restart
					toRestart[serviceName] = true
					changed = true
					break
				}
			}
		}
	}

	return toBuild, toRestart
}

// FileMatchesPatternImproved is an improved glob matcher
func FileMatchesPatternImproved(filePath, pattern string) bool {
	// Normalize paths
	filePath = filepath.ToSlash(filePath)
	pattern = filepath.ToSlash(pattern)

	// Handle ** recursive matching
	if strings.Contains(pattern, "**") {
		return matchDoubleGlob(filePath, pattern)
	}

	// Handle single * wildcard
	if strings.Contains(pattern, "*") {
		return matchSingleGlob(filePath, pattern)
	}

	// Exact match or prefix match for directories
	if filePath == pattern {
		return true
	}
	if strings.HasPrefix(filePath, pattern+"/") {
		return true
	}

	return false
}

// matchDoubleGlob handles ** patterns
func matchDoubleGlob(filePath, pattern string) bool {
	// Split pattern on **
	parts := strings.Split(pattern, "**")
	if len(parts) != 2 {
		// Multiple ** not supported, fall back
		return strings.Contains(filePath, strings.ReplaceAll(pattern, "**", ""))
	}

	prefix := strings.TrimSuffix(parts[0], "/")
	suffix := strings.TrimPrefix(parts[1], "/")

	// Check prefix
	if prefix != "" && !strings.HasPrefix(filePath, prefix) {
		return false
	}

	// Get remaining path after prefix
	remaining := filePath
	if prefix != "" {
		remaining = strings.TrimPrefix(filePath, prefix)
		remaining = strings.TrimPrefix(remaining, "/")
	}

	// Check suffix (which may contain wildcards)
	if suffix == "" {
		return true
	}

	// Handle wildcard in suffix (e.g., *.py)
	if strings.HasPrefix(suffix, "*") {
		ext := strings.TrimPrefix(suffix, "*")
		return strings.HasSuffix(remaining, ext)
	}

	// Suffix must match end of remaining path
	return strings.HasSuffix(remaining, suffix) || strings.Contains(remaining, suffix+"/")
}

// matchSingleGlob handles single * patterns
func matchSingleGlob(filePath, pattern string) bool {
	// Split on first *
	idx := strings.Index(pattern, "*")
	if idx == -1 {
		return filePath == pattern
	}

	prefix := pattern[:idx]
	suffix := pattern[idx+1:]

	if !strings.HasPrefix(filePath, prefix) {
		return false
	}

	remaining := strings.TrimPrefix(filePath, prefix)

	// For patterns like *.py, suffix shouldn't contain /
	if !strings.Contains(suffix, "/") && strings.Contains(remaining, "/") {
		// * should only match within a single path segment
		segment := strings.Split(remaining, "/")[0]
		return strings.HasSuffix(segment, suffix)
	}

	return strings.HasSuffix(remaining, suffix)
}

// GetAllBuildableServices returns all services that can be built
func GetAllBuildableServices(services map[string]*DynamicServiceDef) []string {
	var result []string
	for name, def := range services {
		if def.IsBuildable && !def.IsDataStore {
			result = append(result, name)
		}
	}
	return result
}

// GetCurrentBranch returns the current git branch name
func GetCurrentBranch(projectRoot string) (string, error) {
	cmd := executil.Command("git", "rev-parse", "--abbrev-ref", "HEAD")
	cmd.Dir = projectRoot
	output, err := cmd.Output()
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(string(output)), nil
}
