package components

import (
	"strings"

	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui/theme"
)

// TableStyle defines the visual style of a table
type TableStyle string

const (
	TableStyleDefault  TableStyle = "default"
	TableStyleCompact  TableStyle = "compact"
	TableStyleBordered TableStyle = "bordered"
)

// Column defines a table column
type Column struct {
	Header string
	Width  int
	Align  lipgloss.Position
}

// Table is a styled table component
type Table struct {
	*BaseComponent
	columns     []Column
	rows        [][]string
	style       TableStyle
	showHeaders bool
	zebra       bool
}

// NewTable creates a new table component
func NewTable() *Table {
	return &Table{
		BaseComponent: NewBaseComponent(),
		style:         TableStyleDefault,
		showHeaders:   true,
	}
}

// Columns sets the table columns
func (t *Table) Columns(cols ...Column) *Table {
	t.columns = cols
	return t
}

// Headers sets column headers (convenience method)
func (t *Table) Headers(headers ...string) *Table {
	t.columns = make([]Column, len(headers))
	for i, h := range headers {
		t.columns[i] = Column{Header: h, Align: lipgloss.Left}
	}
	return t
}

// Rows sets the table rows
func (t *Table) Rows(rows [][]string) *Table {
	t.rows = rows
	return t
}

// AddRow adds a single row
func (t *Table) AddRow(cells ...string) *Table {
	t.rows = append(t.rows, cells)
	return t
}

// Style sets the table style
func (t *Table) Style(s TableStyle) *Table {
	t.style = s
	return t
}

// HideHeaders hides the header row
func (t *Table) HideHeaders() *Table {
	t.showHeaders = false
	return t
}

// Zebra enables alternating row colors
func (t *Table) Zebra() *Table {
	t.zebra = true
	return t
}

// Render returns the styled table
func (t *Table) Render() string {
	if len(t.columns) == 0 || len(t.rows) == 0 {
		return ""
	}

	theme := t.Theme()

	// Calculate column widths
	widths := t.calculateWidths()

	var result strings.Builder

	// Render header
	if t.showHeaders {
		result.WriteString(t.renderHeader(theme, widths))
		result.WriteString("\n")
		result.WriteString(t.renderSeparator(theme, widths))
		result.WriteString("\n")
	}

	// Render rows
	for i, row := range t.rows {
		result.WriteString(t.renderRow(theme, widths, row, i))
		if i < len(t.rows)-1 {
			result.WriteString("\n")
		}
	}

	return result.String()
}

// calculateWidths calculates column widths
func (t *Table) calculateWidths() []int {
	widths := make([]int, len(t.columns))

	// Start with header widths
	for i, col := range t.columns {
		if col.Width > 0 {
			widths[i] = col.Width
		} else {
			widths[i] = len(col.Header)
		}
	}

	// Check row content
	for _, row := range t.rows {
		for i, cell := range row {
			if i < len(widths) && t.columns[i].Width == 0 {
				if len(cell) > widths[i] {
					widths[i] = len(cell)
				}
			}
		}
	}

	return widths
}

// renderHeader renders the header row
func (t *Table) renderHeader(th theme.Theme, widths []int) string {
	headerStyle := lipgloss.NewStyle().
		Foreground(th.Primary()).
		Bold(true)

	var cells []string
	for i, col := range t.columns {
		cellStyle := lipgloss.NewStyle().
			Width(widths[i] + 2).
			Align(col.Align)
		cells = append(cells, headerStyle.Render(cellStyle.Render(col.Header)))
	}

	return strings.Join(cells, "")
}

// renderSeparator renders the header separator
func (t *Table) renderSeparator(th theme.Theme, widths []int) string {
	sepStyle := lipgloss.NewStyle().Foreground(th.Border())

	var parts []string
	for _, w := range widths {
		parts = append(parts, strings.Repeat("─", w+2))
	}

	return sepStyle.Render(strings.Join(parts, ""))
}

// renderRow renders a single row
func (t *Table) renderRow(th theme.Theme, widths []int, row []string, idx int) string {
	rowStyle := lipgloss.NewStyle().Foreground(th.Text())

	// Zebra striping
	if t.zebra && idx%2 == 1 {
		rowStyle = rowStyle.Background(th.Surface())
	}

	var cells []string
	for i, cell := range row {
		if i < len(widths) {
			align := lipgloss.Left
			if i < len(t.columns) {
				align = t.columns[i].Align
			}
			cellStyle := lipgloss.NewStyle().
				Width(widths[i] + 2).
				Align(align)
			cells = append(cells, rowStyle.Render(cellStyle.Render(cell)))
		}
	}

	return strings.Join(cells, "")
}

