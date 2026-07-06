// Package instance models multiple, concurrently-runnable local LaborForge
// stacks. Each instance is an isolated docker compose project with a uniform
// host-port offset (and, later, its own source checkout) so a second stack can
// run alongside the primary dev stack without colliding on container names,
// host ports, volumes, or networks.
//
// The primary stack is the implicit "dev" instance (project laborforge-dev,
// port offset 0) — it is never persisted and matches the long-standing single
// stack exactly. Named secondaries (index >= 1) live in the registry under
// ~/.laborforge/instances.json.
//
// Isolation rests on the instance-parameterized dev compose
// (docker/docker-compose.dev.yml): no fixed container_name directives (compose
// auto-names <project>-<svc>-1) and every published host port wrapped in
// ${LF_PORT_<base>:-<base>}. This package derives the per-instance project name
// and the LF_PORT_* offset env; the compose project name (-p) and that env are
// what actually separate the stacks.
package instance

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/config"
)

const (
	// PortStride is the host-port offset applied per instance index. Instance 0
	// (the default "dev" stack) uses no offset; instance N publishes every
	// ${LF_PORT_<base>} at base + N*PortStride. The dev compose's published
	// ports are all unique and span ~80..17901, so a 1000-wide stride per index
	// never collides within or across instances. Supports dozens of instances
	// before exhausting the 16-bit port space.
	PortStride = 1000

	// DefaultName is the implicit primary instance: the existing single dev
	// stack (project laborforge-dev, offset 0). It is never persisted; commands
	// that omit an instance target it, preserving today's behavior exactly.
	DefaultName = "dev"

	// BaseAPIPort is the default-instance host port for the api service. Kept in
	// lockstep with docker/docker-compose.dev.yml (${LF_PORT_17000:-17000}).
	BaseAPIPort = 17000
	// BaseFrontendPort mirrors ${LF_PORT_17003:-17003} for the frontend service.
	BaseFrontendPort = 17003

	projectPrefix   = "laborforge-"
	instancesFile   = "instances.json"
	registryVersion = "1.0"
)

// reservedNames cannot be used for a secondary instance: "dev" is the implicit
// primary, and the others are environment/ecosystem names that would be
// confusing as a project suffix.
var reservedNames = map[string]bool{
	DefaultName: true,
	"prod":      true,
	"admin":     true,
}

