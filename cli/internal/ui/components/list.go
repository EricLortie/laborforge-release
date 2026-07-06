package components

import (
	"fmt"
	"strings"

	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui/theme"
)

// ListItem represents an item in a list
type ListItem struct {
	Text        string
	Description string
	Icon        string
	Selected    bool
	Disabled    bool
}

// List is a list component
type List struct {
	*BaseComponent
	items      []ListItem
	numbered   bool
	indent     int
	showBullet bool
}

// NewList creates a new list
func NewList(items ...string) *List {
	listItems := make([]ListItem, len(items))
	for i, item := range items {
		listItems[i] = ListItem{Text: item}
	}

	return &List{
		BaseComponent: NewBaseComponent(),
		items:         listItems,
		indent:        2,
		showBullet:    true,
	}
}

// NewListWithItems creates a list with ListItem structs
func NewListWithItems(items []ListItem) *List {
	return &List{
		BaseComponent: NewBaseComponent(),
		items:         items,
		indent:        2,
		showBullet:    true,
	}
}

// Numbered makes the list numbered
func (l *List) Numbered() *List {
	l.numbered = true
	return l
}

// Indent sets the indentation
func (l *List) Indent(n int) *List {
	l.indent = n
	return l
}

// NoBullet removes bullets
func (l *List) NoBullet() *List {
	l.showBullet = false
	return l
}

// SetWidth implements Component
func (l *List) SetWidth(w int) Component {
	l.BaseComponent.SetWidth(w)
	return l
}

// SetTheme implements Component
func (l *List) SetTheme(t theme.Theme) Component {
	l.BaseComponent.SetTheme(t)
	return l
}

// Render renders the list
func (l *List) Render() string {
	t := l.Theme()
	var b strings.Builder

	indent := strings.Repeat(" ", l.indent)

	bulletStyle := lipgloss.NewStyle().Foreground(t.Primary())
	textStyle := lipgloss.NewStyle().Foreground(t.Text())
	descStyle := lipgloss.NewStyle().Foreground(t.TextMuted())
	selectedStyle := lipgloss.NewStyle().Foreground(t.Primary()).Bold(true)
	disabledStyle := lipgloss.NewStyle().Foreground(t.TextDim())

	for i, item := range l.items {
		// Determine bullet/number
		var marker string
		if l.numbered {
			marker = bulletStyle.Render(fmt.Sprintf("%d.", i+1))
		} else if l.showBullet {
			if item.Icon != "" {
				marker = bulletStyle.Render(item.Icon)
			} else {
				marker = bulletStyle.Render(t.BulletIcon())
			}
		}

		// Determine text style
		style := textStyle
		if item.Selected {
			style = selectedStyle
		} else if item.Disabled {
			style = disabledStyle
		}

		// Build line
		if marker != "" {
			b.WriteString(indent + marker + " " + style.Render(item.Text))
		} else {
			b.WriteString(indent + style.Render(item.Text))
		}

		// Add description if present
		if item.Description != "" {
			b.WriteString(" " + descStyle.Render("- "+item.Description))
		}

		if i < len(l.items)-1 {
			b.WriteString("\n")
		}
	}

	return b.String()
}

// KeyValueList is a list of key-value pairs
type KeyValueList struct {
	*BaseComponent
	pairs    [][2]string
	keyWidth int
}

// NewKeyValueList creates a new key-value list
func NewKeyValueList() *KeyValueList {
	return &KeyValueList{
		BaseComponent: NewBaseComponent(),
		pairs:         make([][2]string, 0),
		keyWidth:      12,
	}
}

// Add adds a key-value pair
func (l *KeyValueList) Add(key, value string) *KeyValueList {
	l.pairs = append(l.pairs, [2]string{key, value})
	return l
}

// KeyWidth sets the key column width
func (l *KeyValueList) KeyWidth(w int) *KeyValueList {
	l.keyWidth = w
	return l
}

// SetWidth implements Component
func (l *KeyValueList) SetWidth(w int) Component {
	l.BaseComponent.SetWidth(w)
	return l
}

// SetTheme implements Component
func (l *KeyValueList) SetTheme(t theme.Theme) Component {
	l.BaseComponent.SetTheme(t)
	return l
}

// Render renders the key-value list
func (l *KeyValueList) Render() string {
	t := l.Theme()
	var b strings.Builder

	keyStyle := lipgloss.NewStyle().
		Foreground(t.TextMuted()).
		Width(l.keyWidth)

	valueStyle := lipgloss.NewStyle().Foreground(t.Text())

	for i, pair := range l.pairs {
		key := keyStyle.Render(pair[0] + ":")
		value := valueStyle.Render(pair[1])
		b.WriteString(key + " " + value)

		if i < len(l.pairs)-1 {
			b.WriteString("\n")
		}
	}

	return b.String()
}
