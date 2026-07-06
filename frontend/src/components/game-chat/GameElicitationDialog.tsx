import React, { useCallback, useMemo, useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import ExternalLinkIcon from '@mui/icons-material/OpenInNew'
import {
  Box,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  FormHelperText,
  FormLabel,
  IconButton,
  MenuItem,
  Select,
  TextField,
  Typography,
  styled
} from '@mui/material'
import { motion } from 'framer-motion'
import type { ElicitationMode, ElicitationRequest, JSONSchemaProperty } from '../../types/mcp'
import { GameButton, GameDialog } from '../game'
/**
 * GameElicitationDialog Component
 *
 * Game-styled dialog for MCP elicitation requests.
 * Renders JSON Schema forms with game theme styling.
 * Supports form mode (structured input) and URL mode (OAuth redirects).
 */



// =============================================================================
// TYPES
// =============================================================================

export interface GameElicitationDialogProps {
  /** Whether the dialog is open */
  open: boolean
  /** Elicitation request data */
  request?: ElicitationRequest | null
  /** Called when form is submitted */
  onSubmit: (data: Record<string, any>) => void
  /** Called when dialog is cancelled */
  onCancel: () => void
  /** Loading state */
  isLoading?: boolean
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const StyledDialog = styled(Dialog)({
  '& .MuiDialog-paper': {
    background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.98))',
    border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
    borderRadius: '12px',
    maxWidth: '500px',
    width: '100%',
    boxShadow: '0 0 40px var(--game-primary-glow, rgba(0, 240, 255, 0.15))',
  },
})

const DialogHeader = styled(DialogTitle)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  padding: '16px 20px',
  borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  color: 'var(--game-text-primary, #ffffff)',
  fontFamily: 'var(--game-font-heading)',
})

const DialogBody = styled(DialogContent)({
  padding: '20px',
  display: 'flex',
  flexDirection: 'column',
  gap: '16px',
  '&::-webkit-scrollbar': {
    width: '8px',
  },
  '&::-webkit-scrollbar-track': {
    background: 'transparent',
  },
  '&::-webkit-scrollbar-thumb': {
    background: 'var(--game-border-medium, rgba(0, 240, 255, 0.3))',
    borderRadius: '4px',
  },
})

const DialogFooter = styled(DialogActions)({
  padding: '16px 20px',
  borderTop: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  gap: '12px',
})

const FieldLabel = styled(FormLabel)({
  fontSize: '0.85rem',
  fontWeight: 600,
  color: 'var(--game-text-primary, #ffffff)',
  fontFamily: 'var(--game-font-heading)',
  marginBottom: '6px',
  display: 'block',
  '&.Mui-focused': {
    color: 'var(--game-primary, #00f0ff)',
  },
})

const StyledTextField = styled(TextField)({
  '& .MuiOutlinedInput-root': {
    background: 'rgba(0, 0, 0, 0.3)',
    borderRadius: '8px',
    fontFamily: 'var(--game-font-body)',
    color: 'var(--game-text-primary, #ffffff)',
    '& fieldset': {
      borderColor: 'var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
    },
    '&:hover fieldset': {
      borderColor: 'var(--game-border-medium, rgba(0, 240, 255, 0.3))',
    },
    '&.Mui-focused fieldset': {
      borderColor: 'var(--game-primary, #00f0ff)',
    },
  },
  '& .MuiInputBase-input': {
    padding: '12px 14px',
  },
  '& .MuiFormHelperText-root': {
    color: 'var(--game-text-muted, #64748b)',
    fontFamily: 'var(--game-font-body)',
    marginLeft: 0,
  },
})

const StyledSelect = styled(Select)({
  background: 'rgba(0, 0, 0, 0.3)',
  borderRadius: '8px',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-primary, #ffffff)',
  '& .MuiOutlinedInput-notchedOutline': {
    borderColor: 'var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
  },
  '&:hover .MuiOutlinedInput-notchedOutline': {
    borderColor: 'var(--game-border-medium, rgba(0, 240, 255, 0.3))',
  },
  '&.Mui-focused .MuiOutlinedInput-notchedOutline': {
    borderColor: 'var(--game-primary, #00f0ff)',
  },
  '& .MuiSelect-icon': {
    color: 'var(--game-text-muted, #64748b)',
  },
})

const StyledMenuItem = styled(MenuItem)({
  fontFamily: 'var(--game-font-body)',
  '&:hover': {
    background: 'rgba(0, 240, 255, 0.1)',
  },
  '&.Mui-selected': {
    background: 'rgba(0, 240, 255, 0.15)',
    '&:hover': {
      background: 'rgba(0, 240, 255, 0.2)',
    },
  },
})

const StyledCheckbox = styled(Checkbox)({
  color: 'var(--game-border-medium, rgba(0, 240, 255, 0.3))',
  '&.Mui-checked': {
    color: 'var(--game-primary, #00f0ff)',
  },
})

