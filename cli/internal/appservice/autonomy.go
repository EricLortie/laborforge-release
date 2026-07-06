package appservice

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
)

// AutonomyTriggerView is the result of a systemwide autonomy "bump" — an
// immediate moment-of-autonomy for every active agent.
type AutonomyTriggerView struct {
	Success       bool     `json:"success"`
	Ecosystems    int      `json:"ecosystems"`
	Triggered     int      `json:"triggered"`
	SkippedPaused int      `json:"skipped_paused"`
	Errors        []string `json:"errors"`
}

// TriggerAutonomy fires an autonomy moment for every active agent right now, by
// shelling the CLI (`lf autonomy trigger --json`). The CLI owns the actual logic
// (a fixed docker-exec snippet that mirrors POST /agent-ops/system/trigger), so
// the GUI drives the same single-source path a script would — exactly like
// RunReset shells `lf launch`. Best-effort: returns an error if the binary is
// missing or the command fails; the caller surfaces it inline.
func (s *Service) TriggerAutonomy(ctx context.Context) (*AutonomyTriggerView, error) {
	cmd, err := s.lfCommand(ctx, "autonomy", "trigger", "--json")
	if err != nil {
		return nil, err
	}
	out, err := cmd.CombinedOutput()
	if err != nil {
		return nil, fmt.Errorf("autonomy trigger: %w: %s", err, strings.TrimSpace(string(out)))
	}
	line := lastJSONObjectLine(string(out))
	if line == "" {
		return nil, fmt.Errorf("autonomy trigger: no result")
	}
	var v AutonomyTriggerView
	if err := json.Unmarshal([]byte(line), &v); err != nil {
		return nil, fmt.Errorf("autonomy trigger: parse result: %w", err)
	}
	return &v, nil
}

// lastJSONObjectLine returns the last line that looks like a JSON object, so a
// banner/log line ahead of the snippet's JSON output doesn't break parsing.
func lastJSONObjectLine(text string) string {
	lines := strings.Split(strings.TrimSpace(text), "\n")
	for i := len(lines) - 1; i >= 0; i-- {
		l := strings.TrimSpace(lines[i])
		if strings.HasPrefix(l, "{") && strings.HasSuffix(l, "}") {
			return l
		}
	}
	return ""
}
