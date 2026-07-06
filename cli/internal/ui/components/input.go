package components

import (
	"strings"

	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
)

// InputType defines the input type
type InputType string

const (
	InputTypeText     InputType = "text"
	InputTypePassword InputType = "password"
	InputTypeNumber   InputType = "number"
)

// Input is a text input component
type Input struct {
	*BaseInteractive
	value        string
	placeholder  string
	label        string
	hint         string
	inputType    InputType
	maxLength    int
	cursorPos    int
	showCursor   bool
	validated    bool
	valid        bool
	errorMessage string
	validator    func(string) (bool, string)
}

// NewInput creates a new input component
func NewInput() *Input {
	return &Input{
		BaseInteractive: NewBaseInteractive(),
		inputType:       InputTypeText,
		showCursor:      true,
	}
}

// Placeholder sets the placeholder text
func (i *Input) Placeholder(text string) *Input {
	i.placeholder = text
	return i
}

// Label sets the input label
func (i *Input) Label(label string) *Input {
	i.label = label
	return i
}

// Hint sets a hint message
func (i *Input) Hint(hint string) *Input {
	i.hint = hint
	return i
}

// Type sets the input type
func (i *Input) Type(t InputType) *Input {
	i.inputType = t
	return i
}

// MaxLength sets maximum input length
func (i *Input) MaxLength(max int) *Input {
	i.maxLength = max
	return i
}

// Value sets the current value
func (i *Input) Value(v string) *Input {
	i.value = v
	i.cursorPos = len(v)
	return i
}

// Validator sets a validation function
func (i *Input) Validator(fn func(string) (bool, string)) *Input {
	i.validator = fn
	return i
}

// GetValue returns the current value
func (i *Input) GetValue() string {
	return i.value
}

// IsValid returns whether the input is valid
func (i *Input) IsValid() bool {
	if !i.validated {
		i.validate()
	}
	return i.valid
}

// validate runs the validator
func (i *Input) validate() {
	i.validated = true
	if i.validator != nil {
		i.valid, i.errorMessage = i.validator(i.value)
	} else {
		i.valid = true
	}
}

// Update handles input
func (i *Input) Update(msg tea.Msg) (*Input, tea.Cmd) {
	if !i.focused {
		return i, nil
	}

	switch msg := msg.(type) {
	case tea.KeyMsg:
		switch msg.Type {
		case tea.KeyRunes:
			// Insert characters
			for _, r := range msg.Runes {
				if i.maxLength > 0 && len(i.value) >= i.maxLength {
					break
				}
				// For number input, only allow digits
				if i.inputType == InputTypeNumber {
					if r < '0' || r > '9' {
						continue
					}
				}
				// Insert at cursor
				i.value = i.value[:i.cursorPos] + string(r) + i.value[i.cursorPos:]
				i.cursorPos++
			}
			i.validated = false

		case tea.KeyBackspace:
			if i.cursorPos > 0 {
				i.value = i.value[:i.cursorPos-1] + i.value[i.cursorPos:]
				i.cursorPos--
				i.validated = false
			}

		case tea.KeyDelete:
			if i.cursorPos < len(i.value) {
				i.value = i.value[:i.cursorPos] + i.value[i.cursorPos+1:]
				i.validated = false
			}

		case tea.KeyLeft:
			if i.cursorPos > 0 {
				i.cursorPos--
			}

		case tea.KeyRight:
			if i.cursorPos < len(i.value) {
				i.cursorPos++
			}

		case tea.KeyHome:
			i.cursorPos = 0

		case tea.KeyEnd:
			i.cursorPos = len(i.value)
		}
	}

	return i, nil
}

// Render returns the styled input
func (i *Input) Render() string {
	t := i.Theme()

	var result strings.Builder

	// Label
	if i.label != "" {
		labelStyle := lipgloss.NewStyle().
			Foreground(t.Text()).
			Bold(true).
			MarginBottom(1)
		result.WriteString(labelStyle.Render(i.label))
		result.WriteString("\n")
	}

	// Input field
	displayValue := i.value
	if i.inputType == InputTypePassword && len(displayValue) > 0 {
		displayValue = strings.Repeat("•", len(displayValue))
	}

	var inputStyle lipgloss.Style
	if i.focused {
		inputStyle = lipgloss.NewStyle().
			Border(lipgloss.RoundedBorder()).
			BorderForeground(t.Primary()).
			Padding(0, 1)
	} else {
		inputStyle = lipgloss.NewStyle().
			Border(lipgloss.RoundedBorder()).
			BorderForeground(t.Border()).
			Padding(0, 1)
	}

	if i.width > 0 {
		inputStyle = inputStyle.Width(i.width)
	}

	// Show placeholder or value
	var content string
	if displayValue == "" && i.placeholder != "" {
		placeholderStyle := lipgloss.NewStyle().Foreground(t.TextMuted())
		content = placeholderStyle.Render(i.placeholder)
	} else {
		// Show cursor when focused
		if i.focused && i.showCursor {
			if i.cursorPos >= len(displayValue) {
				content = displayValue + lipgloss.NewStyle().
					Background(t.Primary()).
					Render(" ")
			} else {
				content = displayValue[:i.cursorPos] +
					lipgloss.NewStyle().
						Background(t.Primary()).
						Foreground(t.Surface()).
						Render(string(displayValue[i.cursorPos])) +
					displayValue[i.cursorPos+1:]
			}
		} else {
			content = displayValue
		}
	}

	result.WriteString(inputStyle.Render(content))

	// Hint or error
	if i.validated && !i.valid && i.errorMessage != "" {
		result.WriteString("\n")
		errorStyle := lipgloss.NewStyle().Foreground(t.Error())
		result.WriteString(errorStyle.Render("✗ " + i.errorMessage))
	} else if i.hint != "" {
		result.WriteString("\n")
		hintStyle := lipgloss.NewStyle().Foreground(t.TextMuted())
		result.WriteString(hintStyle.Render(i.hint))
	}

	return result.String()
}

// PasswordInput creates a password input
func PasswordInput(label string) *Input {
	return NewInput().
		Label(label).
		Type(InputTypePassword).
		Placeholder("Enter password...")
}

// TextInput creates a text input
func TextInput(label string) *Input {
	return NewInput().
		Label(label).
		Type(InputTypeText)
}

// NumberInput creates a number input
func NumberInput(label string) *Input {
	return NewInput().
		Label(label).
		Type(InputTypeNumber)
}

// RequiredValidator returns a validator that checks for non-empty value
func RequiredValidator(fieldName string) func(string) (bool, string) {
	return func(v string) (bool, string) {
		if strings.TrimSpace(v) == "" {
			return false, fieldName + " is required"
		}
		return true, ""
	}
}

// MinLengthValidator returns a validator that checks minimum length
func MinLengthValidator(min int) func(string) (bool, string) {
	return func(v string) (bool, string) {
		if len(v) < min {
			return false, "Must be at least " + string(rune('0'+min)) + " characters"
		}
		return true, ""
	}
}

// APIKeyValidator returns a validator for API keys
func APIKeyValidator(prefix string) func(string) (bool, string) {
	return func(v string) (bool, string) {
		v = strings.TrimSpace(v)
		if v == "" {
			return false, "API key is required"
		}
		if prefix != "" && !strings.HasPrefix(v, prefix) {
			return false, "API key should start with " + prefix
		}
		if len(v) < 20 {
			return false, "API key seems too short"
		}
		return true, ""
	}
}
