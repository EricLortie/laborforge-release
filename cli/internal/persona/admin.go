// Package persona loads agent persona definitions from the bundled
// `imports/packages/agents/` tree so the CLI can speak as the right
// agent even when the LaborForge platform API is unavailable.
//
// The CLI's chat-mode is "the same Admin agent both online and offline" —
// when the platform is up, the CLI talks to Admin through
// `/api/public/agents/admin/chat` (full memory, full tool surface);
// when the platform is down, the CLI builds a system prompt from this
// loader's output and runs a direct LLM call with the same Admin
// identity (limited toolkit — Docker, filesystem, lifecycle ops only).
//
// The single source of truth for Admin's persona is the platform's seed
// package at `imports/packages/agents/admin/agent.yaml`. The same file
// the platform seeds from. No separate offline definition.
package persona

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"gopkg.in/yaml.v3"

	"github.com/laborforge/cli/internal/reporoot"
)

// AdminPersona is the minimal slice of Admin's agent.yaml the CLI needs
// to build a system prompt. Other fields (capabilities, tools, model)
// are deliberately ignored — they belong to the platform's full runtime,
// not the CLI's offline fallback.
type AdminPersona struct {
	Name         string
	Persona      string
	Instructions string
	SourcePath   string // Where on disk we loaded from, for diagnostics.
}

// adminPackagePath is the well-known package path relative to the
// LaborForge repo root.
const adminPackagePath = "imports/packages/agents/admin/agent.yaml"

// maxSearchDepth bounds how far up the directory tree we walk looking
// for the imports/ root. Six is enough for any reasonable checkout
// layout — repo root, cli/, cli/cmd/laborforge/, plus a worktree
// indirection or two — without spinning forever in pathological cases.
const maxSearchDepth = 6

// agentYAMLFields is the subset of fields we unmarshal. The agent.yaml
// schema has many more (settings, capabilities, voice_profile, ...);
// ignoring them is intentional, not a bug.
type agentYAMLFields struct {
	Name         string `yaml:"name"`
	Persona      string `yaml:"persona"`
	Instructions string `yaml:"instructions"`
}

// LoadAdmin walks up from the given starting directory (typically the
// CLI's working directory) looking for the bundled Admin package. If
// found, it parses the YAML and returns Admin's persona+instructions.
//
// Search order:
//  1. ${LABORFORGE_ROOT}/imports/packages/agents/admin/agent.yaml
//     (aliases LABORFORGE_REPO / LABORFORGE_REPO_ROOT also accepted —
//     see the reporoot package)
//     (env-var override for unusual layouts)
//  2. ${startDir}/imports/packages/agents/admin/agent.yaml
//  3. ${startDir}/../imports/...
//  4. ...up to maxSearchDepth levels
//
// Returns a wrapped error if no candidate exists or the YAML is invalid.
// Callers should treat the error as "fall back to a minimal default
// persona" rather than fatal — the CLI still works without Admin's full
// voice, just less in-character.
func LoadAdmin(startDir string) (*AdminPersona, error) {
	for _, candidate := range candidatePaths(startDir) {
		info, err := os.Stat(candidate)
		if err != nil || info.IsDir() {
			continue
		}
		data, err := os.ReadFile(candidate)
		if err != nil {
			return nil, fmt.Errorf("read admin persona at %s: %w", candidate, err)
		}
		var fields agentYAMLFields
		if err := yaml.Unmarshal(data, &fields); err != nil {
			return nil, fmt.Errorf("parse admin persona at %s: %w", candidate, err)
		}
		if strings.TrimSpace(fields.Persona) == "" && strings.TrimSpace(fields.Instructions) == "" {
			return nil, fmt.Errorf(
				"admin persona at %s has empty persona AND instructions — "+
					"the package seems mis-seeded; skipping",
				candidate,
			)
		}
		return &AdminPersona{
			Name:         firstNonEmpty(fields.Name, "Admin"),
			Persona:      strings.TrimSpace(fields.Persona),
			Instructions: strings.TrimSpace(fields.Instructions),
			SourcePath:   candidate,
		}, nil
	}
	return nil, fmt.Errorf(
		"admin persona package not found from %s (walked up %d levels) and "+
			"%s not set; the CLI will fall back to a minimal "+
			"default persona — run from inside a LaborForge checkout to pick "+
			"up Admin's full character",
		startDir,
		maxSearchDepth,
		reporoot.EnvHint(),
	)
}

// candidatePaths returns the search list described in LoadAdmin's docstring.
func candidatePaths(startDir string) []string {
	out := make([]string, 0, maxSearchDepth+1)
	if root := reporoot.FromEnv(); root != "" {
		out = append(out, filepath.Join(root, adminPackagePath))
	}
	dir := startDir
	for i := 0; i < maxSearchDepth; i++ {
		out = append(out, filepath.Join(dir, adminPackagePath))
		parent := filepath.Dir(dir)
		if parent == dir {
			break
		}
		dir = parent
	}
	return out
}

// BuildSystemPrompt assembles Admin's persona + instructions into a single
// system-prompt string suitable for an LLM chat call.
//
// The platform's full UnifiedPromptBuilder is much richer — context
// injection, memory recall, tool-use guidance, security stance, prompt
// caching segments. We deliberately don't reimplement any of that here:
// when the platform is up, the CLI calls `/api/public/agents/admin/chat`
// which already runs the full builder. This offline assembly is the
// minimum that preserves Admin's voice for direct-LLM mode.
//
// `extraContext` is appended after the persona/instructions if present
// (used for `--auto-prompt` flows or contextual sessions like
// "here's the reset output, walk the operator through it").
func (a *AdminPersona) BuildSystemPrompt(extraContext string) string {
	var b strings.Builder
	if a.Persona != "" {
		b.WriteString("# Identity\n\n")
		b.WriteString(a.Persona)
		b.WriteString("\n\n")
	}
	if a.Instructions != "" {
		b.WriteString(a.Instructions)
		b.WriteString("\n\n")
	}
	b.WriteString("# Mode\n\n")
	b.WriteString(
		"You are running in the LaborForge CLI without an active connection " +
			"to the platform API. Your toolkit is restricted to what the CLI " +
			"ships locally: Docker / Compose lifecycle, filesystem inspection, " +
			"prerequisite detection, health diagnostics. You do NOT currently " +
			"have access to platform memory, MCP tool calls, or other agents — " +
			"those become available once the operator brings the ecosystem " +
			"online (your top priority if it isn't already running).\n\n",
	)
	if strings.TrimSpace(extraContext) != "" {
		b.WriteString("# Session context\n\n")
		b.WriteString(extraContext)
		b.WriteString("\n")
	}
	return strings.TrimRight(b.String(), "\n") + "\n"
}

func firstNonEmpty(values ...string) string {
	for _, v := range values {
		if strings.TrimSpace(v) != "" {
			return v
		}
	}
	return ""
}
