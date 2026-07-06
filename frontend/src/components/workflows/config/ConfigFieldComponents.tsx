import React from 'react'
import LockIcon from '@mui/icons-material/Lock'
import {
  Autocomplete,
  Box,
  FormControl,
  FormHelperText,
  InputAdornment,
  InputLabel,
  MenuItem,
  OutlinedInput,
  Select,
  TextField,
  Typography,
  alpha
} from '@mui/material'
import { Control, Controller, FieldError } from 'react-hook-form'
import type { NodeConfigField } from '../../../types/workflows'
import { GameSwitch } from '../../game/GameSwitch'
import { GameTextArea } from '../../game/GameTextArea'
import type { FieldLockConfig } from './FieldLockingLogic'
import { GameChip, GameTooltip } from '../../game'
/**
 * Configuration Field Components
 * 
 * Reusable form field components for the workflow configuration panel.
 * Each component handles a specific field type from the node configuration schema.
 * 
 * Following React Hook Form best practices:
 * - Controlled components with register/Controller
 * - Built-in validation
 * - Error display
 * - Accessibility
 */

// ─── Base Field Props ───────────────────────────────────────────────

interface BaseFieldProps {
  name: string;
  field: NodeConfigField;
  control: Control<any>;
  error?: FieldError;
  lockConfig?: FieldLockConfig;  // Lock configuration for system workflows
}

// ─── String Field ───────────────────────────────────────────────────

export const StringField: React.FC<BaseFieldProps> = ({
  name,
  field,
  control,
  error,
  lockConfig,
}) => {
  const isLocked = lockConfig?.isLocked ?? false;
  
  return (
    <Controller
      name={name}
      control={control}
      rules={{
        required: field.required ? `${field.label} is required` : false,
      }}
      render={({ field: { onChange, value } }) => (
        <GameTooltip 
          title={isLocked ? lockConfig?.reason || 'This field is locked in system workflows' : ''} 
          placement="top"
          arrow
        >
          <TextField
            fullWidth
            label={field.label}
            value={value || ''}
            onChange={onChange}
            error={!!error}
            helperText={
              isLocked 
                ? `🔒 ${lockConfig?.reason || 'Locked in system workflows'}`
                : (error?.message || field.description)
            }
            placeholder={field.placeholder}
            size="small"
            disabled={isLocked}
            InputProps={isLocked ? {
              readOnly: true,
              endAdornment: (
                <InputAdornment position="end">
                  <LockIcon fontSize="small" color="action" />
                </InputAdornment>
              ),
            } : undefined}
            sx={isLocked ? {
              '& .MuiInputBase-root': {
                bgcolor: (theme) => alpha(theme.palette.action.hover, 0.05),
              },
            } : undefined}
          />
        </GameTooltip>
      )}
    />
  );
};

// ─── Textarea Field ─────────────────────────────────────────────────

export const TextareaField: React.FC<BaseFieldProps> = ({
  name,
  field,
  control,
  error,
  lockConfig,
}) => {
  const isLocked = lockConfig?.isLocked ?? false;

  return (
    <Controller
      name={name}
      control={control}
      rules={{
        required: field.required ? `${field.label} is required` : false,
      }}
      render={({ field: { onChange, value } }) => (
        <GameTooltip
          title={isLocked ? lockConfig?.reason || 'This field is locked in system workflows' : ''}
          placement="top"
          arrow
        >
          <Box>
            <GameTextArea
              label={field.label}
              value={value || ''}
              onChange={onChange}
              error={!!error}
              helperText={
                isLocked
                  ? `🔒 ${lockConfig?.reason || 'Locked in system workflows'}`
                  : (error?.message || field.description)
              }
              placeholder={field.placeholder}
              disabled={isLocked}
              rows={4}
              size="md"
              glowColor="var(--game-primary)"
              resize="vertical"
              agentId={`workflow-field-${name}`}
              sx={{
                '& .MuiInputBase-input': {
                  fontFamily: 'monospace',
                  fontSize: '0.875rem',
                },
                ...(isLocked && {
                  '& .MuiInputBase-root': {
                    bgcolor: (theme: any) => alpha(theme.palette.action.hover, 0.05),
                  },
                }),
              }}
            />
          </Box>
        </GameTooltip>
      )}
    />
  );
};

// ─── Number Field ───────────────────────────────────────────────────

export const NumberField: React.FC<BaseFieldProps> = ({
  name,
  field,
  control,
  error,
}) => {
  return (
    <Controller
      name={name}
      control={control}
      rules={{
        required: field.required ? `${field.label} is required` : false,
        min: field.min !== undefined ? {
          value: field.min,
          message: `Minimum value is ${field.min}`,
        } : undefined,
        max: field.max !== undefined ? {
          value: field.max,
          message: `Maximum value is ${field.max}`,
        } : undefined,
      }}
      render={({ field: { onChange, value } }) => (
        <TextField
          fullWidth
          type="number"
          label={field.label}
          value={value ?? field.default ?? ''}
          onChange={(e) => onChange(e.target.value ? Number(e.target.value) : undefined)}
          error={!!error}
          helperText={error?.message || field.description}
          placeholder={field.placeholder}
          size="small"
          inputProps={{
            min: field.min,
            max: field.max,
            step: field.step || 1,
          }}
        />
      )}
    />
  );
};

// ─── Boolean Field ──────────────────────────────────────────────────

