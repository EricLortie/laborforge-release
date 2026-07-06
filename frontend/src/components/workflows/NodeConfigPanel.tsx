import React, { useEffect, useMemo } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import InfoOutlinedIcon from '@mui/icons-material/InfoOutlined'
import LockIcon from '@mui/icons-material/Lock'
import RestartAltIcon from '@mui/icons-material/RestartAlt'
import SaveIcon from '@mui/icons-material/Save'
import {
  Alert,
  Box,
  Button,
  Divider,
  IconButton,
  Paper,
  Stack,
  Typography,
  alpha
} from '@mui/material'
import { useForm } from 'react-hook-form'
import type { Node } from 'reactflow'
import { getNodeTypeMetadata } from '../../constants/nodeTypes'
import { useEcosystemResources, useWorkflowStore } from '../../stores/workflowStore'
import type { NodeConfigField, WorkflowNodeData } from '../../types/workflows'
import { TemplateHint, getFieldComponent } from './config/ConfigFieldComponents'
import { getFieldLockConfig, hasLockedFields } from './config/FieldLockingLogic'
import { GameChip, GameTooltip } from '../game'
/**
 * Node Configuration Panel
 * 
 * Right sidebar for configuring selected workflow nodes.
 * Dynamically generates forms based on node type metadata.
 * 
 * Features:
 * - Dynamic form generation from schema
 * - Real-time validation
 * - Resource selection (agents, tools, etc.)
 * - Template syntax hints
 * - Save/cancel actions
 */

/**
 * Main Node Configuration Panel Component
 */
