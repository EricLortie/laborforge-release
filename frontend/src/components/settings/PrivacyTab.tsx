import React, { useCallback, useEffect, useRef } from 'react'
import LockIcon from '@mui/icons-material/Lock'
import PublicIcon from '@mui/icons-material/Public'
import {
  Alert,
  Box,
  Button,
  Stack,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  EcosystemAccessPolicy,
  getEcosystemAccessPolicy,
  makeEcosystemPrivate,
  makeEcosystemPublic,
  updateEcosystemAccessPolicy
} from '../../api/accessPolicy'
import { useSettings } from '../../contexts/SettingsContext'
import { AuthenticatedSectionCard } from '../authenticated'
import { DiscoveryPageHeader } from '../common'
import { useEcosystem } from '../EcosystemProvider'
import { LoadingIndicator } from '../loading'
import { AccessPolicyEditor } from './AccessPolicyEditor'
import { GameChip } from '../game'
/**
 * Privacy Tab (Access Policy Settings)
 * 
 * Wrapper component that fetches ecosystem access policy and renders AccessPolicyEditor.
 * This tab is shown in the ecosystem settings sidebar under "Privacy & Access".
 * 
 * Integrates with the global SettingsSaveBar for save/reset actions.
 */

export function PrivacyTab() {
  const { id: ecosystemId, userRole, name: ecosystemName } = useEcosystem();
  const queryClient = useQueryClient();
  const { 
    setIsDirty, 
    registerCustomSaveHandler, 
    unregisterCustomSaveHandler 
  } = useSettings();
  
  // Ref to access AccessPolicyEditor's save/reset functions
  const editorActionsRef = useRef<{ save: () => Promise<void>; reset: () => void } | null>(null);

  // Fetch current access policy
  const {
    data: policy,
    isLoading,
    error,
    refetch,
  } = useQuery({
    queryKey: ['ecosystem-access-policy', ecosystemId],
    queryFn: () => getEcosystemAccessPolicy(ecosystemId!),
    enabled: !!ecosystemId,
  });

  // Update mutation
  const updateMutation = useMutation({
    mutationFn: (updates: Partial<EcosystemAccessPolicy>) =>
      updateEcosystemAccessPolicy(ecosystemId!, updates),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['ecosystem-access-policy', ecosystemId] });
    },
  });

  // Handle dirty state changes from AccessPolicyEditor
  const handleDirtyChange = useCallback((isDirty: boolean) => {
    setIsDirty(isDirty);
  }, [setIsDirty]);

  // Register custom save/reset handlers when component mounts
  useEffect(() => {
    const saveHandler = async () => {
      if (editorActionsRef.current) {
        await editorActionsRef.current.save();
        refetch(); // Refresh data after save
      }
    };
    
    const resetHandler = () => {
      if (editorActionsRef.current) {
        editorActionsRef.current.reset();
      }
    };
    
    registerCustomSaveHandler(saveHandler, resetHandler);
    
    // Cleanup on unmount
    return () => {
      unregisterCustomSaveHandler();
      setIsDirty(false);
    };
  }, [registerCustomSaveHandler, unregisterCustomSaveHandler, setIsDirty, refetch]);

  // Quick action mutations
  const makePublicMutation = useMutation({
    mutationFn: () => makeEcosystemPublic(ecosystemId!),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['ecosystem-access-policy', ecosystemId] });
      refetch();
    },
  });

  const makePrivateMutation = useMutation({
    mutationFn: () => makeEcosystemPrivate(ecosystemId!),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['ecosystem-access-policy', ecosystemId] });
      refetch();
    },
  });

  const isAdmin = userRole === 'admin' || userRole === 'owner' || userRole === 'superuser';

  if (!isAdmin) {
    return (
      <Alert severity="warning">
        You need admin permissions to manage privacy settings.
      </Alert>
    );
  }

  if (isLoading) {
    return <LoadingIndicator message="Loading access policy..." />;
  }

  if (error) {
    return (
      <Alert severity="error">
        Error loading access policy: {error instanceof Error ? error.message : 'Unknown error'}
      </Alert>
    );
  }

  if (!policy) {
    return (
      <Alert severity="info">
        No access policy data available.
      </Alert>
    );
  }

  const handleSave = async (updates: Partial<EcosystemAccessPolicy>) => {
    await updateMutation.mutateAsync(updates);
  };

  const isPublic = policy.access_level === 'public' || policy.access_level === 'interactive' || policy.access_level === 'community';

  return (
    <Box>
      <DiscoveryPageHeader
        title="Privacy & Access Policy"
        description={`Control who can discover, view, and interact with ${ecosystemName}.`}
        size="sm"
        marginBottom={3}
      />

      {/* Current Status */}
      <AuthenticatedSectionCard
        title="Current Status"
        description="Review the current public/private state and apply quick visibility changes."
        sx={{ mb: 3 }}
      >
        <Stack direction="row" spacing={1} flexWrap="wrap" sx={{ mb: 2 }}>
          <GameChip
            icon={isPublic ? <PublicIcon /> : <LockIcon />}
            label={policy.access_level.replace('-', ' ').replace(/\b\w/g, l => l.toUpperCase())}
            color={isPublic ? 'success' : 'default'}
            size="small"
          />
          {policy.listed && <GameChip label="Listed" size="small" color="primary" />}
          {policy.indexable && <GameChip label="SEO Enabled" size="small" />}
          {policy.featured && <GameChip label="Featured" size="small" color="secondary" />}
          {policy.verified && <GameChip label="Verified" size="small" color="success" />}
        </Stack>

        {/* Quick Actions */}
        <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 1 }}>
          Quick Actions
        </Typography>
        <Stack direction="row" spacing={1}>
          {!isPublic && (
            <Button
              variant="outlined"
              size="small"
              startIcon={<PublicIcon />}
              onClick={() => makePublicMutation.mutate()}
              disabled={makePublicMutation.isPending}
            >
              Make Public
            </Button>
          )}
          {isPublic && (
            <Button
              variant="outlined"
              size="small"
              startIcon={<LockIcon />}
              onClick={() => makePrivateMutation.mutate()}
              disabled={makePrivateMutation.isPending}
            >
              Make Private
            </Button>
          )}
        </Stack>
      </AuthenticatedSectionCard>

      {/* Mutation Feedback */}
      {updateMutation.isError && (
        <Alert severity="error" sx={{ mb: 2 }}>
          Failed to update: {updateMutation.error instanceof Error ? updateMutation.error.message : 'Unknown error'}
        </Alert>
      )}

      {makePublicMutation.isSuccess && (
        <Alert severity="success" sx={{ mb: 2 }}>
          Ecosystem is now public and listed!
        </Alert>
      )}

      {makePrivateMutation.isSuccess && (
        <Alert severity="success" sx={{ mb: 2 }}>
          Ecosystem is now private.
        </Alert>
      )}

      {/* Access Policy Editor */}
      <AccessPolicyEditor
        resourceType="ecosystem"
        resourceId={ecosystemId!}
        currentPolicy={policy}
        onSave={handleSave}
        loading={updateMutation.isPending}
        disabled={!isAdmin}
        hideControls={true}
        onDirtyChange={handleDirtyChange}
        actionsRef={editorActionsRef}
      />
    </Box>
  );
}

export default PrivacyTab;
