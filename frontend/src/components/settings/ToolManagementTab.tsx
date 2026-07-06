import React, { useState } from 'react'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import TestIcon from '@mui/icons-material/PlayArrow'
import SettingsIcon from '@mui/icons-material/Settings'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  Grid,
  IconButton,
  Paper,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { useSettings } from '../../contexts/SettingsContext'
import { ProviderCard } from '../card/ProviderCard'
import { GameAccordion, GameChip, GameDialog, GameTooltip } from '../game'

interface ToolConfigRequest {
  is_enabled: boolean;
  config_data: Record<string, any>;
  api_keys: Record<string, string>;
  usage_limits: Record<string, any>;
  when_to_use_prompt: string;
  how_to_use_prompt: string;
  system_prompt_addition: string;
}

interface EcosystemToolConfig {
  tool_id: string;
  tool_name: string;
  name: string;
  description: string;
  category: string;
  provider?: string;
  capabilities?: string[];
  is_enabled: boolean;
  ecosystem_restricted: boolean;
  config_data?: Record<string, any>;
  api_keys?: Record<string, string>;
  usage_limits?: Record<string, any>;
  when_to_use_prompt?: string;
  how_to_use_prompt?: string;
  system_prompt_addition?: string;
}

interface ToolConfigurationFormProps {
  tool: EcosystemToolConfig;
  onSave: (toolId: string, config: ToolConfigRequest) => Promise<void>;
}

