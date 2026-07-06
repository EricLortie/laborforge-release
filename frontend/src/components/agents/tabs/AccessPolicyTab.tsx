import React from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import LockIcon from '@mui/icons-material/Lock'
import PublicIcon from '@mui/icons-material/Public'
import {
  Alert,
  Box,
  Button,
  Skeleton,
  Stack,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AgentAccessPolicy,
  enableAgentChat,
  getAgentAccessPolicy,
  updateAgentAccessPolicy
} from '../../../api/accessPolicy'
import { useEcosystem } from '../../EcosystemProvider'
import { AccessPolicyEditor } from '../../settings/AccessPolicyEditor'
import { GameChip } from '../../game'
/**
 * AccessPolicyTab Component
 * 
 * Tab for editing agent access policies in the agent edit form.
 * Wraps the AccessPolicyEditor component with agent-specific data fetching.
 */

interface AccessPolicyTabProps {
  agentId: number;
  agentName?: string;
}

export function AccessPolicyTab({ agentId, agentName }: AccessPolicyTabProps) {
  const { id: ecosystemId } = useEcosystem();
  const queryClient = useQueryClient();

  // Fetch current access policy
  const {
    data: policy,
    isLoading,
    error,
    refetch,
  } = useQuery({
    queryKey: ['agent-access-policy', agentId],
    queryFn: () => getAgentAccessPolicy(agentId, ecosystemId),
    enabled: !!agentId,
  });

  // Update mutation
  const updateMutation = useMutation({
    mutationFn: (updates: Partial<AgentAccessPolicy>) =>
      updateAgentAccessPolicy(agentId, updates, ecosystemId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['agent-access-policy', agentId] });
      queryClient.invalidateQueries({ queryKey: ['agent', agentId] });
    },
  });

  // Quick action: Enable chat
  const enableChatMutation = useMutation({
    mutationFn: () => enableAgentChat(agentId, 20),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['agent-access-policy', agentId] });
      refetch();
    },
  });

  if (isLoading) {
    return (
      <Box sx={{ p: 2 }}>
        <Skeleton variant="rectangular" height={200} sx={{ mb: 2 }} />
        <Skeleton variant="rectangular" height={150} />
      </Box>
    );
  }

  if (error) {
    return (
      <Alert severity="error" sx={{ m: 2 }}>
        Error loading access policy: {error instanceof Error ? error.message : 'Unknown error'}
      </Alert>
    );
  }

  if (!policy) {
    return (
      <Alert severity="info" sx={{ m: 2 }}>
        No access policy data available.
      </Alert>
    );
  }

  const handleSave = async (updates: Partial<AgentAccessPolicy>) => {
    await updateMutation.mutateAsync(updates);
  };

  const isPublic = policy.access_level === 'public' || policy.access_level === 'interactive';
  const chatEnabled = policy.chat_policy !== 'disabled';

  return (
    <Box>
      {/* Header */}
      <Box sx={{ mb: 3 }}>
        <Typography variant="h6" gutterBottom>
          Access Policy for {agentName || 'Agent'}
        </Typography>
        <Typography variant="body2" color="text.secondary">
          Control who can discover, view, and interact with this agent.
        </Typography>
      </Box>

      {/* Current Status */}
      <Box sx={{ mb: 3, p: 2, bgcolor: 'background.paper', borderRadius: 1, border: 1, borderColor: 'divider' }}>
        <Typography variant="subtitle2" gutterBottom>
          Current Status
        </Typography>
        <Stack direction="row" spacing={1} flexWrap="wrap" sx={{ mb: 2 }}>
          <GameChip
            icon={isPublic ? <PublicIcon /> : <LockIcon />}
            label={policy.access_level === 'inherit' ? 'Inherits from Ecosystem' : policy.access_level.replace('-', ' ').replace(/\b\w/g, l => l.toUpperCase())}
            color={isPublic ? 'success' : policy.access_level === 'inherit' ? 'default' : 'warning'}
            size="small"
          />
          {policy.listed && <GameChip label="Listed" size="small" color="primary" />}
          {policy.featured && <GameChip label="Featured" size="small" color="secondary" />}
          <GameChip
            icon={<ChatIcon />}
            label={chatEnabled ? `Chat: ${policy.chat_policy}` : 'Chat Disabled'}
            color={chatEnabled ? 'success' : 'default'}
            size="small"
          />
        </Stack>

        {/* Quick Actions */}
        {!chatEnabled && (
          <Box>
            <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 1 }}>
              Quick Actions
            </Typography>
            <Button
              variant="outlined"
              size="small"
              startIcon={<ChatIcon />}
              onClick={() => enableChatMutation.mutate()}
              disabled={enableChatMutation.isPending}
            >
              Enable Public Chat (20/hr)
            </Button>
          </Box>
        )}
      </Box>

      {/* Inheritance Notice */}
      {policy.access_level === 'inherit' && (
        <Alert severity="info" sx={{ mb: 2 }}>
          This agent inherits its access level from the ecosystem. To set a specific access level, change it from "Inherit" to another option.
        </Alert>
      )}

      {/* Mutation Feedback */}
      {updateMutation.isError && (
        <Alert severity="error" sx={{ mb: 2 }}>
          Failed to update: {updateMutation.error instanceof Error ? updateMutation.error.message : 'Unknown error'}
        </Alert>
      )}

      {enableChatMutation.isSuccess && (
        <Alert severity="success" sx={{ mb: 2 }}>
          Public chat enabled! Rate limit: 20 chats/hour.
        </Alert>
      )}

      {/* Access Policy Editor */}
      <AccessPolicyEditor
        resourceType="agent"
        resourceId={agentId}
        currentPolicy={policy}
        onSave={handleSave}
        loading={updateMutation.isPending}
      />
    </Box>
  );
}

export default AccessPolicyTab;