const URLModeContainer = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  gap: '16px',
  padding: '24px 16px',
  textAlign: 'center',
})

const URLModeText = styled(Typography)({
  color: 'var(--game-text-secondary, #a0aec0)',
  fontFamily: 'var(--game-font-body)',
  lineHeight: 1.6,
})

const RequiredStar = styled('span')({
  color: 'var(--game-error, #ff5252)',
  marginLeft: '2px',
})

// =============================================================================
// HELPER FUNCTIONS
// =============================================================================

function getDefaultValue(schema: JSONSchemaProperty): any {
  if (schema.default !== undefined) return schema.default
  switch (schema.type) {
    case 'string':
      return ''
    case 'number':
    case 'integer':
      return schema.minimum ?? 0
    case 'boolean':
      return false
    case 'array':
      return []
    default:
      return ''
  }
}

function validateField(value: any, schema: JSONSchemaProperty, required: boolean): string | null {
  if (required && (value === '' || value === null || value === undefined)) {
    return 'This field is required'
  }

  if (schema.type === 'string' && typeof value === 'string') {
    if (schema.minLength && value.length < schema.minLength) {
      return `Minimum ${schema.minLength} characters required`
    }
    if (schema.maxLength && value.length > schema.maxLength) {
      return `Maximum ${schema.maxLength} characters allowed`
    }
    if (schema.pattern) {
      const regex = new RegExp(schema.pattern)
      if (!regex.test(value)) {
        return 'Invalid format'
      }
    }
  }

  if ((schema.type === 'number' || schema.type === 'integer') && typeof value === 'number') {
    if (schema.minimum !== undefined && value < schema.minimum) {
      return `Minimum value is ${schema.minimum}`
    }
    if (schema.maximum !== undefined && value > schema.maximum) {
      return `Maximum value is ${schema.maximum}`
    }
  }

  return null
}

// =============================================================================
// FORM FIELD COMPONENT
// =============================================================================

interface FormFieldProps {
  name: string
  schema: JSONSchemaProperty
  value: any
  onChange: (value: any) => void
  error?: string | null
  required?: boolean
}

function FormField({ name, schema, value, onChange, error, required = false }: FormFieldProps) {
  const label = schema.title || name

  // Enum field - render as select
  if (schema.enum && Array.isArray(schema.enum)) {
    return (
      <FormControl fullWidth error={!!error}>
        <FieldLabel>
          {label}
          {required && <RequiredStar>*</RequiredStar>}
        </FieldLabel>
        <StyledSelect
          value={value}
          onChange={(e) => onChange(e.target.value)}
          displayEmpty
        >
          <StyledMenuItem value="">
            <em>Select...</em>
          </StyledMenuItem>
          {schema.enum.map((option) => (
            <StyledMenuItem key={option} value={option}>
              {option}
            </StyledMenuItem>
          ))}
        </StyledSelect>
        {(error || schema.description) && (
          <FormHelperText sx={{ color: error ? 'var(--game-error)' : 'var(--game-text-muted)' }}>
            {error || schema.description}
          </FormHelperText>
        )}
      </FormControl>
    )
  }

  // Boolean field - render as checkbox
  if (schema.type === 'boolean') {
    return (
      <FormControl fullWidth error={!!error}>
        <FormControlLabel
          control={
            <StyledCheckbox
              checked={!!value}
              onChange={(e) => onChange(e.target.checked)}
            />
          }
          label={
            <Typography sx={{ color: 'var(--game-text-primary)', fontFamily: 'var(--game-font-body)' }}>
              {label}
              {required && <RequiredStar>*</RequiredStar>}
            </Typography>
          }
        />
        {(error || schema.description) && (
          <FormHelperText sx={{ color: error ? 'var(--game-error)' : 'var(--game-text-muted)' }}>
            {error || schema.description}
          </FormHelperText>
        )}
      </FormControl>
    )
  }

  // Number field
  if (schema.type === 'number' || schema.type === 'integer') {
    return (
      <FormControl fullWidth error={!!error}>
        <FieldLabel>
          {label}
          {required && <RequiredStar>*</RequiredStar>}
        </FieldLabel>
        <StyledTextField
          type="number"
          value={value}
          onChange={(e) => onChange(Number(e.target.value))}
          inputProps={{
            min: schema.minimum,
            max: schema.maximum,
            step: schema.type === 'integer' ? 1 : 'any',
          }}
          error={!!error}
          helperText={error || schema.description}
          fullWidth
        />
      </FormControl>
    )
  }

  // Default: text field. JSONSchemaProperty['format'] is restricted to URI/email/
  // date/etc — 'textarea' isn't a real format. Use a long maxLength as the
  // multiline heuristic instead.
  const isMultiline = (schema.maxLength ?? 0) > 200

  return (
    <FormControl fullWidth error={!!error}>
      <FieldLabel>
        {label}
        {required && <RequiredStar>*</RequiredStar>}
      </FieldLabel>
      <StyledTextField
        type={schema.format === 'email' ? 'email' : schema.format === 'password' ? 'password' : 'text'}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        multiline={isMultiline}
        rows={isMultiline ? 4 : undefined}
        placeholder={schema.description || `Enter ${label.toLowerCase()}...`}
        error={!!error}
        helperText={error || schema.description}
        fullWidth
        inputProps={{
          maxLength: schema.maxLength,
        }}
      />
    </FormControl>
  )
}