export const NodeConfigPanel: React.FC = () => {
  const selectedNode = useWorkflowStore((state) => state.selectedNode);
  const currentWorkflow = useWorkflowStore((state) => state.currentWorkflow);
  const updateNode = useWorkflowStore((state) => state.updateNode);
  const selectNode = useWorkflowStore((state) => state.selectNode);
  const resources = useEcosystemResources();
  
  // Check if this is a system workflow
  const isSystemWorkflow = currentWorkflow?.is_system ?? false;

  // React Hook Form
  const {
    control,
    handleSubmit,
    reset,
    formState: { errors, isDirty },
  } = useForm({
    mode: 'onChange', // Validate on change for real-time feedback
  });

  // Get node metadata
  const metadata = useMemo(() => {
    if (!selectedNode) return null;
    // Node type is at the top level (selectedNode.type), not in data
    return getNodeTypeMetadata(selectedNode.type);
  }, [selectedNode]);

  // Reset form when node selection changes
  useEffect(() => {
    if (selectedNode) {
      reset(selectedNode.data.config || {});
    }
  }, [selectedNode, reset]);

  // Populate options for resource fields
  const getFieldOptions = (fieldKey: string, field: NodeConfigField) => {
    // Agent selection
    if (fieldKey === 'agent_id' || fieldKey === 'agent_ids') {
      return resources.agents.map((agent) => ({
        label: agent.name,
        value: agent.id,
      }));
    }

    // Tool selection
    if (fieldKey === 'tool_name') {
      return resources.tools.map((tool) => ({
        label: tool.name,
        value: tool.id,
      }));
    }

    // File Storage Provider Override (with smart filtering)
    if (fieldKey === 'provider_override' || fieldKey === 'file_provider_override') {
      // Filter to only active providers
      const activeProviders = resources.fileProviders.filter(
        (provider) => provider.is_active
      );
      
      // Find default provider
      const defaultProvider = activeProviders.find((p) => p.is_default);
      
      // Build options
      const options = [
        { 
          label: defaultProvider 
            ? `Use Ecosystem Default (${defaultProvider.name})` 
            : 'Use Ecosystem Default',
          value: '' 
        },
        ...activeProviders.map((provider) => ({
          label: `${provider.name}${provider.is_default ? ' (Default)' : ''}`,
          value: provider.id.toString(),
        })),
      ];
      
      return options;
    }

    // Vector Storage Provider Override (with smart filtering)
    if (fieldKey === 'vector_provider_override') {
      // Filter to only active providers
      const activeProviders = resources.vectorProviders.filter(
        (provider) => provider.is_active
      );
      
      // Find default provider
      const defaultProvider = activeProviders.find((p) => p.is_default);
      
      // Build options
      const options = [
        { 
          label: defaultProvider 
            ? `Use Ecosystem Default (${defaultProvider.name})` 
            : 'Use Ecosystem Default',
          value: '' 
        },
        ...activeProviders.map((provider) => ({
          label: `${provider.name} (${provider.provider_type})${provider.is_default ? ' - Default' : ''}`,
          value: provider.id.toString(),
        })),
      ];
      
      return options;
    }

    // Vector provider selection (without override context)
    if (fieldKey === 'vector_provider_id') {
      return resources.vectorProviders
        .filter((provider) => provider.is_active)
        .map((provider) => ({
          label: `${provider.name} (${provider.provider_type})`,
          value: provider.id,
        }));
    }

    // File provider selection (without override context)
    if (fieldKey === 'file_provider_id') {
      return resources.fileProviders
        .filter((provider) => provider.is_active)
        .map((provider) => ({
          label: provider.name,
          value: provider.id,
        }));
    }

    // Phase 2: Collection selection
    if (fieldKey === 'collection_name') {
      const options = [
        { label: 'All Collections', value: '' },
        ...resources.collections.map((collection) => ({
          label: `${collection.name} (${collection.document_count} docs)`,
          value: collection.name,
        })),
      ];
      return options;
    }

    // Phase 2: Embedding model selection
    if (fieldKey === 'embedding_model') {
      const options = [
        { label: 'Use Ecosystem Default', value: '' },
        ...resources.embeddingModels.map((model) => ({
          label: `${model.name} (${model.provider})`,
          value: model.id,
        })),
      ];
      return options;
    }

    // Phase 2: TTS voice selection
    if (fieldKey === 'voice') {
      const options = resources.ttsVoices.map((voice) => ({
        label: `${voice.name} (${voice.provider})${voice.language ? ` - ${voice.language}` : ''}`,
        value: voice.id,
      }));
      return options;
    }

    // Return original options if no dynamic population needed
    return field.options || [];
  };

  // Handle form submission
  const onSubmit = (data: any) => {
    if (!selectedNode) return;

    // Update node configuration in store
    updateNode(selectedNode.id, {
      config: data,
    });
  };

  // Handle cancel
  const handleCancel = () => {
    selectNode(null);
  };

  // Handle reset
  const handleReset = () => {
    if (selectedNode) {
      reset(selectedNode.data.config || {});
    }
  };

  // No node selected
  if (!selectedNode || !metadata) {
    return (
      <Box
        sx={{
          width: 400,
          height: '100%',
          bgcolor: 'background.default',
          borderLeft: 1,
          borderColor: 'divider',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          p: 3,
        }}
      >
        <Box sx={{ textAlign: 'center' }}>
          <InfoOutlinedIcon sx={{ fontSize: 64, color: 'text.disabled', mb: 2 }} />
          <Typography variant="h6" color="text.secondary">
            No Node Selected
          </Typography>
          <Typography variant="body2" color="text.disabled" sx={{ mt: 1 }}>
            Click on a node to configure it
          </Typography>
        </Box>
      </Box>
    );
  }

  // Check if node has template support
  const hasTemplateSupport = Object.entries(metadata.config_schema).some(
    ([_, field]) =>
      field.placeholder?.includes('{{') ||
      field.description?.toLowerCase().includes('template') ||
      field.description?.toLowerCase().includes('{{')
  );

  return (
    <Box
      sx={{
        width: 400,
        height: '100%',
        bgcolor: 'background.default',
        borderLeft: 1,
        borderColor: 'divider',
        display: 'flex',
        flexDirection: 'column',
        overflow: 'hidden',
      }}
    >
      {/* Header */}
      <Box
        sx={{
          p: 2,
          borderBottom: 1,
          borderColor: 'divider',
          bgcolor: 'background.paper',
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1 }}>
          {/* Node Icon */}
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: 40,
              height: 40,
              borderRadius: 1,
              bgcolor: alpha(metadata.color, 0.1),
              fontSize: '1.5rem',
              flexShrink: 0,
            }}
          >
            {metadata.icon}
          </Box>

          {/* Node Info */}
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <Typography variant="h6" fontWeight="bold">
                {selectedNode.data.label || metadata.label}
              </Typography>
              {isSystemWorkflow && (
                <GameTooltip title="Platform Workflow - Some fields may be locked" arrow>
                  <GameChip
                    icon={<LockIcon sx={{ fontSize: '0.875rem' }} />}
                    label="Platform"
                    size="small"
                    color="warning"
                    variant="outlined"
                    sx={{
                      height: 20,
                      fontSize: '0.7rem',
                      fontWeight: 600,
                    }}
                  />
                </GameTooltip>
              )}
            </Box>
            <Typography variant="caption" color="text.secondary">
              {metadata.label}
            </Typography>
            <Box sx={{ mt: 0.5 }}>
              <GameChip
                label={metadata.category.replace(/_/g, ' ')}
                size="small"
                sx={{
                  height: 20,
                  fontSize: '0.7rem',
                  bgcolor: alpha(metadata.color, 0.1),
                  color: metadata.color,
                }}
              />
            </Box>
          </Box>

          {/* Close Button */}
          <GameTooltip title="Close">
            <IconButton size="small" onClick={handleCancel}>
              <CloseIcon fontSize="small" />
            </IconButton>
          </GameTooltip>
        </Box>

        {/* Description */}
        {metadata.description && (
          <Typography
            variant="body2"
            color="text.secondary"
            sx={{ mt: 2 }}
          >
            {metadata.description}
          </Typography>
        )}
      </Box>

      {/* Form */}
      <Box
        component="form"
        onSubmit={handleSubmit(onSubmit)}
        sx={{
          flex: 1,
          overflow: 'auto',
          p: 2,
        }}
      >
        <Stack spacing={2}>
          {/* System Workflow Warning */}
          {isSystemWorkflow && (
            <Alert severity="warning" icon={<LockIcon />}>
              <Typography variant="body2" fontWeight="bold">
                System Workflow - Read Only
              </Typography>
              <Typography variant="caption">
                This is a system workflow. Some or all fields are locked to preserve functionality.
                Fork this workflow to create an editable copy.
              </Typography>
            </Alert>
          )}

          {/* Template Hint */}
          {hasTemplateSupport && <TemplateHint show={true} />}

          {/* Dynamic Fields */}
          {Object.entries(metadata.config_schema).map(([fieldKey, field]) => {
            const FieldComponent = getFieldComponent(field.type);
            const fieldError = errors[fieldKey];

            // Populate dynamic options
            const fieldWithOptions = {
              ...field,
              options: getFieldOptions(fieldKey, field),
            };

            // Get lock configuration for this field
            const fieldValue = selectedNode.data.config?.[fieldKey];
            const lockConfig = getFieldLockConfig(
              currentWorkflow,
              selectedNode.type,
              fieldKey,
              fieldValue,
              field
            );

            return (
              <Box key={fieldKey}>
                <FieldComponent
                  name={fieldKey}
                  field={fieldWithOptions}
                  control={control}
                  error={fieldError as any}
                  lockConfig={lockConfig}
                />
              </Box>
            );
          })}

          {/* No configuration needed */}
          {Object.keys(metadata.config_schema).length === 0 && (
            <Alert severity="info">
              This node type does not require configuration.
            </Alert>
          )}
        </Stack>
      </Box>

      {/* Footer Actions */}
      <Box
        sx={{
          p: 2,
          borderTop: 1,
          borderColor: 'divider',
          bgcolor: 'background.paper',
        }}
      >
        <Stack spacing={1}>
          {/* System Workflow Notice */}
          {isSystemWorkflow && hasLockedFields(currentWorkflow, selectedNode.type, selectedNode.data.config || {}, metadata.config_schema) && (
            <Alert severity="info" sx={{ fontSize: '0.875rem' }}>
              <Typography variant="caption">
                This node has locked fields. Only unlocked fields can be modified.
              </Typography>
            </Alert>
          )}

          {/* Save Button */}
          <Button
            fullWidth
            variant="contained"
            startIcon={<SaveIcon />}
            onClick={handleSubmit(onSubmit)}
            disabled={!isDirty}
          >
            Save Configuration
          </Button>

          {/* Reset Button */}
          <Button
            fullWidth
            variant="outlined"
            startIcon={<RestartAltIcon />}
            onClick={handleReset}
            disabled={!isDirty}
          >
            Reset Changes
          </Button>

          {/* Validation Errors */}
          {Object.keys(errors).length > 0 && (
            <Alert severity="error" sx={{ mt: 1 }}>
              Please fix {Object.keys(errors).length} validation error
              {Object.keys(errors).length > 1 ? 's' : ''}
            </Alert>
          )}

          {/* Dirty State Indicator */}
          {isDirty && (
            <Typography variant="caption" color="warning.main" sx={{ textAlign: 'center' }}>
              You have unsaved changes
            </Typography>
          )}
        </Stack>
      </Box>
    </Box>
  );
};

export default NodeConfigPanel;