export const BooleanField: React.FC<BaseFieldProps> = ({
  name,
  field,
  control,
  error,
}) => {
  return (
    <Controller
      name={name}
      control={control}
      render={({ field: { onChange, value } }) => (
        <GameSwitch
          checked={value ?? field.default ?? false}
          onChange={(e) => onChange(e.target.checked)}
          label={field.label}
          helperText={error?.message || field.description}
          error={!!error}
          size="md"
          glowColor="var(--game-primary)"
          agentId={`workflow-field-${name}`}
        />
      )}
    />
  );
};

// ─── Select Field ───────────────────────────────────────────────────

export const SelectField: React.FC<BaseFieldProps> = ({
  name,
  field,
  control,
  error,
}) => {
  return (
    <Controller
      name={name}
      control={control}
      rules={{
        required: field.required ? `${field.label} is required` : false,
      }}
      render={({ field: { onChange, value } }) => (
        <FormControl fullWidth size="small" error={!!error}>
          <InputLabel>{field.label}</InputLabel>
          <Select
            value={value ?? field.default ?? ''}
            onChange={onChange}
            label={field.label}
          >
            {field.options?.map((option) => (
              <MenuItem key={option.value} value={option.value}>
                {option.label}
              </MenuItem>
            ))}
          </Select>
          <FormHelperText>
            {error?.message || field.description}
          </FormHelperText>
        </FormControl>
      )}
    />
  );
};

// ─── Multiselect Field ──────────────────────────────────────────────

export const MultiselectField: React.FC<BaseFieldProps> = ({
  name,
  field,
  control,
  error,
}) => {
  return (
    <Controller
      name={name}
      control={control}
      rules={{
        required: field.required ? `${field.label} is required` : false,
      }}
      render={({ field: { onChange, value } }) => (
        <FormControl fullWidth size="small" error={!!error}>
          <InputLabel>{field.label}</InputLabel>
          <Select
            multiple
            value={value || []}
            onChange={onChange}
            input={<OutlinedInput label={field.label} />}
            renderValue={(selected) => (
              <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                {(selected as string[]).map((val) => {
                  const option = field.options?.find((opt) => opt.value === val);
                  return (
                    <GameChip
                      key={val}
                      label={option?.label || val}
                      size="small"
                    />
                  );
                })}
              </Box>
            )}
          >
            {field.options?.map((option) => (
              <MenuItem key={option.value} value={option.value}>
                {option.label}
              </MenuItem>
            ))}
          </Select>
          <FormHelperText>
            {error?.message || field.description}
          </FormHelperText>
        </FormControl>
      )}
    />
  );
};

// ─── JSON Field ─────────────────────────────────────────────────────

export const JSONField: React.FC<BaseFieldProps> = ({
  name,
  field,
  control,
  error,
}) => {
  const [jsonError, setJsonError] = React.useState<string | null>(null);

  return (
    <Controller
      name={name}
      control={control}
      rules={{
        required: field.required ? `${field.label} is required` : false,
        validate: (value) => {
          if (!value) return true;
          try {
            JSON.parse(value);
            return true;
          } catch (e) {
            return 'Invalid JSON format';
          }
        },
      }}
      render={({ field: { onChange, value } }) => (
        <Box>
          <TextField
            fullWidth
            multiline
            rows={6}
            label={field.label}
            value={value || ''}
            onChange={(e) => {
              onChange(e.target.value);
              // Real-time JSON validation
              if (e.target.value) {
                try {
                  JSON.parse(e.target.value);
                  setJsonError(null);
                } catch (err) {
                  setJsonError('Invalid JSON');
                }
              } else {
                setJsonError(null);
              }
            }}
            error={!!error || !!jsonError}
            helperText={error?.message || jsonError || field.description}
            placeholder={field.placeholder}
            size="small"
            sx={{
              '& .MuiInputBase-root': {
                fontFamily: 'monospace',
                fontSize: '0.875rem',
              },
            }}
          />
          {value && !jsonError && !error && (
            <Box
              sx={{
                mt: 1,
                p: 1,
                bgcolor: alpha('#4caf50', 0.1),
                borderRadius: 1,
                borderLeft: 3,
                borderColor: '#4caf50',
              }}
            >
              <Typography variant="caption" color="success.main">
                ✓ Valid JSON
              </Typography>
            </Box>
          )}
        </Box>
      )}
    />
  );
};

// ─── Template Hint Component ────────────────────────────────────────

export const TemplateHint: React.FC<{ show: boolean }> = ({ show }) => {
  if (!show) return null;

  return (
    <Box
      sx={{
        mt: 1,
        p: 1,
        bgcolor: alpha('#2196f3', 0.05),
        borderRadius: 1,
        borderLeft: 3,
        borderColor: '#2196f3',
      }}
    >
      <Typography variant="caption" color="primary">
        <strong>Template Syntax:</strong> Use {`{{state.key}}`} to reference workflow state
      </Typography>
      <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 0.5 }}>
        Example: {`{{state.user_id}}`}, {`{{state.api_response}}`}
      </Typography>
    </Box>
  );
};

// ─── Field Component Mapper ─────────────────────────────────────────

/**
 * Maps field type to appropriate component
 */
export const getFieldComponent = (fieldType: NodeConfigField['type']) => {
  switch (fieldType) {
    case 'string':
      return StringField;
    case 'textarea':
      return TextareaField;
    case 'number':
      return NumberField;
    case 'boolean':
      return BooleanField;
    case 'select':
      return SelectField;
    case 'multiselect':
      return MultiselectField;
    case 'json':
      return JSONField;
    default:
      return StringField;
  }
};