function ToolConfigurationForm({ tool, onSave }: ToolConfigurationFormProps) {
  const [config, setConfig] = useState<ToolConfigRequest>({
    is_enabled: tool.is_enabled,
    config_data: tool.config_data || {},
    api_keys: tool.api_keys || {},
    usage_limits: tool.usage_limits || {},
    when_to_use_prompt: tool.when_to_use_prompt || '',
    how_to_use_prompt: tool.how_to_use_prompt || '',
    system_prompt_addition: tool.system_prompt_addition || ''
  });

  const [prompts, setPrompts] = useState({
    when_to_use_prompt: tool.when_to_use_prompt || '',
    how_to_use_prompt: tool.how_to_use_prompt || '',
    system_prompt_addition: tool.system_prompt_addition || ''
  });

  const handleSave = () => {
    onSave(tool.tool_name, {
      ...config,
      when_to_use_prompt: prompts.when_to_use_prompt,
      how_to_use_prompt: prompts.how_to_use_prompt,
      system_prompt_addition: prompts.system_prompt_addition
    });
  };

  return (
    <Box sx={{ mt: 2 }}>
      <FormControlLabel
        control={
          <Switch
            checked={config.is_enabled}
            onChange={(e) => setConfig(prev => ({ ...prev, is_enabled: e.target.checked }))}
          />
        }
        label="Enable Tool"
        sx={{ mb: 2 }}
      />

      {/* Tool Prompts Section */}
      <GameAccordion compat defaultExpanded>
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Typography component="h3" variant="h6">Tool Prompts</Typography>
        </AccordionSummary>
        <AccordionDetails>
          <Grid container spacing={2}>
            <Grid item xs={12}>
              <TextField
                fullWidth
                multiline
                rows={3}
                label="When to Use This Tool"
                value={prompts.when_to_use_prompt}
                onChange={(e) => setPrompts(prev => ({ ...prev, when_to_use_prompt: e.target.value }))}
                helperText="Instructions for when the agent should use this tool"
              />
            </Grid>
            <Grid item xs={12}>
              <TextField
                fullWidth
                multiline
                rows={3}
                label="How to Use This Tool"
                value={prompts.how_to_use_prompt}
                onChange={(e) => setPrompts(prev => ({ ...prev, how_to_use_prompt: e.target.value }))}
                helperText="Instructions for how to use this tool effectively"
              />
            </Grid>
            <Grid item xs={12}>
              <TextField
                fullWidth
                multiline
                rows={2}
                label="System Prompt Addition"
                value={prompts.system_prompt_addition}
                onChange={(e) => setPrompts(prev => ({ ...prev, system_prompt_addition: e.target.value }))}
                helperText="Additional text to add to the system prompt when this tool is enabled"
              />
            </Grid>
          </Grid>
        </AccordionDetails>
      </GameAccordion>

      <GameAccordion compat>
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Typography component="h3" variant="h6">API Keys</Typography>
        </AccordionSummary>
        <AccordionDetails>
          <Grid container spacing={2}>
            {/* Show API key fields based on tool provider */}
            {tool.provider === 'tavily' && (
              <Grid item xs={12}>
                <TextField
                  fullWidth
                  label="Tavily API Key"
                  type="password"
                  value={config.api_keys?.tavily_api_key || ''}
                  onChange={(e) => setConfig(prev => ({
                    ...prev,
                    api_keys: { ...prev.api_keys, tavily_api_key: e.target.value }
                  }))}
                  helperText="Enter your Tavily API key for web search functionality"
                />
              </Grid>
            )}
            {tool.provider === 'openai' && (
              <Grid item xs={12}>
                <TextField
                  fullWidth
                  label="OpenAI API Key"
                  type="password"
                  value={config.api_keys?.openai_api_key || ''}
                  onChange={(e) => setConfig(prev => ({
                    ...prev,
                    api_keys: { ...prev.api_keys, openai_api_key: e.target.value }
                  }))}
                  helperText="Enter your OpenAI API key"
                />
              </Grid>
            )}
            {/* Show any existing API keys */}
            {Object.entries(config.api_keys || {}).map(([key, value]) => {
              // Skip keys we've already handled above
              if (key === 'tavily_api_key' || key === 'openai_api_key') return null;
              return (
                <Grid item xs={12} key={key}>
                  <TextField
                    fullWidth
                    label={key}
                    type="password"
                    value={value}
                    onChange={(e) => setConfig(prev => ({
                      ...prev,
                      api_keys: { ...prev.api_keys, [key]: e.target.value }
                    }))}
                  />
                </Grid>
              );
            })}
          </Grid>
        </AccordionDetails>
      </GameAccordion>

      <GameAccordion compat>
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Typography component="h3" variant="h6">Configuration</Typography>
        </AccordionSummary>
        <AccordionDetails>
          <TextField
            fullWidth
            multiline
            rows={8}
            label="Tool Configuration (JSON)"
            value={JSON.stringify(config.config_data || {}, null, 2)}
                         onChange={(e) => {
               try {
                 const parsed = JSON.parse(e.target.value);
                 setConfig(prev => ({ ...prev, config_data: parsed }));
               } catch (error: unknown) {
                 // Invalid JSON, ignore
               }
             }}
            placeholder="Enter tool-specific configuration settings..."
            helperText="Enter JSON configuration for the tool"
          />
        </AccordionDetails>
      </GameAccordion>

      <GameAccordion compat>
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Typography component="h3" variant="h6">Usage Limits</Typography>
        </AccordionSummary>
        <AccordionDetails>
          <TextField
            fullWidth
            multiline
            rows={8}
            label="Usage Limits (JSON)"
            value={JSON.stringify(config.usage_limits || {}, null, 2)}
            onChange={(e) => {
              try {
                const parsed = JSON.parse(e.target.value);
                setConfig(prev => ({ ...prev, usage_limits: parsed }));
              } catch (error) {
                // Invalid JSON, ignore
              }
            }}
            placeholder="Enter rate limiting and usage restrictions..."
            helperText="Enter JSON for usage limits and restrictions"
          />
        </AccordionDetails>
      </GameAccordion>

      <Box sx={{ mt: 3, display: 'flex', gap: 2, justifyContent: 'flex-end' }}>
        <Button variant="outlined" onClick={handleSave}>
          Apply Tool Config
        </Button>
      </Box>
    </Box>
  );
}

