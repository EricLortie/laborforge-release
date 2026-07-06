// Package domain contains core domain types and interfaces
package domain

import "fmt"

// ErrorCode represents error categories
type ErrorCode string

const (
	ErrCodeConfig     ErrorCode = "CONFIG"
	ErrCodeProvider   ErrorCode = "PROVIDER"
	ErrCodeNetwork    ErrorCode = "NETWORK"
	ErrCodeDocker     ErrorCode = "DOCKER"
	ErrCodeValidation ErrorCode = "VALIDATION"
	ErrCodeInternal   ErrorCode = "INTERNAL"
	ErrCodeNotFound   ErrorCode = "NOT_FOUND"
	ErrCodeAuth       ErrorCode = "AUTH"
)

// Error is a structured domain error
type Error struct {
	Code    ErrorCode
	Message string
	Cause   error
	Details map[string]any
}

// Error implements the error interface
func (e *Error) Error() string {
	if e.Cause != nil {
		return fmt.Sprintf("[%s] %s: %v", e.Code, e.Message, e.Cause)
	}
	return fmt.Sprintf("[%s] %s", e.Code, e.Message)
}

// Unwrap returns the underlying error
func (e *Error) Unwrap() error {
	return e.Cause
}

// WithDetails adds details to the error
func (e *Error) WithDetails(key string, value any) *Error {
	if e.Details == nil {
		e.Details = make(map[string]any)
	}
	e.Details[key] = value
	return e
}

// Error constructors

// NewError creates a new domain error
func NewError(code ErrorCode, message string, cause error) *Error {
	return &Error{Code: code, Message: message, Cause: cause}
}

// ConfigError creates a configuration error
func ConfigError(message string, cause error) *Error {
	return NewError(ErrCodeConfig, message, cause)
}

// ProviderError creates a provider error
func ProviderError(message string, cause error) *Error {
	return NewError(ErrCodeProvider, message, cause)
}

// NetworkError creates a network error
func NetworkError(message string, cause error) *Error {
	return NewError(ErrCodeNetwork, message, cause)
}

// DockerError creates a Docker error
func DockerError(message string, cause error) *Error {
	return NewError(ErrCodeDocker, message, cause)
}

// ValidationError creates a validation error
func ValidationError(message string, cause error) *Error {
	return NewError(ErrCodeValidation, message, cause)
}

// InternalError creates an internal error
func InternalError(message string, cause error) *Error {
	return NewError(ErrCodeInternal, message, cause)
}

// NotFoundError creates a not found error
func NotFoundError(message string, cause error) *Error {
	return NewError(ErrCodeNotFound, message, cause)
}

// AuthError creates an authentication error
func AuthError(message string, cause error) *Error {
	return NewError(ErrCodeAuth, message, cause)
}

// IsErrorCode checks if an error has a specific code
func IsErrorCode(err error, code ErrorCode) bool {
	if e, ok := err.(*Error); ok {
		return e.Code == code
	}
	return false
}