// =============================================================================
// MAIN COMPONENT
// =============================================================================

export function GameElicitationDialog({
  open,
  request,
  onSubmit,
  onCancel,
  isLoading = false,
}: GameElicitationDialogProps) {
  // Form state
  const [formData, setFormData] = useState<Record<string, any>>({})
  const [errors, setErrors] = useState<Record<string, string>>({})

  // Initialize form data when request changes
  React.useEffect(() => {
    if (request?.schema?.properties) {
      const initialData: Record<string, any> = {}
      Object.entries(request.schema.properties).forEach(([key, schema]) => {
        initialData[key] = getDefaultValue(schema as JSONSchemaProperty)
      })
      setFormData(initialData)
      setErrors({})
    }
  }, [request])

  // Field properties from schema
  const fields = useMemo(() => {
    if (!request?.schema?.properties) return []
    return Object.entries(request.schema.properties).map(([key, schema]) => ({
      key,
      schema: schema as JSONSchemaProperty,
      required: request.schema?.required?.includes(key) ?? false,
    }))
  }, [request])

  // Handle field change
  const handleFieldChange = useCallback((key: string, value: any) => {
    setFormData(prev => ({ ...prev, [key]: value }))
    // Clear error on change
    setErrors(prev => {
      const next = { ...prev }
      delete next[key]
      return next
    })
  }, [])

  // Validate form
  const validateForm = useCallback((): boolean => {
    if (!request?.schema?.properties) return true

    const newErrors: Record<string, string> = {}

    fields.forEach(({ key, schema, required }) => {
      const value = formData[key]
      const error = validateField(value, schema, required)
      if (error) {
        newErrors[key] = error
      }
    })

    setErrors(newErrors)
    return Object.keys(newErrors).length === 0
  }, [formData, fields, request])

  // Handle submit
  const handleSubmit = useCallback(() => {
    if (validateForm()) {
      onSubmit(formData)
    }
  }, [formData, validateForm, onSubmit])

  // Handle URL mode
  const handleOpenURL = useCallback(() => {
    if (request?.url) {
      window.open(request.url, '_blank', 'noopener,noreferrer')
    }
  }, [request?.url])

  if (!request) return null

  const isURLMode = request.mode === 'url'

  return (
    <StyledDialog
      open={open}
      onClose={onCancel}
      maxWidth="sm"
      fullWidth
    >
      <DialogHeader>
        <Typography variant="h6" sx={{ fontWeight: 600 }}>
          {request.title || 'Input Required'}
        </Typography>
        <IconButton
          onClick={onCancel}
          sx={{ color: 'var(--game-text-muted)' }}
        >
          <CloseIcon />
        </IconButton>
      </DialogHeader>

      <DialogBody>
        {request.description && (
          <Typography
            sx={{
              color: 'var(--game-text-secondary)',
              fontFamily: 'var(--game-font-body)',
              lineHeight: 1.6,
              mb: 1,
            }}
          >
            {request.description}
          </Typography>
        )}

        {isURLMode ? (
          <URLModeContainer>
            <URLModeText>
              This action requires you to complete authorization in a separate window.
            </URLModeText>
            <GameButton
              variant="primary"
              onClick={handleOpenURL}
              endIcon={<ExternalLinkIcon />}
            >
              Open Authorization Page
            </GameButton>
            <URLModeText sx={{ fontSize: '0.8rem', opacity: 0.7 }}>
              After completing authorization, return to this window and click "Done".
            </URLModeText>
          </URLModeContainer>
        ) : (
          fields.map(({ key, schema, required }) => (
            <FormField
              key={key}
              name={key}
              schema={schema}
              value={formData[key]}
              onChange={(value) => handleFieldChange(key, value)}
              error={errors[key]}
              required={required}
            />
          ))
        )}
      </DialogBody>

      <DialogFooter>
        <GameButton
          variant="ghost"
          onClick={onCancel}
          disabled={isLoading}
        >
          Cancel
        </GameButton>
        <GameButton
          variant="primary"
          onClick={isURLMode ? onCancel : handleSubmit}
          loading={isLoading}
        >
          {isURLMode ? 'Done' : 'Submit'}
        </GameButton>
      </DialogFooter>
    </StyledDialog>
  )
}

export default GameElicitationDialog