// KeyValueTable is a specialized two-column table for key-value pairs
type KeyValueTable struct {
	*BaseComponent
	pairs    [][]string
	keyWidth int
}

// NewKeyValueTable creates a new key-value table
func NewKeyValueTable() *KeyValueTable {
	return &KeyValueTable{
		BaseComponent: NewBaseComponent(),
		keyWidth:      14,
	}
}

// Pairs sets the key-value pairs
func (k *KeyValueTable) Pairs(pairs [][]string) *KeyValueTable {
	k.pairs = pairs
	return k
}

// Add adds a key-value pair
func (k *KeyValueTable) Add(key, value string) *KeyValueTable {
	k.pairs = append(k.pairs, []string{key, value})
	return k
}

// KeyWidth sets the key column width
func (k *KeyValueTable) KeyWidth(w int) *KeyValueTable {
	k.keyWidth = w
	return k
}

// Render returns the styled key-value table
func (k *KeyValueTable) Render() string {
	if len(k.pairs) == 0 {
		return ""
	}

	theme := k.Theme()
	keyStyle := lipgloss.NewStyle().
		Foreground(theme.TextMuted()).
		Width(k.keyWidth)
	valueStyle := lipgloss.NewStyle().
		Foreground(theme.Text())

	var result strings.Builder
	for i, pair := range k.pairs {
		if len(pair) >= 2 {
			result.WriteString(keyStyle.Render(pair[0]))
			result.WriteString(" ")
			result.WriteString(valueStyle.Render(pair[1]))
			if i < len(k.pairs)-1 {
				result.WriteString("\n")
			}
		}
	}

	return result.String()
}

// StatusTable is a table with status indicators
type StatusTable struct {
	*BaseComponent
	items []StatusItem
}

// StatusItem represents a row in a status table
type StatusItem struct {
	Label   string
	Status  string
	Details string
}

// NewStatusTable creates a new status table
func NewStatusTable() *StatusTable {
	return &StatusTable{
		BaseComponent: NewBaseComponent(),
	}
}

// Add adds a status item
func (s *StatusTable) Add(label, status string) *StatusTable {
	s.items = append(s.items, StatusItem{Label: label, Status: status})
	return s
}

// AddWithDetails adds a status item with details
func (s *StatusTable) AddWithDetails(label, status, details string) *StatusTable {
	s.items = append(s.items, StatusItem{Label: label, Status: status, Details: details})
	return s
}

// Render returns the styled status table
func (s *StatusTable) Render() string {
	if len(s.items) == 0 {
		return ""
	}

	th := s.Theme()

	// Calculate label width
	maxLabel := 0
	for _, item := range s.items {
		if len(item.Label) > maxLabel {
			maxLabel = len(item.Label)
		}
	}

	labelStyle := lipgloss.NewStyle().Width(maxLabel + 2)

	var result strings.Builder
	for i, item := range s.items {
		// Icon based on status
		icon, iconColor := s.statusIcon(item.Status, th)
		iconStyle := lipgloss.NewStyle().Foreground(iconColor)

		result.WriteString(iconStyle.Render(icon))
		result.WriteString(" ")
		result.WriteString(labelStyle.Render(item.Label))

		if item.Details != "" {
			detailStyle := lipgloss.NewStyle().Foreground(th.TextMuted())
			result.WriteString(detailStyle.Render(item.Details))
		}

		if i < len(s.items)-1 {
			result.WriteString("\n")
		}
	}

	return result.String()
}

// statusIcon returns the icon and color for a status
func (s *StatusTable) statusIcon(status string, th theme.Theme) (string, lipgloss.Color) {
	switch strings.ToLower(status) {
	case "ok", "success", "passed", "healthy", "running", "ready":
		return "✓", th.Success()
	case "error", "failed", "unhealthy", "stopped":
		return "✗", th.Error()
	case "warning", "degraded", "partial":
		return "⚠", th.Warning()
	case "pending", "waiting", "installing":
		return "○", th.TextMuted()
	default:
		return "•", th.Text()
	}
}

// SimpleTable creates a simple table from headers and rows
func SimpleTable(headers []string, rows [][]string) string {
	return NewTable().
		Headers(headers...).
		Rows(rows).
		Render()
}

// AlignedKeyValues renders key-value pairs with alignment
func AlignedKeyValues(pairs [][]string, keyWidth int) string {
	return NewKeyValueTable().
		Pairs(pairs).
		KeyWidth(keyWidth).
		Render()
}

// StatusList creates a simple status list
func StatusList(items map[string]string) string {
	table := NewStatusTable()
	for label, status := range items {
		table.Add(label, status)
	}
	return table.Render()
}

// Theme is imported from the theme package - use it directly
// Importing github.com/laborforge/cli/internal/ui/theme
