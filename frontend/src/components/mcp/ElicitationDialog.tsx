import React, { useCallback, useMemo, useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import SendIcon from '@mui/icons-material/Send'
import {
  Alert,
  Box,
  Button,
  Checkbox,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControl,
  FormControlLabel,
  FormHelperText,
  InputLabel,
  Link,
  MenuItem,
  Select,
  TextField,
  Typography
} from '@mui/material'
import { GameDialog } from '../game'
import type { ElicitationRequest, ElicitationResult, JSONSchema, JSONSchemaProperty } from '../../types/mcp'
/**
 * ElicitationDialog - MCP 2025-11-25 Elicitation Component
 *
 * Renders server-driven input collection dialogs.
 * Supports two modes:
 * - Form mode: Dynamic JSON Schema form rendering
 * - URL mode: External URL redirect (OAuth, sensitive data)
 */



// =============================================================================
// Types
// =============================================================================

export interface ElicitationDialogProps {
  /** The elicitation request from the server */
  elicitation: ElicitationRequest
  /** Whether the dialog is open */
  open: boolean
  /** Loading state during submission */
  isSubmitting?: boolean
  /** Error message to display */
  error?: string
  /** Callback when form is submitted */
  onSubmit: (data: Record<string, unknown>) => void
  /** Callback when dialog is cancelled */
  onCancel: () => void
  /** Callback when URL mode redirect completes */
  onUrlComplete?: () => void
}

interface FormFieldProps {
  name: string
  property: JSONSchemaProperty
  value: unknown
  onChange: (name: string, value: unknown) => void
  required: boolean
  error?: string
}

// =============================================================================
// Form Field Component
// =============================================================================

const FormField: React.FC<FormFieldProps> = ({
  name,
  property,
  value,
  onChange,
  required,
  error,
}) => {
  const label = property.title || name
  const helperText = error || property.description

  // Handle different field types
  switch (property.type) {
    case 'boolean':
      return (
        <FormControlLabel
          control={
            <Checkbox
              checked={Boolean(value)}
              onChange={(e) => onChange(name, e.target.checked)}
            />
          }
          label={label}
        />
      )

    case 'integer':
    case 'number':
      return (
        <TextField
          fullWidth
          type="number"
          label={label}
          value={value ?? ''}
          onChange={(e) => {
            const num = property.type === 'integer'
              ? parseInt(e.target.value, 10)
              : parseFloat(e.target.value)
            onChange(name, isNaN(num) ? undefined : num)
          }}
          required={required}
          error={!!error}
          helperText={helperText}
          inputProps={{
            min: property.minimum,
            max: property.maximum,
          }}
          sx={{ mb: 2 }}
        />
      )

    case 'string':
      // Enum -> Select
      if (property.enum) {
        return (
          <FormControl fullWidth sx={{ mb: 2 }} error={!!error}>
            <InputLabel required={required}>{label}</InputLabel>
            <Select
              value={value ?? ''}
              label={label}
              onChange={(e) => onChange(name, e.target.value)}
            >
              {property.enum.map((option) => (
                <MenuItem key={String(option)} value={option}>
                  {String(option)}
                </MenuItem>
              ))}
            </Select>
            {helperText && <FormHelperText>{helperText}</FormHelperText>}
          </FormControl>
        )
      }

      // Password format
      if (property.format === 'password') {
        return (
          <TextField
            fullWidth
            type="password"
            label={label}
            value={value ?? ''}
            onChange={(e) => onChange(name, e.target.value)}
            required={required}
            error={!!error}
            helperText={helperText}
            inputProps={{
              minLength: property.minLength,
              maxLength: property.maxLength,
            }}
            sx={{ mb: 2 }}
          />
        )
      }

      // Email format
      if (property.format === 'email') {
        return (
          <TextField
            fullWidth
            type="email"
            label={label}
            value={value ?? ''}
            onChange={(e) => onChange(name, e.target.value)}
            required={required}
            error={!!error}
            helperText={helperText}
            sx={{ mb: 2 }}
          />
        )
      }

      // Date format
      if (property.format === 'date' || property.format === 'date-time') {
        return (
          <TextField
            fullWidth
            type={property.format === 'date' ? 'date' : 'datetime-local'}
            label={label}
            value={value ?? ''}
            onChange={(e) => onChange(name, e.target.value)}
            required={required}
            error={!!error}
            helperText={helperText}
            InputLabelProps={{ shrink: true }}
            sx={{ mb: 2 }}
          />
        )
      }

      // URL format
      if (property.format === 'uri') {
        return (
          <TextField
            fullWidth
            type="url"
            label={label}
            value={value ?? ''}
            onChange={(e) => onChange(name, e.target.value)}
            required={required}
            error={!!error}
            helperText={helperText}
            sx={{ mb: 2 }}
          />
        )
      }

      // Default text field
      return (
        <TextField
          fullWidth
          label={label}
          value={value ?? ''}
          onChange={(e) => onChange(name, e.target.value)}
          required={required}
          error={!!error}
          helperText={helperText}
          inputProps={{
            minLength: property.minLength,
            maxLength: property.maxLength,
            pattern: property.pattern,
          }}
          multiline={!property.maxLength || property.maxLength > 100}
          rows={property.maxLength && property.maxLength > 100 ? 3 : 1}
          sx={{ mb: 2 }}
        />
      )

    case 'array':
      // Simple text input for arrays (comma-separated)
      return (
        <TextField
          fullWidth
          label={`${label} (comma-separated)`}
          value={Array.isArray(value) ? value.join(', ') : ''}
          onChange={(e) => {
            const items = e.target.value
              .split(',')
              .map((s) => s.trim())
              .filter(Boolean)
            onChange(name, items.length > 0 ? items : undefined)
          }}
          required={required}
          error={!!error}
          helperText={helperText}
          sx={{ mb: 2 }}
        />
      )

    default:
      return (
        <TextField
          fullWidth
          label={label}
          value={String(value ?? '')}
          onChange={(e) => onChange(name, e.target.value)}
          required={required}
          error={!!error}
          helperText={helperText}
          sx={{ mb: 2 }}
        />
      )
  }
}

// =============================================================================
// Form Mode Component
// =============================================================================

interface FormModeContentProps {
  schema: JSONSchema
  formData: Record<string, unknown>
  errors: Record<string, string>
  onChange: (name: string, value: unknown) => void
}

const FormModeContent: React.FC<FormModeContentProps> = ({
  schema,
  formData,
  errors,
  onChange,
}) => {
  const properties = schema.properties || {}
  const requiredFields = schema.required || []

  return (
    <Box>
      {Object.entries(properties).map(([name, property]) => (
        <FormField
          key={name}
          name={name}
          property={property}
          value={formData[name]}
          onChange={onChange}
          required={requiredFields.includes(name)}
          error={errors[name]}
        />
      ))}
    </Box>
  )
}

// =============================================================================
// URL Mode Component
// =============================================================================

interface UrlModeContentProps {
  url: string
  title?: string
  onComplete?: () => void
}

const UrlModeContent: React.FC<UrlModeContentProps> = ({
  url,
  title,
  onComplete,
}) => {
  const [redirected, setRedirected] = useState(false)

  const handleOpenUrl = useCallback(() => {
    window.open(url, '_blank', 'noopener,noreferrer')
    setRedirected(true)
  }, [url])

  return (
    <Box textAlign="center" py={2}>
      <Typography variant="body1" gutterBottom>
        {title || 'Please complete the action in the external window.'}
      </Typography>

      <Box my={3}>
        <Button
          variant="contained"
          color="primary"
          size="large"
          startIcon={<OpenInNewIcon />}
          onClick={handleOpenUrl}
        >
          Open External Page
        </Button>
      </Box>

      <Typography variant="body2" color="text.secondary">
        <Link href={url} target="_blank" rel="noopener noreferrer">
          {url.length > 60 ? `${url.substring(0, 60)}...` : url}
        </Link>
      </Typography>

      {redirected && (
        <Box mt={3}>
          <Divider sx={{ my: 2 }} />
          <Typography variant="body2" gutterBottom>
            Completed the action in the external window?
          </Typography>
          <Button
            variant="outlined"
            color="primary"
            onClick={onComplete}
            sx={{ mt: 1 }}
          >
            I've Completed It
          </Button>
        </Box>
      )}
    </Box>
  )
}

// =============================================================================
// Main Component
// =============================================================================

export const ElicitationDialog: React.FC<ElicitationDialogProps> = ({
  elicitation,
  open,
  isSubmitting = false,
  error,
  onSubmit,
  onCancel,
  onUrlComplete,
}) => {
  const [formData, setFormData] = useState<Record<string, unknown>>({})
  const [validationErrors, setValidationErrors] = useState<
    Record<string, string>
  >({})

  // Handle field changes
  const handleFieldChange = useCallback((name: string, value: unknown) => {
    setFormData((prev) => ({ ...prev, [name]: value }))
    // Clear validation error for this field
    setValidationErrors((prev) => {
      const next = { ...prev }
      delete next[name]
      return next
    })
  }, [])

  // Validate form data
  const validate = useCallback((): boolean => {
    if (elicitation.mode !== 'form' || !elicitation.schema) {
      return true
    }

    const errors: Record<string, string> = {}
    const schema = elicitation.schema
    const requiredFields = schema.required || []
    const properties = schema.properties || {}

    for (const fieldName of requiredFields) {
      const value = formData[fieldName]
      if (value === undefined || value === null || value === '') {
        errors[fieldName] = 'This field is required'
      }
    }

    // Validate field constraints
    for (const [name, property] of Object.entries(properties)) {
      const value = formData[name]
      if (value === undefined || value === null) continue

      if (property.type === 'string' && typeof value === 'string') {
        if (property.minLength && value.length < property.minLength) {
          errors[name] = `Minimum ${property.minLength} characters required`
        }
        if (property.maxLength && value.length > property.maxLength) {
          errors[name] = `Maximum ${property.maxLength} characters allowed`
        }
        if (property.pattern) {
          const regex = new RegExp(property.pattern)
          if (!regex.test(value)) {
            errors[name] = 'Invalid format'
          }
        }
        if (property.format === 'email') {
          const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
          if (!emailRegex.test(value)) {
            errors[name] = 'Invalid email address'
          }
        }
      }

      if (
        (property.type === 'number' || property.type === 'integer') &&
        typeof value === 'number'
      ) {
        if (property.minimum !== undefined && value < property.minimum) {
          errors[name] = `Minimum value is ${property.minimum}`
        }
        if (property.maximum !== undefined && value > property.maximum) {
          errors[name] = `Maximum value is ${property.maximum}`
        }
      }
    }

    setValidationErrors(errors)
    return Object.keys(errors).length === 0
  }, [elicitation, formData])

  // Handle form submission
  const handleSubmit = useCallback(() => {
    if (validate()) {
      onSubmit(formData)
    }
  }, [validate, onSubmit, formData])

  // Handle URL mode completion
  const handleUrlComplete = useCallback(() => {
    onUrlComplete?.()
    onCancel() // Close the dialog
  }, [onUrlComplete, onCancel])

  // Determine if form is valid (for button state)
  const isFormValid = useMemo(() => {
    if (elicitation.mode !== 'form' || !elicitation.schema) return true

    const requiredFields = elicitation.schema.required || []
    for (const field of requiredFields) {
      const value = formData[field]
      if (value === undefined || value === null || value === '') {
        return false
      }
    }
    return true
  }, [elicitation, formData])

  return (
    <GameDialog compat
      open={open}
      onClose={onCancel}
      maxWidth="sm"
      fullWidth
      aria-labelledby="elicitation-dialog-title"
    >
      <DialogTitle id="elicitation-dialog-title">
        {elicitation.title || 'Input Required'}
      </DialogTitle>

      <DialogContent>
        {elicitation.description && (
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            {elicitation.description}
          </Typography>
        )}

        {error && (
          <Alert severity="error" sx={{ mb: 2 }}>
            {error}
          </Alert>
        )}

        {elicitation.mode === 'form' && elicitation.schema && (
          <FormModeContent
            schema={elicitation.schema}
            formData={formData}
            errors={validationErrors}
            onChange={handleFieldChange}
          />
        )}

        {elicitation.mode === 'url' && elicitation.url && (
          <UrlModeContent
            url={elicitation.url}
            title={elicitation.title}
            onComplete={handleUrlComplete}
          />
        )}
      </DialogContent>

      <DialogActions>
        <Button
          onClick={onCancel}
          disabled={isSubmitting}
          startIcon={<CloseIcon />}
        >
          Cancel
        </Button>

        {elicitation.mode === 'form' && (
          <Button
            onClick={handleSubmit}
            variant="contained"
            color="primary"
            disabled={isSubmitting || !isFormValid}
            startIcon={
              isSubmitting ? <CircularProgress size={16} /> : <SendIcon />
            }
          >
            {isSubmitting ? 'Submitting...' : 'Submit'}
          </Button>
        )}
      </DialogActions>
    </GameDialog>
  )
}

export default ElicitationDialog
