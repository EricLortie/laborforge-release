import React, { useMemo, useState } from 'react'
import AutoAwesomeIcon from '@mui/icons-material/AutoAwesome'
import BuildIcon from '@mui/icons-material/Build'
import CableIcon from '@mui/icons-material/Cable'
import EditIcon from '@mui/icons-material/Edit'
import InfoIcon from '@mui/icons-material/Info'
import {
  Alert,
  Box,
  Button,
  FormControl,
  FormControlLabel,
  Grid,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { fetchToolCategories } from '../../../constants/tools'
import type { ToolKey } from '../../../constants/tools'
import type { AgentFormValues } from '../../../utils/agents'
import ToolSelectorModal from '../../settings/ToolSelectorModal'
import { GameChip } from '../../game'

interface ToolsTabProps {
  formData: AgentFormValues;
  onChange: (updates: Partial<AgentFormValues>) => void;
  hasError?: boolean;
}

export default function ToolsTab({ formData, onChange, hasError }: ToolsTabProps) {
  const [toolConfigModalOpen, setToolConfigModalOpen] = useState(false);
  const [requiredToolsModalOpen, setRequiredToolsModalOpen] = useState(false);
  const [excludedToolsModalOpen, setExcludedToolsModalOpen] = useState(false);

  // Load tool categories from API
  const { data: toolCategories = [], isLoading: toolsLoading } = useQuery({
    queryKey: ['tool-categories'],
    queryFn: fetchToolCategories,
    staleTime: 5 * 60 * 1000, // 5 minutes
  });

  // Calculate tool category counts
  const toolCategoryCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    toolCategories.forEach((category: any) => {
      const categoryTools = category.options?.filter((opt: any) => 
        (formData.tools || []).includes(opt.key)
      ) || [];
      if (categoryTools.length > 0) {
        counts[category.label] = categoryTools.length;
      }
    });
    return counts;
  }, [toolCategories, formData.tools]);

  return (
    <Box>
      {hasError && (
        <Alert severity="error" sx={{ mb: 3 }}>
          Please select at least one tool for your agent
        </Alert>
      )}

      {/* Tool Selection Hierarchy Info */}
      <Alert severity="info" icon={<InfoIcon />} sx={{ mb: 3 }}>
        <Typography variant="body2" sx={{ fontWeight: 'bold', mb: 0.5 }}>
          Tool Selection Hierarchy
        </Typography>
        <Typography variant="caption" component="div" sx={{ pl: 2 }}>
          1. <strong>Tool Configuration</strong>: Select which tools are available to this agent<br />
          2. <strong>Tool Preferences</strong>: Override with always-include or always-exclude rules (optional)<br />
          3. <strong>Semantic Selection</strong>: AI automatically picks the most relevant tools (optional)
        </Typography>
      </Alert>

      {/* Tool Configuration */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box display="flex" justifyContent="space-between" alignItems="center" mb={2}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <Box sx={{ width: 4, height: 24, bgcolor: 'primary.main', borderRadius: 1 }} />
            <Typography variant="h6">
              Tool Configuration
            </Typography>
          </Box>
          <Button
            variant="contained"
            startIcon={<EditIcon />}
            onClick={() => setToolConfigModalOpen(true)}
            disabled={toolsLoading || toolCategories.length === 0}
          >
            Select Tools
          </Button>
        </Box>
        
        {toolsLoading ? (
          <Alert severity="info">
            <Typography variant="body2">
              Loading available tools...
            </Typography>
          </Alert>
        ) : toolCategories.length === 0 ? (
          <Alert severity="info">
            <Typography variant="body2">
              No tools are currently available. Tools will be loaded from the system configuration.
            </Typography>
          </Alert>
        ) : (
          <>
            <Box sx={{ mb: 2 }}>
              <Typography variant="body1" sx={{ fontWeight: 'bold', mb: 1 }}>
                {(formData.tools || []).length === 0 ? (
                  <Box component="span" sx={{ color: 'text.secondary', fontStyle: 'italic' }}>
                    No tools enabled
                  </Box>
                ) : (
                  <Box component="span" sx={{ color: 'success.main' }}>
                    ✓ {(formData.tools || []).length} tool{(formData.tools || []).length !== 1 ? 's' : ''} enabled
                  </Box>
                )}
              </Typography>
              
              {Object.keys(toolCategoryCounts).length > 0 && (
                <>
                  <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                    By Category:
                  </Typography>
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
                    {Object.entries(toolCategoryCounts).map(([category, count]) => (
                      <GameChip
                        key={category}
                        label={`${category} (${count})`}
                        size="small"
                        variant="outlined"
                        color="primary"
                      />
                    ))}
                  </Box>
                </>
              )}
            </Box>
            
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
              Click "Select Tools" to manage which tools this agent can access.
            </Typography>
          </>
        )}
      </Paper>

      {/* Tool Preferences */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'warning.main', borderRadius: 1 }} />
          <Typography variant="h6">
            Tool Preferences (Optional)
          </Typography>
        </Box>
        
        <Grid container spacing={2}>
          {/* Required Tools */}
          <Grid item xs={12} md={6}>
            <Box display="flex" justifyContent="space-between" alignItems="center" mb={1}>
              <Typography variant="subtitle2" sx={{ fontWeight: 'bold', color: 'success.main' }}>
                Required Tools ({(formData.settings?.tool_preferences?.required || []).length})
              </Typography>
              <Button
                size="small"
                startIcon={<EditIcon />}
                onClick={() => setRequiredToolsModalOpen(true)}
                variant="outlined"
                color="success"
              >
                Select Tools
              </Button>
            </Box>
            <Typography variant="caption" display="block" sx={{ mb: 1, opacity: 0.7 }}>
              These tools will always be available to the agent, even if not selected above.
            </Typography>
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, minHeight: 40 }}>
              {(formData.settings?.tool_preferences?.required || []).length === 0 ? (
                <Typography variant="body2" color="text.secondary" sx={{ fontStyle: 'italic' }}>
                  No required tools configured
                </Typography>
              ) : (
                (formData.settings?.tool_preferences?.required || []).map((tool: string) => (
                  <GameChip
                    key={tool}
                    label={tool}
                    onDelete={() => {
                      const required = formData.settings?.tool_preferences?.required || [];
                      onChange({
                        settings: {
                          ...formData.settings,
                          tool_preferences: {
                            ...formData.settings?.tool_preferences,
                            required: required.filter((t: string) => t !== tool)
                          }
                        }
                      });
                    }}
                    color="success"
                    size="small"
                  />
                ))
              )}
            </Box>
          </Grid>

          {/* Excluded Tools */}
          <Grid item xs={12} md={6}>
            <Box display="flex" justifyContent="space-between" alignItems="center" mb={1}>
              <Typography variant="subtitle2" sx={{ fontWeight: 'bold', color: 'error.main' }}>
                Excluded Tools ({(formData.settings?.tool_preferences?.excluded || []).length})
              </Typography>
              <Button
                size="small"
                startIcon={<EditIcon />}
                onClick={() => setExcludedToolsModalOpen(true)}
                variant="outlined"
                color="error"
              >
                Select Tools
              </Button>
            </Box>
            <Typography variant="caption" display="block" sx={{ mb: 1, opacity: 0.7 }}>
              These tools will never be available to the agent, even if selected above.
            </Typography>
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, minHeight: 40 }}>
              {(formData.settings?.tool_preferences?.excluded || []).length === 0 ? (
                <Typography variant="body2" color="text.secondary" sx={{ fontStyle: 'italic' }}>
                  No excluded tools configured
                </Typography>
              ) : (
                (formData.settings?.tool_preferences?.excluded || []).map((tool: string) => (
                  <GameChip
                    key={tool}
                    label={tool}
                    onDelete={() => {
                      const excluded = formData.settings?.tool_preferences?.excluded || [];
                      onChange({
                        settings: {
                          ...formData.settings,
                          tool_preferences: {
                            ...formData.settings?.tool_preferences,
                            excluded: excluded.filter((t: string) => t !== tool)
                          }
                        }
                      });
                    }}
                    color="error"
                    size="small"
                  />
                ))
              )}
            </Box>
          </Grid>
        </Grid>
      </Paper>

      {/* Semantic Tool Selection */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'secondary.main', borderRadius: 1 }} />
          <Typography variant="h6">
            Semantic Tool Selection
          </Typography>
        </Box>
        
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          Semantic tool selection uses AI to intelligently choose the most relevant tools based on task context. This is especially useful when the agent has access to many tools (50+).
        </Typography>

        <Grid container spacing={3}>
          <Grid item xs={12} md={6}>
            <FormControl fullWidth>
              <InputLabel>Tool Selection Mode</InputLabel>
              <Select
                value={formData.settings?.semantic_tool_selection?.mode || 'standard'}
                onChange={(e) => onChange({
                  settings: {
                    ...formData.settings,
                    semantic_tool_selection: {
                      ...formData.settings?.semantic_tool_selection,
                      mode: e.target.value
                    }
                  }
                })}
                label="Tool Selection Mode"
              >
                <MenuItem value="standard">Standard - Use all configured tools</MenuItem>
                <MenuItem value="hybrid">Hybrid (Recommended) - Use semantic when tool count exceeds threshold</MenuItem>
                <MenuItem value="semantic">Always Semantic - Always use AI tool selection</MenuItem>
              </Select>
            </FormControl>
          </Grid>

          {(formData.settings?.semantic_tool_selection?.mode === 'hybrid' || 
            formData.settings?.semantic_tool_selection?.mode === 'semantic') && (
            <>
              <Grid item xs={12} md={6}>
                <TextField
                  fullWidth
                  label="Max Retrieved Tools (Semantic)"
                  type="number"
                  value={formData.settings?.semantic_tool_selection?.max_tools || 20}
                  onChange={(e) => onChange({
                    settings: {
                      ...formData.settings,
                      semantic_tool_selection: {
                        ...formData.settings?.semantic_tool_selection,
                        max_tools: parseInt(e.target.value) || 20
                      }
                    }
                  })}
                  InputProps={{ inputProps: { min: 1, max: 100 } }}
                  helperText="Maximum number of tools to provide when using semantic selection"
                />
              </Grid>

              <Grid item xs={12} md={6}>
                <TextField
                  fullWidth
                  label="Similarity Threshold"
                  type="number"
                  value={formData.settings?.semantic_tool_selection?.threshold || 0.7}
                  onChange={(e) => onChange({
                    settings: {
                      ...formData.settings,
                      semantic_tool_selection: {
                        ...formData.settings?.semantic_tool_selection,
                        threshold: parseFloat(e.target.value) || 0.7
                      }
                    }
                  })}
                  InputProps={{ inputProps: { min: 0, max: 1, step: 0.05 } }}
                  helperText="Minimum similarity score (0-1) for tool selection"
                />
              </Grid>
            </>
          )}
        </Grid>
      </Paper>

      {/* MCP Server Tools */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'info.main', borderRadius: 1 }} />
          <Typography variant="h6">
            MCP Server Tools
          </Typography>
        </Box>
        
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          MCP (Model Context Protocol) tools are dynamically loaded from external servers. To add or remove MCP tools, go to Settings → MCP Servers and manage server associations.
        </Typography>

        <Alert severity="info" icon={<CableIcon />}>
          <Typography variant="body2">
            Tools from associated MCP servers will be available to this agent at runtime. View available MCP servers and their tools in Settings.
          </Typography>
        </Alert>
      </Paper>

      {/* Tool Selector Modals */}
      <ToolSelectorModal
        open={toolConfigModalOpen}
        onClose={() => setToolConfigModalOpen(false)}
        selectedTools={formData.tools || []}
        onSelectionChange={(tools) => {
          onChange({ tools: tools as ToolKey[] });
        }}
        title="Select Tools for Agent"
        description="Choose which tools this agent can access. You can filter by category and search by name."
        mode="include"
      />

      <ToolSelectorModal
        open={requiredToolsModalOpen}
        onClose={() => setRequiredToolsModalOpen(false)}
        selectedTools={formData.settings?.tool_preferences?.required || []}
        onSelectionChange={(tools) => {
          onChange({
            settings: {
              ...formData.settings,
              tool_preferences: {
                ...formData.settings?.tool_preferences,
                required: tools
              }
            }
          });
        }}
        title="Select Required Tools"
        description="These tools will always be available to the agent, even if not selected in Tool Configuration."
        mode="include"
      />

      <ToolSelectorModal
        open={excludedToolsModalOpen}
        onClose={() => setExcludedToolsModalOpen(false)}
        selectedTools={formData.settings?.tool_preferences?.excluded || []}
        onSelectionChange={(tools) => {
          onChange({
            settings: {
              ...formData.settings,
              tool_preferences: {
                ...formData.settings?.tool_preferences,
                excluded: tools
              }
            }
          });
        }}
        title="Select Excluded Tools"
        description="These tools will never be available to the agent, even if selected in Tool Configuration."
        mode="exclude"
      />
    </Box>
  );
}

