import React, { useEffect, useState } from 'react'
import CancelIcon from '@mui/icons-material/Cancel'
import EditIcon from '@mui/icons-material/Edit'
import SaveIcon from '@mui/icons-material/Save'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Divider,
  Grid,
  Paper,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import { useEcosystem } from '../../components/EcosystemProvider'
import { fetchToolCategories } from '../../constants/tools'
import ToolSelectorModal from './ToolSelectorModal'
import { GameChip } from '../game'

interface EcosystemDefaultToolsTabProps {
  onSave?: () => void;
}

export default function EcosystemDefaultToolsTab({ onSave }: EcosystemDefaultToolsTabProps) {
  const { id: ecosystemId } = useEcosystem();
  const queryClient = useQueryClient();
  
  const [defaultTools, setDefaultTools] = useState<string[]>([]);
  const [systemAgentDefaultTools, setSystemAgentDefaultTools] = useState<string[]>([]);
  const [isEditing, setIsEditing] = useState(false);
  const [defaultToolsModalOpen, setDefaultToolsModalOpen] = useState(false);
  const [systemAgentToolsModalOpen, setSystemAgentToolsModalOpen] = useState(false);
  const [saveStatus, setSaveStatus] = useState<'idle' | 'saving' | 'success' | 'error'>('idle');
  const [saveMessage, setSaveMessage] = useState('');

  // Load ecosystem data
  const { data: ecosystem, isLoading } = useQuery({
    queryKey: ['ecosystem', ecosystemId],
    queryFn: async () => {
      const response = await api.get(`/api/admin/ecosystems/${ecosystemId}`);
      return response.data;
    },
    enabled: !!ecosystemId,
  });

  // Load tool categories for display
  const { data: toolCategories = [] } = useQuery({
    queryKey: ['tool-categories'],
    queryFn: fetchToolCategories,
    staleTime: 5 * 60 * 1000,
  });

  // Initialize local state from ecosystem data
  useEffect(() => {
    if (ecosystem) {
      setDefaultTools(ecosystem.default_tools || []);
      setSystemAgentDefaultTools(ecosystem.system_agent_default_tools || []);
    }
  }, [ecosystem]);

  // Save mutation
  const saveMutation = useMutation({
    mutationFn: async (data: { default_tools: string[]; system_agent_default_tools: string[] }) => {
      const response = await api.put(`/api/admin/ecosystems/${ecosystemId}/default-tools`, data);
      return response.data;
    },
    onSuccess: () => {
      setSaveStatus('success');
      setSaveMessage('Default tools updated successfully');
      setIsEditing(false);
      queryClient.invalidateQueries({ queryKey: ['ecosystem', ecosystemId] });
      if (onSave) {
        onSave();
      }
      setTimeout(() => setSaveStatus('idle'), 3000);
    },
    onError: (error: any) => {
      setSaveStatus('error');
      setSaveMessage(error.response?.data?.detail || 'Failed to update default tools');
      setTimeout(() => setSaveStatus('idle'), 5000);
    },
  });

  const handleSave = () => {
    setSaveStatus('saving');
    saveMutation.mutate({
      default_tools: defaultTools,
      system_agent_default_tools: systemAgentDefaultTools,
    });
  };

  const handleCancel = () => {
    if (ecosystem) {
      setDefaultTools(ecosystem.default_tools || []);
      setSystemAgentDefaultTools(ecosystem.system_agent_default_tools || []);
    }
    setIsEditing(false);
    setSaveStatus('idle');
  };

  // Get tool display info
  const getToolInfo = (toolId: string) => {
    for (const category of toolCategories) {
      const tool = category.options?.find((opt: any) => opt.key === toolId);
      if (tool) {
        return { label: tool.label, description: tool.description, category: category.label };
      }
    }
    return { label: toolId, description: '', category: 'Unknown' };
  };

  if (isLoading) {
    return (
      <Box display="flex" justifyContent="center" alignItems="center" minHeight="400px">
        <CircularProgress />
      </Box>
    );
  }

  return (
    <Box>
      {/* Info Alert */}
      <Alert severity="info" sx={{ mb: 3 }}>
        <Typography variant="body2">
          Default tools are automatically available to all agents in this ecosystem. System agent default tools
          are additional tools available only to system agents (is_platform_agent=true).
        </Typography>
      </Alert>

      {/* Save Status */}
      {saveStatus === 'success' && (
        <Alert severity="success" sx={{ mb: 3 }} onClose={() => setSaveStatus('idle')}>
          {saveMessage}
        </Alert>
      )}
      {saveStatus === 'error' && (
        <Alert severity="error" sx={{ mb: 3 }} onClose={() => setSaveStatus('idle')}>
          {saveMessage}
        </Alert>
      )}

      {/* Default Tools Section */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box display="flex" justifyContent="space-between" alignItems="center" mb={2}>
          <Box>
            <Typography component="h3" variant="h6" gutterBottom>
              Default Tools (All Agents)
            </Typography>
            <Typography variant="body2" color="text.secondary">
              Tools automatically available to all agents in this ecosystem
            </Typography>
          </Box>
          {!isEditing && (
            <Button
              variant="outlined"
              startIcon={<EditIcon />}
              onClick={() => setIsEditing(true)}
            >
              Edit
            </Button>
          )}
        </Box>

        {isEditing ? (
          <Box>
            <Box display="flex" gap={1} mb={2} flexWrap="wrap">
              {defaultTools.map((toolId) => {
                const toolInfo = getToolInfo(toolId);
                return (
                  <GameChip
                    key={toolId}
                    label={toolInfo.label}
                    onDelete={() => setDefaultTools(defaultTools.filter((t) => t !== toolId))}
                    color="primary"
                    variant="outlined"
                  />
                );
              })}
              {defaultTools.length === 0 && (
                <Typography variant="body2" color="text.secondary">
                  No default tools configured
                </Typography>
              )}
            </Box>
            <Button
              variant="outlined"
              startIcon={<EditIcon />}
              onClick={() => setDefaultToolsModalOpen(true)}
              sx={{ mb: 2 }}
            >
              Select Tools
            </Button>
          </Box>
        ) : (
          <Box>
            {defaultTools.length > 0 ? (
              <Box display="flex" gap={1} flexWrap="wrap">
                {defaultTools.map((toolId) => {
                  const toolInfo = getToolInfo(toolId);
                  return (
                    <GameChip
                      key={toolId}
                      label={toolInfo.label}
                      color="primary"
                      variant="outlined"
                    />
                  );
                })}
              </Box>
            ) : (
              <Typography variant="body2" color="text.secondary">
                No default tools configured
              </Typography>
            )}
          </Box>
        )}
      </Paper>

      {/* Platform Agent Default Tools Section */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box display="flex" justifyContent="space-between" alignItems="center" mb={2}>
          <Box>
            <Typography component="h3" variant="h6" gutterBottom>
              Platform Agent Default Tools
            </Typography>
            <Typography variant="body2" color="text.secondary">
              Additional tools available only to system agents (is_platform_agent=true)
            </Typography>
          </Box>
          {!isEditing && (
            <Button
              variant="outlined"
              startIcon={<EditIcon />}
              onClick={() => setIsEditing(true)}
            >
              Edit
            </Button>
          )}
        </Box>

        {isEditing ? (
          <Box>
            <Box display="flex" gap={1} mb={2} flexWrap="wrap">
              {systemAgentDefaultTools.map((toolId) => {
                const toolInfo = getToolInfo(toolId);
                return (
                  <GameChip
                    key={toolId}
                    label={toolInfo.label}
                    onDelete={() =>
                      setSystemAgentDefaultTools(
                        systemAgentDefaultTools.filter((t) => t !== toolId)
                      )
                    }
                    color="secondary"
                    variant="outlined"
                  />
                );
              })}
              {systemAgentDefaultTools.length === 0 && (
                <Typography variant="body2" color="text.secondary">
                  No system agent default tools configured
                </Typography>
              )}
            </Box>
            <Button
              variant="outlined"
              startIcon={<EditIcon />}
              onClick={() => setSystemAgentToolsModalOpen(true)}
              sx={{ mb: 2 }}
            >
              Select Tools
            </Button>
          </Box>
        ) : (
          <Box>
            {systemAgentDefaultTools.length > 0 ? (
              <Box display="flex" gap={1} flexWrap="wrap">
                {systemAgentDefaultTools.map((toolId) => {
                  const toolInfo = getToolInfo(toolId);
                  return (
                    <GameChip
                      key={toolId}
                      label={toolInfo.label}
                      color="secondary"
                      variant="outlined"
                    />
                  );
                })}
              </Box>
            ) : (
              <Typography variant="body2" color="text.secondary">
                No system agent default tools configured
              </Typography>
            )}
          </Box>
        )}
      </Paper>

      {/* Action Buttons */}
      {isEditing && (
        <Box display="flex" gap={2} justifyContent="flex-end">
          <Button
            variant="outlined"
            startIcon={<CancelIcon />}
            onClick={handleCancel}
            disabled={saveMutation.isPending}
          >
            Cancel
          </Button>
          <Button
            variant="contained"
            startIcon={<SaveIcon />}
            onClick={handleSave}
            disabled={saveMutation.isPending}
          >
            {saveMutation.isPending ? 'Saving...' : 'Save Changes'}
          </Button>
        </Box>
      )}

      {/* Tool Selector Modals */}
      <ToolSelectorModal
        open={defaultToolsModalOpen}
        onClose={() => setDefaultToolsModalOpen(false)}
        selectedTools={defaultTools}
        onSelectionChange={setDefaultTools}
        title="Select Default Tools"
        description="Choose tools that will be available to all agents in this ecosystem"
      />

      <ToolSelectorModal
        open={systemAgentToolsModalOpen}
        onClose={() => setSystemAgentToolsModalOpen(false)}
        selectedTools={systemAgentDefaultTools}
        onSelectionChange={setSystemAgentDefaultTools}
        title="Select Platform Agent Default Tools"
        description="Choose additional tools available only to system agents"
      />
    </Box>
  );
}

