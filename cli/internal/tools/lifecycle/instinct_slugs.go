package lifecycle

import "strings"

// instinctAgentSlugs is the reflex-layer slug set from the admin ecosystem
// manifest and solo_agent seed contract. bot is a capable-end instinct;
// the rest are schema-constrained reflex agents (see docs/architecture/INSTINCTS.md).
var instinctAgentSlugs = map[string]bool{
	"bot":        true,
	"gonogo":     true,
	"gatekeeper": true,
	"onvoice":    true,
	"shipit":     true,
	"router":     true,
	"loveit":     true,
	"tldr":       true,
	"sentiment":  true,
	"duplicate":  true,
}

// IsInstinctAgent reports whether a seeded agent slug is an instinct reflex agent.
func IsInstinctAgent(slug string) bool {
	return instinctAgentSlugs[strings.TrimSpace(slug)]
}

// AgentSeedKind returns "instinct" or "agent" for inventory grouping.
func AgentSeedKind(slug string) string {
	if IsInstinctAgent(slug) {
		return "instinct"
	}
	return "agent"
}
