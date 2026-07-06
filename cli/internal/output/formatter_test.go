package output

import "testing"

func TestParseSeedOutput(t *testing.T) {
	sampleOutput := `
INFO:modules.yaml_seeder:Starting YAML-based seeding process...
INFO:modules.yaml_seeder:YAML seeding completed successfully!
============================================================
SEEDING SUMMARY
============================================================
  Ecosystems:           3
  Users:                2
  Agents:              32
  Content:             52
  Conversations:      161
  Messages:           429
  Memories:            28
  Tasks:              247
  Provider Models:      0
  MCP Servers:         62
  MCP Tools:         1006
  Workflows:           31
  Jobs:                55
  Job Installs:       114
  Social Rooms:        15
============================================================

INFO:modules.seed_complete_database:Seed completed
`

	m := ParseSeedOutput(sampleOutput)

	tests := []struct {
		name     string
		got      int
		expected int
	}{
		{"Ecosystems", m.Ecosystems, 3},
		{"Users", m.Users, 2},
		{"Agents", m.Agents, 32},
		{"Content", m.Content, 52},
		{"Conversations", m.Conversations, 161},
		{"Messages", m.Messages, 429},
		{"Memories", m.Memories, 28},
		{"Tasks", m.Tasks, 247},
		{"ProviderModels", m.ProviderModels, 0},
		{"MCPServers", m.MCPServers, 62},
		{"MCPTools", m.MCPTools, 1006},
		{"Workflows", m.Workflows, 31},
		{"Jobs", m.Jobs, 55},
		{"JobInstalls", m.JobInstalls, 114},
		{"SocialRooms", m.SocialRooms, 15},
	}

	for _, tt := range tests {
		if tt.got != tt.expected {
			t.Errorf("%s: got %d, expected %d", tt.name, tt.got, tt.expected)
		}
	}
}
