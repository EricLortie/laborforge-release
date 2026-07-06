package lifecycle

// Disk discovery of ecosystem packages for the launcher's ecosystem picker.
// Kept in the lifecycle package (next to ActiveSeedEcosystemSlugs) so it can be
// unit-tested without a TUI and so the tui package keeps importing only
// lifecycle. The slug is the identifier passed to SEED_ECOSYSTEM_SLUGS; the
// name/description are display-only and may differ from the slug (e.g. the
// `social` package's name is "The Lofts").

import (
	"os"
	"path/filepath"
	"sort"
	"strings"

	"gopkg.in/yaml.v3"
)

// EcosystemInfo is a human-friendly view of an ecosystem package on disk.
type EcosystemInfo struct {
	Slug        string
	Name        string
	Description string
	Dir         string
}

// ecosystemsRel is the on-disk location of ecosystem packages relative to the
// repo root. Mirrors the directory the Python seeder scans.
const ecosystemsRel = "imports/packages/platform/ecosystems"

// DiscoverEcosystems scans imports/packages/platform/ecosystems/*/ecosystem.yaml
// and returns one EcosystemInfo per ecosystem package, sorted by slug.
//
// Returns (nil, nil) when the repo root can't be located (binary running
// outside a checkout) or the directory is absent, so callers can fall back to
// the active seed profile's declared ecosystems instead of crashing.
func DiscoverEcosystems() ([]EcosystemInfo, error) {
	root := findRepoRoot()
	if root == "" {
		return nil, nil
	}
	base := filepath.Join(root, filepath.FromSlash(ecosystemsRel))
	entries, err := os.ReadDir(base)
	if err != nil {
		// Directory absent / unreadable → treat as "unknown" and fall back.
		return nil, nil
	}

	infos := make([]EcosystemInfo, 0, len(entries))
	for _, entry := range entries {
		if !entry.IsDir() {
			continue
		}
		dir := filepath.Join(base, entry.Name())
		data, err := os.ReadFile(filepath.Join(dir, "ecosystem.yaml"))
		if err != nil {
			// Not an ecosystem package (no ecosystem.yaml) — skip.
			continue
		}
		var doc struct {
			Name        string `yaml:"name"`
			Slug        string `yaml:"slug"`
			Description string `yaml:"description"`
		}
		// Best-effort parse: fall back to the directory name on any error so a
		// malformed peer file doesn't drop the whole picker.
		_ = yaml.Unmarshal(data, &doc)

		slug := strings.TrimSpace(doc.Slug)
		if slug == "" {
			slug = entry.Name()
		}
		name := strings.TrimSpace(doc.Name)
		if name == "" {
			name = slug
		}
		infos = append(infos, EcosystemInfo{
			Slug:        slug,
			Name:        name,
			Description: firstLine(doc.Description),
			Dir:         dir,
		})
	}

	sort.Slice(infos, func(i, j int) bool { return infos[i].Slug < infos[j].Slug })
	return infos, nil
}

// firstLine collapses a (possibly multi-line YAML block scalar) description to
// a single trimmed line for compact display in the picker.
func firstLine(s string) string {
	s = strings.TrimSpace(s)
	if s == "" {
		return ""
	}
	if idx := strings.IndexAny(s, "\r\n"); idx >= 0 {
		s = strings.TrimSpace(s[:idx])
	}
	return s
}
