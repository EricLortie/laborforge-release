// Package components provides reusable UI components
package components

import (
	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui/theme"
)

// Component is the base interface for all UI components
type Component interface {
	// Render returns the styled string representation
	Render() string

	// Width returns the component width (0 = auto)
	Width() int

	// SetWidth sets the component width
	SetWidth(w int) Component

	// Theme returns the component's theme
	Theme() theme.Theme

	// SetTheme sets the component's theme
	SetTheme(t theme.Theme) Component
}

// Interactive adds input handling to components
type Interactive interface {
	Component

	// Update handles input
	Update(msg tea.Msg) (Interactive, tea.Cmd)

	// Focused returns whether component has focus
	Focused() bool

	// Focus sets focus state
	Focus() Interactive

	// Blur removes focus
	Blur() Interactive
}

// BaseComponent provides common functionality
type BaseComponent struct {
	width int
	theme theme.Theme
}

// NewBaseComponent creates a new base component
func NewBaseComponent() *BaseComponent {
	return &BaseComponent{
		theme: theme.Current(),
	}
}

// Width returns the component width
func (c *BaseComponent) Width() int {
	return c.width
}

// SetWidth sets the component width
func (c *BaseComponent) SetWidth(w int) *BaseComponent {
	c.width = w
	return c
}

// Theme returns the component's theme
func (c *BaseComponent) Theme() theme.Theme {
	if c.theme == nil {
		return theme.Current()
	}
	return c.theme
}

// SetTheme sets the component's theme
func (c *BaseComponent) SetTheme(t theme.Theme) *BaseComponent {
	c.theme = t
	return c
}

// T is a shorthand for Theme()
func (c *BaseComponent) T() theme.Theme {
	return c.Theme()
}

// ApplyWidth applies width to a style if set
func (c *BaseComponent) ApplyWidth(s lipgloss.Style) lipgloss.Style {
	if c.width > 0 {
		return s.Width(c.width)
	}
	return s
}

// BaseInteractive provides common functionality for interactive components
type BaseInteractive struct {
	*BaseComponent
	focused bool
}

// NewBaseInteractive creates a new base interactive component
func NewBaseInteractive() *BaseInteractive {
	return &BaseInteractive{
		BaseComponent: NewBaseComponent(),
	}
}

// Focused returns whether component has focus
func (c *BaseInteractive) Focused() bool {
	return c.focused
}

// Focus sets focus state
func (c *BaseInteractive) Focus() *BaseInteractive {
	c.focused = true
	return c
}

// Blur removes focus
func (c *BaseInteractive) Blur() *BaseInteractive {
	c.focused = false
	return c
}

// Builder pattern helpers

// ComponentBuilder helps build components with options
type ComponentBuilder[T Component] struct {
	component T
}

// NewBuilder creates a new component builder
func NewBuilder[T Component](c T) *ComponentBuilder[T] {
	return &ComponentBuilder[T]{component: c}
}

// Width sets the width
func (b *ComponentBuilder[T]) Width(w int) *ComponentBuilder[T] {
	b.component.SetWidth(w)
	return b
}

// Theme sets the theme
func (b *ComponentBuilder[T]) Theme(t theme.Theme) *ComponentBuilder[T] {
	b.component.SetTheme(t)
	return b
}

// Build returns the built component
func (b *ComponentBuilder[T]) Build() T {
	return b.component
}