export default function ToolManagementTab() {
  const { 
    tools,
    toolLoading,
    toolError,
    setToolError,
    ecosystemId
  } = useSettings();
  
  // Debug logging
  console.log('ToolManagementTab - tools data:', tools);
  console.log('ToolManagementTab - tools type:', typeof tools);
  console.log('ToolManagementTab - tools length:', Array.isArray(tools) ? tools.length : 'not an array');
  console.log('ToolManagementTab - toolLoading:', toolLoading);
  console.log('ToolManagementTab - toolError:', toolError);
  
  const [toolConfigDialog, setToolConfigDialog] = useState<{
    open: boolean;
    tool: EcosystemToolConfig | null;
  }>({ open: false, tool: null });
  
  const [toolTestDialog, setToolTestDialog] = useState<{
    open: boolean;
    tool: EcosystemToolConfig | null;
    testData: string;
    testResult: any;
    testing: boolean;
  }>({ open: false, tool: null, testData: '', testResult: null, testing: false });

  // Handler functions - exactly matching the original
  const handleToolToggle = async (tool: EcosystemToolConfig) => {
    try {
      // TODO: Implement actual API call
      console.log(`Toggle tool ${tool.name} to ${!tool.is_enabled}`);
      // const updatedTool = { ...tool, is_enabled: !tool.is_enabled };
      // await configureEcosystemTool(currentSlug, tool.tool_id, { is_enabled: updatedTool.is_enabled });
      // setTools(prev => prev.map(t => t.tool_id === tool.tool_id ? updatedTool : t));
    } catch (error: any) {
      console.error(`Failed to toggle tool: ${error.message}`);
    }
  };

  const handleConfigureTool = (tool: EcosystemToolConfig) => {
    setToolConfigDialog({ open: true, tool });
  };

  const handleSaveToolConfiguration = async (toolId: string, config: ToolConfigRequest) => {
    try {
      // TODO: Implement actual API call
      console.log(`Save tool configuration for ${toolId}`, config);
      // await configureEcosystemTool(currentSlug, toolId, config);
      setToolConfigDialog({ open: false, tool: null });
    } catch (error: any) {
      console.error(`Failed to save configuration: ${error.message}`);
    }
  };

  const handleTestTool = async () => {
    if (!toolTestDialog.tool) return;
    
    try {
      setToolTestDialog(prev => ({ ...prev, testing: true }));
      // TODO: Implement actual API call
      // const response = await testTool(toolTestDialog.tool.tool_id, { test_data: toolTestDialog.testData });
      
      // Simulate API call for now
      await new Promise(resolve => setTimeout(resolve, 2000));
      setToolTestDialog(prev => ({ 
        ...prev, 
        testResult: { success: true, data: `Test completed for ${toolTestDialog.tool?.name}` }, 
        testing: false 
      }));
    } catch (error: any) {
      setToolTestDialog(prev => ({ 
        ...prev, 
        testResult: { error: error.message || 'Test failed' }, 
        testing: false 
      }));
    }
  };

  return (
    <Box>
      <Typography variant="h4" gutterBottom>
        Tool Management
      </Typography>
      <Typography variant="subtitle1" color="text.secondary" gutterBottom>
        Configure and manage tools for this ecosystem
      </Typography>

      {toolError && (
        <Alert severity="error" sx={{ mb: 2 }} onClose={() => setToolError(null)}>
          {toolError}
        </Alert>
      )}

      {toolLoading ? (
        <Box sx={{ display: 'flex', justifyContent: 'center', p: 3 }}>
          <CircularProgress />
        </Box>
      ) : (
        <Grid container spacing={3}>
          {tools.map((tool) => {
            // Map capabilities to ProviderCard format
            const capabilities = Array.isArray(tool.capabilities) && tool.capabilities.length > 0
              ? tool.capabilities.map(cap => ({ label: cap }))
              : [];

            return (
              <Grid item xs={12} sm={6} md={6} lg={4} xl={3} key={tool.tool_id}>
                <ProviderCard
                  name={tool.name}
                  description={tool.description}
                  leftBadges={[
                    {
                      label: tool.category,
                      color: tool.category === 'system' ? ('error' as const) : tool.category === 'ecosystem' ? ('primary' as const) : ('default' as const),
                      variant: 'filled' as const
                    },
                    ...(tool.ecosystem_restricted ? [{
                      label: 'Admin Only',
                      color: 'warning' as const,
                      variant: 'filled' as const
                    }] : []),
                    {
                      label: tool.is_enabled ? 'Enabled' : 'Disabled',
                      color: tool.is_enabled ? ('success' as const) : ('default' as const),
                      variant: 'outlined' as const
                    }
                  ]}
                  rightBadges={[
                    {
                      label: tool.provider || 'custom',
                      variant: 'outlined' as const
                    }
                  ]}
                  capabilities={capabilities}
                  actions={[
                    {
                      label: 'Configure',
                      icon: <SettingsIcon />,
                      onClick: () => handleConfigureTool(tool),
                      variant: 'outlined' as const,
                      disabled: tool.ecosystem_restricted && ecosystemId !== 1
                    },
                    {
                      label: 'Test',
                      icon: <TestIcon />,
                      onClick: () => setToolTestDialog({ 
                        open: true, 
                        tool, 
                        testData: '', 
                        testResult: null, 
                        testing: false 
                      }),
                      variant: 'outlined' as const,
                      color: 'primary' as const,
                      disabled: tool.ecosystem_restricted && ecosystemId !== 1
                    }
                  ]}
                  children={
                    <Box sx={{ mt: 2 }}>
                      <FormControlLabel
                        control={
                          <Switch
                            checked={tool.is_enabled}
                            onChange={() => handleToolToggle(tool)}
                            disabled={tool.ecosystem_restricted && ecosystemId !== 1}
                          />
                        }
                        label={tool.is_enabled ? "Enabled" : "Disabled"}
                      />
                    </Box>
                  }
                />
              </Grid>
            );
          })}
        </Grid>
      )}

      {/* Debug Information - Moved below tool cards */}
      <Box sx={{ mt: 4, p: 2, bgcolor: 'background.paper', border: '1px solid', borderColor: 'divider', borderRadius: 1 }}>
        <Typography component="h3" variant="h6" gutterBottom>🔍 Debug Info</Typography>
        <Typography variant="body2" component="pre" sx={{ fontSize: '0.8rem', overflow: 'auto' }}>
          Tools type: {typeof tools}
          {'\n'}Tools length: {Array.isArray(tools) ? tools.length : 'not an array'}
          {'\n'}Tool loading: {toolLoading}
          {'\n'}Tool error: {toolError || 'none'}
          {'\n'}Raw tools data: {JSON.stringify(tools, null, 2)}
        </Typography>
      </Box>

      {/* Tool Configuration Dialog - exactly matching the original */}
      <GameDialog compat
        open={toolConfigDialog.open}
        onClose={() => setToolConfigDialog({ open: false, tool: null })}
        maxWidth="md"
        fullWidth
      >
        <DialogTitle>
          Configure {toolConfigDialog.tool?.name}
        </DialogTitle>
        <DialogContent>
          {toolConfigDialog.tool && (
            <ToolConfigurationForm
              tool={toolConfigDialog.tool}
              onSave={handleSaveToolConfiguration}
            />
          )}
        </DialogContent>
      </GameDialog>

      {/* Tool Test Dialog - exactly matching the original */}
      <GameDialog compat
        open={toolTestDialog.open}
        onClose={() => setToolTestDialog({ open: false, tool: null, testData: '', testResult: null, testing: false })}
        maxWidth="md"
        fullWidth
      >
        <DialogTitle>
          Test {toolTestDialog.tool?.name}
        </DialogTitle>
        <DialogContent>
          <TextField
            fullWidth
            multiline
            rows={4}
            label="Test Data"
            placeholder="Enter test data for the tool..."
            value={toolTestDialog.testData}
            onChange={(e) => setToolTestDialog(prev => ({ ...prev, testData: e.target.value }))}
            sx={{ mb: 2 }}
          />
          
          {toolTestDialog.testResult && (
            <Box sx={{ mt: 2 }}>
              <Typography variant="subtitle2" gutterBottom>
                Test Result:
              </Typography>
              <Paper sx={{ p: 2, bgcolor: 'action.hover', fontFamily: 'monospace', fontSize: '0.875rem' }}>
                {JSON.stringify(toolTestDialog.testResult, null, 2)}
              </Paper>
            </Box>
          )}
        </DialogContent>
        <DialogActions>
          <Button
            onClick={() => setToolTestDialog({ open: false, tool: null, testData: '', testResult: null, testing: false })}
          >
            Cancel
          </Button>
          <Button
            variant="contained"
            onClick={handleTestTool}
            disabled={!toolTestDialog.testData || toolTestDialog.testing}
            startIcon={toolTestDialog.testing ? <CircularProgress size={16} /> : <TestIcon />}
          >
            {toolTestDialog.testing ? 'Testing...' : 'Test Tool'}
          </Button>
        </DialogActions>
      </GameDialog>
    </Box>
  );
} 