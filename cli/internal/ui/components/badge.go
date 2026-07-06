package components

import (
	"strings"

	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui/theme"
)

// BadgeVariant represents badge styling variants
type BadgeVariant string

const (
	BadgeDefault BadgeVariant = "default"
	BadgeSuccess BadgeVariant = "success"
	BadgeWarning BadgeVariant = "warning"
	BadgeError   BadgeVariant = "error"
	BadgeInfo    BadgeVariant = "info"
	BadgePrimary BadgeVariant = "primary"
)

// Badge is a status badge component
type Badge struct {
	*BaseComponent
	text    string
	variant BadgeVariant
	icon    string
}

// NewBadge creates a new badge
func NewBadge(text string) *Badge {
	return &Badge{
		BaseComponent: NewBaseComponent(),
		text:          text,
		variant:       BadgeDefault,
	}
}

// Variant sets the badge variant
func (b *Badge) Variant(v BadgeVariant) *Badge {
	b.variant = v
	return b
}

// Icon sets a custom icon
func (b *Badge) Icon(icon string) *Badge {
	b.icon = icon
	return b
}

// SetWidth implements Component
func (b *Badge) SetWidth(w int) Component {
	b.BaseComponent.SetWidth(w)
	return b
}

// SetTheme implements Component
func (b *Badge) SetTheme(t theme.Theme) Component {
	b.BaseComponent.SetTheme(t)
	return b
}

// Render renders the badge
func (b *Badge) Render() string {
	t := b.Theme()

	var fg, bg lipgloss.Color
	icon := b.icon

	switch b.variant {
	case BadgeSuccess:
		fg = lipgloss.Color("#000000")
		bg = t.Success()
		if icon == "" {
			icon = t.SuccessIcon()
		}
	case BadgeWarning:
		fg = lipgloss.Color("#000000")
		bg = t.Warning()
		if icon == "" {
			icon = t.WarningIcon()
		}
	case BadgeError:
		fg = lipgloss.Color("#FFFFFF")
		bg = t.Error()
		if icon == "" {
			icon = t.ErrorIcon()
		}
	case BadgeInfo:
		fg = lipgloss.Color("#FFFFFF")
		bg = t.Info()
		if icon == "" {
			icon = t.InfoIcon()
		}
	case BadgePrimary:
		fg = lipgloss.Color("#FFFFFF")
		bg = t.Primary()
	default:
		fg = t.Text()
		bg = t.Surface()
	}

	style := lipgloss.NewStyle().
		Foreground(fg).
		Background(bg).
		Padding(0, 1).
		Bold(true)

	content := strings.ToUpper(b.text)
	if icon != "" {
		content = icon + " " + content
	}

	return style.Render(content)
}

// StatusBadge creates a badge from status text
func StatusBadge(status string) *Badge {
	badge := NewBadge(status)

	switch strings.ToLower(status) {
	case "ok", "success", "passed", "healthy", "running", "operational", "ready":
		badge.Variant(BadgeSuccess)
	case "error", "failed", "unhealthy", "stopped", "down":
		badge.Variant(BadgeError)
	case "warning", "degraded", "partial":
		badge.Variant(BadgeWarning)
	case "pending", "waiting", "installing", "starting":
		badge.Variant(BadgeInfo)
	}

	return badge
}