var (
	nameRe    = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{0,30}$`)
	lfPortRe  = regexp.MustCompile(`\$\{LF_PORT_(\d+):-\d+\}`)
	errNoName = fmt.Errorf("instance name is required")
)

// Instance is one isolated local stack.
type Instance struct {
	Name  string `json:"name"`  // unique slug, e.g. "scratch"
	Index int    `json:"index"` // >=1 for secondaries; drives the port offset
	// SourceRoot is the checkout whose compose file the instance runs from.
	// Today every instance shares the primary checkout; the field exists so a
	// future "worktree per instance" mode can point each instance at its own
	// working tree without a schema change.
	SourceRoot string `json:"source_root,omitempty"`
	Nginx      bool   `json:"nginx"` // publish 80/443 (only the primary should)
	// Secret is this instance's INTERNAL_SERVICE_JWT_SECRET — the one dev-compose
	// var with no built-in default (${...:?required}). Generated once at Create so
	// the instance's api + MCP containers share a stable inter-service trust value
	// across up/down, isolated from the primary stack.
	Secret    string    `json:"secret,omitempty"`
	Notes     string    `json:"notes,omitempty"`
	CreatedAt time.Time `json:"created_at,omitempty"`
}

// Default returns the implicit primary instance (dev, offset 0, nginx on).
func Default(sourceRoot string) *Instance {
	return &Instance{Name: DefaultName, Index: 0, SourceRoot: sourceRoot, Nginx: true}
}

// IsDefault reports whether this is the implicit primary dev stack.
func (i *Instance) IsDefault() bool { return i.Index == 0 && i.Name == DefaultName }

// ProjectName is the docker compose project name — the container/volume/network
// prefix that isolates this stack (passed as `-p`).
func (i *Instance) ProjectName() string { return projectPrefix + i.Name }

// PortOffset is the uniform host-port delta for this instance (0 for default).
func (i *Instance) PortOffset() int { return i.Index * PortStride }

// ContainerName resolves the compose-generated container name for a service,
// e.g. ContainerName("api") -> "laborforge-dev-api-1" for the default stack.
func (i *Instance) ContainerName(service string) string {
	return fmt.Sprintf("%s-%s-1", i.ProjectName(), service)
}

// APIPort / FrontendPort are this instance's host ports for those services.
func (i *Instance) APIPort() int      { return BaseAPIPort + i.PortOffset() }
func (i *Instance) FrontendPort() int { return BaseFrontendPort + i.PortOffset() }

// APIBaseURL is the host-reachable base URL for this instance's api container.
func (i *Instance) APIBaseURL() string {
	return fmt.Sprintf("http://localhost:%d", i.APIPort())
}

// APIHealthURL is the host-reachable /health URL for readiness probing.
func (i *Instance) APIHealthURL() string { return i.APIBaseURL() + "/health" }

// PortEnv returns the LF_PORT_<base>=<base+offset> assignments this instance
// needs for compose interpolation, derived by scanning composeFile for
// ${LF_PORT_<base>:-...} vars. Returns an empty map for the default instance
// (offset 0) so the compose defaults apply unchanged. Drift-free: the port set
// comes from the live compose file, not a hardcoded list — add a service+port
// to the compose and it participates in offsetting automatically.
func (i *Instance) PortEnv(composeFile string) (map[string]string, error) {
	out := map[string]string{}
	off := i.PortOffset()
	if off == 0 {
		return out, nil
	}
	data, err := os.ReadFile(composeFile)
	if err != nil {
		return nil, fmt.Errorf("read compose %q: %w", composeFile, err)
	}
	for _, m := range lfPortRe.FindAllSubmatch(data, -1) {
		base, err := strconv.Atoi(string(m[1]))
		if err != nil {
			continue
		}
		key := "LF_PORT_" + strconv.Itoa(base)
		if _, seen := out[key]; seen {
			continue
		}
		out[key] = strconv.Itoa(base + off)
	}
	return out, nil
}

// ComposeEnv returns the full compose-interpolation override set this instance
// needs to come up isolated from the primary: the LF_PORT_* host-port offsets
// (parsed from composeFile), its public BASE_URL, and INTERNAL_SERVICE_JWT_SECRET
// (the only dev-compose var with no default). The caller layers profile env
// (e.g. LABORFORGE_ENV) on top. Errors for the default instance — the primary
// stack is managed by the normal reset flow, not this path.
func (i *Instance) ComposeEnv(composeFile string) (map[string]string, error) {
	if i.IsDefault() {
		return nil, fmt.Errorf("the primary %q stack is managed by `lf reset`, not instance up/down", DefaultName)
	}
	env, err := i.PortEnv(composeFile)
	if err != nil {
		return nil, err
	}
	env["BASE_URL"] = i.APIBaseURL()
	secret := i.Secret
	if secret == "" {
		secret = generateSecret()
	}
	env["INTERNAL_SERVICE_JWT_SECRET"] = secret
	return env, nil
}

// generateSecret returns a 32-byte hex token for inter-service JWT signing.
// Falls back to a constant only if the OS RNG fails (never expected); dev-only,
// never used for the primary or any prod stack.
func generateSecret() string {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "lf-instance-fallback-secret-regenerate-me"
	}
	return hex.EncodeToString(b)
}

// ValidateName checks a proposed secondary-instance name.
func ValidateName(name string) error {
	name = strings.TrimSpace(name)
	if name == "" {
		return errNoName
	}
	if reservedNames[name] {
		return fmt.Errorf("instance name %q is reserved", name)
	}
	if !nameRe.MatchString(name) {
		return fmt.Errorf("invalid instance name %q: use lowercase letters, digits and hyphens (max 31 chars, must start alphanumeric)", name)
	}
	return nil
}

// Registry is the persisted set of named secondary instances.
type Registry struct {
	Version     string               `json:"version"`
	Instances   map[string]*Instance `json:"instances"` // keyed by Name (secondaries only)
	LastUpdated time.Time            `json:"last_updated"`

	path string // file this registry was opened from (not serialized)
}

// Open loads the registry from ~/.laborforge/instances.json (empty if absent).
func Open() (*Registry, error) {
	dir, err := config.GetConfigDir()
	if err != nil {
		return nil, err
	}
	return openAt(filepath.Join(dir, instancesFile))
}

// openAt loads a registry from an explicit path (used by tests).
func openAt(path string) (*Registry, error) {
	r := &Registry{Version: registryVersion, Instances: map[string]*Instance{}, path: path}
	data, err := os.ReadFile(path)
	if err != nil {
		if os.IsNotExist(err) {
			return r, nil
		}
		return nil, err
	}
	if err := json.Unmarshal(data, r); err != nil {
		return nil, fmt.Errorf("parse %q: %w", path, err)
	}
	if r.Instances == nil {
		r.Instances = map[string]*Instance{}
	}
	r.path = path
	return r, nil
}

// Save persists the registry.
func (r *Registry) Save() error {
	r.Version = registryVersion
	r.LastUpdated = time.Now()
	data, err := json.MarshalIndent(r, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(r.path, data, 0o644)
}

// List returns the secondary instances, ordered by index.
func (r *Registry) List() []*Instance {
	out := make([]*Instance, 0, len(r.Instances))
	for _, in := range r.Instances {
		out = append(out, in)
	}
	sort.Slice(out, func(a, b int) bool { return out[a].Index < out[b].Index })
	return out
}

// Get returns a named secondary instance.
func (r *Registry) Get(name string) (*Instance, bool) {
	in, ok := r.Instances[name]
	return in, ok
}

// Resolve maps a name to an instance: "" or "dev" -> the implicit default;
// otherwise a registered secondary (error if unknown). sourceRoot seeds the
// default instance's checkout (registered instances keep their stored root,
// falling back to sourceRoot when unset for back-compat).
func (r *Registry) Resolve(name, sourceRoot string) (*Instance, error) {
	if name == "" || name == DefaultName {
		return Default(sourceRoot), nil
	}
	in, ok := r.Instances[name]
	if !ok {
		return nil, fmt.Errorf("unknown instance %q (run `lf instance ls`)", name)
	}
	if in.SourceRoot == "" {
		in.SourceRoot = sourceRoot
	}
	return in, nil
}

// Create registers a new secondary instance with the next free index.
func (r *Registry) Create(name, sourceRoot string) (*Instance, error) {
	if err := ValidateName(name); err != nil {
		return nil, err
	}
	if _, exists := r.Instances[name]; exists {
		return nil, fmt.Errorf("instance %q already exists", name)
	}
	in := &Instance{
		Name:       name,
		Index:      r.nextIndex(),
		SourceRoot: sourceRoot,
		Nginx:      false, // secondaries skip 80/443; reached via offset localhost ports
		Secret:     generateSecret(),
		CreatedAt:  time.Now(),
	}
	r.Instances[name] = in
	if err := r.Save(); err != nil {
		delete(r.Instances, name)
		return nil, err
	}
	return in, nil
}

// Remove deletes a secondary instance from the registry (does not touch docker).
func (r *Registry) Remove(name string) error {
	if _, ok := r.Instances[name]; !ok {
		return fmt.Errorf("unknown instance %q", name)
	}
	delete(r.Instances, name)
	return r.Save()
}

// nextIndex returns the smallest positive index not already in use (0 is the
// reserved default). Reusing freed indices keeps port offsets compact.
func (r *Registry) nextIndex() int {
	used := map[int]bool{0: true}
	for _, in := range r.Instances {
		used[in.Index] = true
	}
	for n := 1; ; n++ {
		if !used[n] {
			return n
		}
	}
}
