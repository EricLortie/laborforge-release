import React, { useEffect, useState } from 'react'
import BuildIcon from '@mui/icons-material/Build'
import CancelIcon from '@mui/icons-material/Cancel'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import PersonIcon from '@mui/icons-material/Person'
import RefreshIcon from '@mui/icons-material/Refresh'
import SettingsIcon from '@mui/icons-material/Settings'
import WarningIcon from '@mui/icons-material/Warning'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  FormControlLabel,
  Grid,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { fetchToolCategories } from '../constants/tools'
import { buildResourceUrl } from '../utils/resourceUrls'
import { LoadingIndicator } from './loading'
import { GameAccordion, GameChip } from './game'

interface ToolConfig {
  tool_id: string;
  enabled: boolean;
  max_retries: number;
  retry_delay_ms: number;
  validation_enabled: boolean;
  custom_params?: Record<string, any>;
}

interface ToolConfigurationProps {
  agentId: number;
  onConfigChange?: (config: ToolConfig[]) => void;
}

const ToolConfiguration: React.FC<ToolConfigurationProps> = ({ 
  agentId, 
  onConfigChange 
}) => {
  const [toolConfigs, setToolConfigs] = useState<ToolConfig[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // Load real tool data from registry and agent configuration
  const { data: availableTools = [], isLoading: toolsLoading } = useQuery({
    queryKey: ['tool-categories'],
    queryFn: fetchToolCategories,
    staleTime: 5 * 60 * 1000, // 5 minutes
  });

  useEffect(() => {
    if (availableTools.length > 0) {
      fetchToolConfigs();
    }
  }, [agentId, availableTools]);

  const fetchToolConfigs = async () => {
    try {
      setLoading(true);
      setError(null);

      // Create tool configurations based on real agent.tools data
      const realConfigs: ToolConfig[] = availableTools
        .flatMap(category => category.options)
        .map(tool => {
          const isEnabled = (agentId && typeof agentId === 'number') ?
            // In real implementation, fetch from agent-specific API
            // For now, show as enabled if in agent.tools array
            false : // Mock for now
            Math.random() > 0.3; // Fallback random for demo

          return {
            tool_id: tool.key,
            enabled: isEnabled,
            max_retries: 3,
            retry_delay_ms: 1000,
            validation_enabled: true,
            custom_params: {}
          };
        });

      setToolConfigs(realConfigs);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch tool configurations');
    } finally {
      setLoading(false);
    }
  };

  const handleToolToggle = (toolId: string, enabled: boolean) => {
    setToolConfigs(prev => 
      prev.map(config => 
        config.tool_id === toolId 
          ? { ...config, enabled }
          : config
      )
    );
  };

  const handleRetryConfigChange = (toolId: string, field: 'max_retries' | 'retry_delay_ms', value: number) => {
    setToolConfigs(prev => 
      prev.map(config => 
        config.tool_id === toolId 
          ? { ...config, [field]: value }
          : config
      )
    );
  };

  const handleValidationToggle = (toolId: string, enabled: boolean) => {
    setToolConfigs(prev => 
      prev.map(config => 
        config.tool_id === toolId 
          ? { ...config, validation_enabled: enabled }
          : config
      )
    );
  };

  const handleSave = async () => {
    try {
      setSaving(true);
      
      // In real implementation, save to API
      await new Promise(resolve => setTimeout(resolve, 1000));
      
      onConfigChange?.(toolConfigs);
      
      // Show success feedback
      console.log('Tool configurations saved:', toolConfigs);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save configurations');
    } finally {
      setSaving(false);
    }
  };

  const getToolStatus = (config: ToolConfig) => {
    if (!config.enabled) return { status: 'disabled', color: 'default', icon: <CancelIcon /> };
    if (config.validation_enabled) return { status: 'enabled', color: 'success', icon: <CheckCircleIcon /> };
    return { status: 'enabled', color: 'warning', icon: <WarningIcon /> };
  };

  if (loading || toolsLoading) {
    return (
      <Box display="flex" justifyContent="center" alignItems="center" minHeight="200px">
        <LoadingIndicator variant="component" message="Loading tool configuration..." />
      </Box>
    );
  }

  if (error) {
    return (
      <Alert severity="error" sx={{ mb: 2 }}>
        {error}
      </Alert>
    );
  }

  // Get all available tools
  const allTools = availableTools.flatMap(category => category.options);

  if (allTools.length === 0) {
    return (
      <Alert severity="info" sx={{ mb: 3 }}>
        <Typography variant="body2">
          No tools are currently available. Please check the tool registry configuration.
        </Typography>
      </Alert>
    );
  }

  return (
    <Box>
      <Box display="flex" justifyContent="space-between" alignItems="center" mb={2}>
        <Typography variant="h6">
          Tool Status
        </Typography>
        <Button
          variant="outlined"
          startIcon={<RefreshIcon />}
          onClick={fetchToolConfigs}
          disabled={loading}
        >
          Refresh
        </Button>
      </Box>

      <Alert severity="info" sx={{ mb: 3 }}>
        View the current tool configuration for this agent. Use the Edit Agent page to modify tool selections.
      </Alert>

      <Grid container spacing={2}>
        {allTools.map((tool) => {
          const config = toolConfigs.find(c => c.tool_id === tool.key);
          const isEnabled = config?.enabled ?? false;
          const isImplemented = tool.implemented;

          return (
            <Grid item xs={12} md={6} key={tool.key}>
              <Card variant={isEnabled ? "elevation" : "outlined"}>
                <CardContent>
                  <Box display="flex" justifyContent="space-between" alignItems="flex-start" mb={1}>
                    <Typography variant="subtitle1" gutterBottom>
                      {tool.label}
                    </Typography>
                    <Box display="flex" gap={1}>
                      {isImplemented ? (
                        <GameChip
                          icon={<CheckCircleIcon />}
                          label={isEnabled ? "Enabled" : "Disabled"}
                          color={isEnabled ? "success" : "default"}
                          size="small"
                        />
                      ) : (
                        <GameChip
                          icon={<WarningIcon />}
                          label="Not Implemented"
                          color="warning"
                          size="small"
                        />
                      )}
                      <GameChip
                        label={tool.category}
                        size="small"
                        variant="outlined"
                      />
                    </Box>
                  </Box>

                  <Typography variant="body2" color="textSecondary" sx={{ mb: 2 }}>
                    {tool.description}
                  </Typography>

                  {isEnabled && (
                    <Box>
                      <Typography variant="body2" sx={{ fontWeight: 'medium', mb: 1 }}>
                        Configuration:
                      </Typography>
                      <Box display="flex" gap={2} flexWrap="wrap">
                        <Typography variant="caption" color="textSecondary">
                          Max Retries: {config?.max_retries || 3}
                        </Typography>
                        <Typography variant="caption" color="textSecondary">
                          Retry Delay: {config?.retry_delay_ms || 1000}ms
                        </Typography>
                        <Typography variant="caption" color="textSecondary">
                          Validation: {config?.validation_enabled ? 'Enabled' : 'Disabled'}
                        </Typography>
                      </Box>
                    </Box>
                  )}
                </CardContent>
              </Card>
            </Grid>
          );
        })}
      </Grid>

      <Box mt={3} display="flex" justifyContent="flex-end">
        <Button
          variant="outlined"
          onClick={() => {
            // Navigate to edit page for tool configuration
            // Use standardized URL building - need ecosystem slug
            const ecosystemSlug = 'admin'; // Default to admin, should be passed as prop
            window.location.href = buildResourceUrl('agent', agentId, ecosystemSlug) + '/edit';
          }}
        >
          Edit Tool Configuration
        </Button>
      </Box>
    </Box>
  );
};

export default ToolConfiguration;
