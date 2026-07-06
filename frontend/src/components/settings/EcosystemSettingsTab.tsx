import React, { useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import AutoAwesomeIcon from '@mui/icons-material/AutoAwesome'
import CancelIcon from '@mui/icons-material/Cancel'
import CloudIcon from '@mui/icons-material/Cloud'
import ComputerIcon from '@mui/icons-material/Computer'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import ImageIcon from '@mui/icons-material/Image'
import RefreshIcon from '@mui/icons-material/Refresh'
import SaveIcon from '@mui/icons-material/Save'
import StorageIcon from '@mui/icons-material/Storage'
import UploadIcon from '@mui/icons-material/Upload'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  FormControl,
  FormControlLabel,
  Grid,
  IconButton,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Snackbar,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import { useQueryClient } from '@tanstack/react-query'
import axios from 'axios'
import { api } from '../../api'
import { useEcosystem } from '../../components/EcosystemProvider'
import { ADMIN_ECOSYSTEM_ID, isAdminEcosystem } from '../../constants/ecosystems'
import { useSettings } from '../../contexts/SettingsContext'
import { useDebouncedFieldUpdate, useDebouncedNestedFieldUpdate } from '../../utils/formUtils'
import { AuthenticatedSectionCard } from '../authenticated'
import { type TypingIndicatorStyle } from '../chat/TypingPlaceholderVariants'
import { DiscoveryPageHeader } from '../common'
import ImageModal from '../common/ImageModal'
import { ResponsiveImage } from '../common/ResponsiveImage'
import MCPToolSelectorModal from '../mcp/MCPToolSelectorModal'
import { SeoOverridesPanel } from '../seo/SeoOverridesPanel'
import AgentCheckinConfigSection from './AgentCheckinConfigSection'
import BrandingPromptEditor from './BrandingPromptEditor'
import EcosystemDefaultToolsTab from './EcosystemDefaultToolsTab'
import TypingIndicatorSelector from './TypingIndicatorSelector'
import { GameChip, GameTooltip } from '../game'

export default function EcosystemSettingsTab() {
  const { form, updateFormField, updateNestedField, setForm } = useSettings();
  const queryClient = useQueryClient();
  const {
    id: ecosystemId,
    name: ecosystemName,
    description: ecosystemDescription,
    contact_email: ecosystemContactEmail,
    ecosystem_prompt: ecosystemPrompt,
    default_chunk_size: ecosystemChunkSize,
    default_chunk_overlap: ecosystemChunkOverlap,
    default_vector_collection: ecosystemVectorCollection,
    cover_photo_url: ecosystemCoverPhotoUrl,
    logo_url: ecosystemLogoUrl,
    content_views: ecosystemContentViews,
    ga_measurement_id: ecosystemGaMeasurementId,
    refreshEcosystem
  } = useEcosystem();
  
  const debouncedFieldUpdate = useDebouncedFieldUpdate(updateFormField, 300);
  const debouncedNestedUpdate = useDebouncedNestedFieldUpdate(updateNestedField, 300);
  
  // Get capability models from context (includes image_generation)
  const { capabilityModels } = useSettings();
  
  const [saveStatus, setSaveStatus] = useState<'idle' | 'saving' | 'success' | 'error'>('idle');
  const [saveMessage, setSaveMessage] = useState('');
  const [lastPutSucceeded, setLastPutSucceeded] = useState(false);
  
  // Tool selector modals
  const [includeToolsModalOpen, setIncludeToolsModalOpen] = useState(false);
  const [excludeToolsModalOpen, setExcludeToolsModalOpen] = useState(false);
  
  // Image upload state
  const [logoFile, setLogoFile] = useState<File | null>(null);
  const [logoPreview, setLogoPreview] = useState<string | null>(null);
  const [logoUploading, setLogoUploading] = useState(false);
  const [coverPhotoFile, setCoverPhotoFile] = useState<File | null>(null);
  const [coverPhotoPreview, setCoverPhotoPreview] = useState<string | null>(null);
  const [coverPhotoUploading, setCoverPhotoUploading] = useState(false);
  
  // AI generation state
  const [logoGenerating, setLogoGenerating] = useState(false);
  const [coverPhotoGenerating, setCoverPhotoGenerating] = useState(false);
  const [logoExecutionId, setLogoExecutionId] = useState<number | null>(null);
  const [coverPhotoExecutionId, setCoverPhotoExecutionId] = useState<number | null>(null);
  const [logoError, setLogoError] = useState<string | null>(null);
  const [coverPhotoError, setCoverPhotoError] = useState<string | null>(null);
  
  // Prompt editor state
  const [promptEditorType, setPromptEditorType] = useState<'logo' | 'cover_photo' | null>(null);
  
  // Snackbar state
  const [snackbar, setSnackbar] = useState<{
    open: boolean;
    message: string;
    severity: 'success' | 'error' | 'warning' | 'info';
  }>({ open: false, message: '', severity: 'info' });

  const [agentOpsTriggering, setAgentOpsTriggering] = useState<'none' | 'checkin' | 'autonomy'>('none');
  
  // Image modal state
  const [imageModalOpen, setImageModalOpen] = useState(false);
  const [modalImageUrl, setModalImageUrl] = useState('');
  const [modalImageTitle, setModalImageTitle] = useState('');
  
  // Derive image generation availability from capability models
  const imageGenerationAvailable = React.useMemo(() => {
    const imageGenModel = capabilityModels?.image_generation;
    return imageGenModel && 
           imageGenModel !== 'none' && 
           !imageGenModel.includes('disabled');
  }, [capabilityModels]);
  
  // Local state for form inputs (to fix text input issue)
  const [localFormData, setLocalFormData] = useState({
    name: ecosystemName || '',
    description: ecosystemDescription || '',
    contact_email: ecosystemContactEmail || '',
    ecosystem_prompt: ecosystemPrompt || '',
    default_chunk_size: ecosystemChunkSize || 512,
    default_chunk_overlap: ecosystemChunkOverlap || 100,
    default_vector_collection: ecosystemVectorCollection || 'default',
    cover_photo_url: '', // Will be loaded from useEcosystem
    logo_url: '', // Will be loaded from useEcosystem
    ga_measurement_id: ecosystemGaMeasurementId || '',
  });
  
  // Update local form data when ecosystem data changes
  React.useEffect(() => {
    setLocalFormData({
      name: ecosystemName || '',
      description: ecosystemDescription || '',
      contact_email: ecosystemContactEmail || '',
      ecosystem_prompt: ecosystemPrompt || '',
      default_chunk_size: ecosystemChunkSize || 512,
      default_chunk_overlap: ecosystemChunkOverlap || 100,
      default_vector_collection: ecosystemVectorCollection || 'default',
      cover_photo_url: ecosystemCoverPhotoUrl || '',
      logo_url: ecosystemLogoUrl || '',
      ga_measurement_id: ecosystemGaMeasurementId || '',
    });
  }, [ecosystemName, ecosystemDescription, ecosystemContactEmail, ecosystemPrompt, ecosystemChunkSize, ecosystemChunkOverlap, ecosystemVectorCollection, ecosystemCoverPhotoUrl, ecosystemLogoUrl, ecosystemGaMeasurementId]);
  
  // Handle local form field changes
  const handleLocalFieldChange = (field: string, value: any) => {
    setLocalFormData(prev => ({
      ...prev,
      [field]: value
    }));
  };

  // Ensure form.settings is initialized so nested writes (updateNestedField
  // with a ['settings', ...] path) don't crash on an undefined parent.
  // IMPORTANT: use setForm here, NOT updateNestedField — updateNestedField
  // calls setIsDirty(true), which would mark the form dirty purely from this
  // mount-time hydration write and surface a false "Unsaved Changes" badge on
  // every fresh load (the global settings form never carries a `settings` key
  // initially, so this effect always fires). setForm seeds the key without
  // touching the dirty flag.
  React.useEffect(() => {
    if (form && !form.settings) {
      setForm((prev: any) => ({ ...prev, settings: {} }));
    }
  }, [form, setForm]);

  // Brand palette editing (stored in ecosystems.settings.brand_palette)
  const brandPalette = (form?.settings?.brand_palette || {}) as { primary?: string; secondary?: string }
  const brandPrimary = typeof brandPalette.primary === 'string' ? brandPalette.primary : ''
  const brandSecondary = typeof brandPalette.secondary === 'string' ? brandPalette.secondary : ''

  // Conversation summarization cadence (stored in ecosystems.settings.summarization)
  const summarizationSettings = (form?.settings?.summarization || {}) as any
  const summarizationEnabled = Boolean(summarizationSettings.enabled)

  // Memory extraction settings
  const memorySettings = (form?.settings?.memory || {}) as any
  const memoryExtractionMode = (memorySettings.extraction_mode || 'batch') as 'batch' | 'immediate'
  const memoryExtractionThreshold = Number(memorySettings.extraction_threshold || 3)

  const setBrandPaletteField = (field: 'primary' | 'secondary', value: string) => {
    updateNestedField(['settings', 'brand_palette'], {
      ...(form.settings?.brand_palette || {}),
      [field]: value,
    })
  }

  // Render inheritance indicator for a field
  const renderInheritanceIndicator = (fieldName: string) => {
    // For admin ecosystem, all fields are system defaults
    if (isAdminEcosystem(ecosystemId)) {
      return (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <GameChip 
            label="System Default" 
            size="small" 
            color="success" 
            variant="outlined"
            icon={<CloudIcon />}
          />
        </Box>
      );
    }
    
    // For other ecosystems, check inheritance status
    const isInherited = form._inheritance?.overrides?.[fieldName] === false;
    
    return (
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
        {isInherited && (
          <GameChip 
            label="Inherited from System" 
            size="small" 
            color="info" 
            variant="outlined"
            icon={<CloudIcon />}
          />
        )}
        {!isInherited && (
          <GameChip 
            label="Overridden" 
            size="small" 
            color="warning" 
            variant="outlined"
          />
        )}
      </Box>
    );
  };

  // Handle save operation
  const handleSave = async () => {
    setSaveStatus('saving');
    setLastPutSucceeded(false);
    try {
      // Prepare the update payload using local form data
      const updatePayload = {
        name: localFormData.name,
        description: localFormData.description,
        contact_email: localFormData.contact_email,
        ecosystem_prompt: localFormData.ecosystem_prompt,
        ga_measurement_id: localFormData.ga_measurement_id || null, // Send null to clear
        settings: {
          ...(form.settings || {}),
          chunking_config: {
            ...(form.settings?.chunking_config || {}),
            default_chunk_size: localFormData.default_chunk_size,
            default_chunk_overlap: localFormData.default_chunk_overlap,
          },
          vector: {
            ...(form.settings?.vector || {}),
            default_collection: localFormData.default_vector_collection,
          },
        }
      };

      // Call the backend API to update the ecosystem
      const response = await axios.put(`/api/admin/ecosystems/${ecosystemId}`, updatePayload);
      
      if (response.status === 200) {
        // Mark PUT success immediately and show green toast now
        setLastPutSucceeded(true);
        setSaveStatus('success');
        setSaveMessage('Ecosystem settings saved successfully');

        // Refresh ecosystem data in the background; if refresh fails,
        // keep the success toast (don’t flip to error)
        try {
          // Small delay to ensure commit visibility
          await new Promise(resolve => setTimeout(resolve, 100));
          console.log('Refreshing ecosystem data after save...');
          await refreshEcosystem();
          console.log('Ecosystem data refreshed');
        } catch (refreshErr) {
          console.warn('Refresh after save failed; keeping success toast.', refreshErr);
        }
      } else {
        throw new Error('Failed to save ecosystem settings');
      }
    } catch (error: any) {
      console.error('Error saving ecosystem settings:', error);
      // Only show red toast if the PUT itself failed
      if (!lastPutSucceeded) {
        setSaveStatus('error');
        setSaveMessage(error.response?.data?.detail || 'Failed to save ecosystem settings');
      }
    }
  };

  const triggerEcosystemAgentOps = async (taskType: 'agent_check_in' | 'agent_autonomy_moment') => {
    if (!ecosystemId) return;
    try {
      setAgentOpsTriggering(taskType === 'agent_check_in' ? 'checkin' : 'autonomy');
      const resp = await api.post(`/api/scheduler/agent-ops/ecosystems/${ecosystemId}/trigger`, { task_type: taskType });
      const triggered = resp?.data?.triggered ?? 0;
      const skipped = resp?.data?.skipped_paused ?? 0;
      setSnackbar({
        open: true,
        severity: 'success',
        message: `Queued ${triggered} tasks (${skipped} paused)`,
      });
    } catch (e: any) {
      setSnackbar({
        open: true,
        severity: 'error',
        message: e?.response?.data?.detail || e?.message || 'Failed to trigger tasks',
      });
    } finally {
      setAgentOpsTriggering('none');
    }
  };

  // Handle reset to system default
  const handleResetToDefault = (fieldName: string) => {
    // TODO: Implement reset functionality
    console.log(`Reset ${fieldName} to system default`);
  };

  // Close snackbar
  const handleCloseSnackbar = () => {
    setSaveStatus('idle');
  };

  // Logo upload handlers
  const handleLogoSelect = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (file) {
      setLogoFile(file);
      const reader = new FileReader();
      reader.onloadend = () => {
        setLogoPreview(reader.result as string);
      };
      reader.readAsDataURL(file);
    }
  };

  const handleLogoUpload = async () => {
    if (!logoFile) return;
    
    setLogoUploading(true);
    try {
      const formData = new FormData();
      formData.append('file', logoFile);
      
      const response = await axios.post(`/api/ecosystems/${ecosystemId}/logo`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      });
      
      if (response.data.success) {
        setSaveStatus('success');
        setSaveMessage('Logo uploaded successfully');
        setLogoFile(null);
        setLogoPreview(null);
        // Refresh ecosystem data to get new logo URL
        await refreshEcosystem();
      }
    } catch (error: any) {
      console.error('Error uploading logo:', error);
      setSaveStatus('error');
      setSaveMessage(error.response?.data?.detail || 'Failed to upload logo');
    } finally {
      setLogoUploading(false);
    }
  };

  const handleLogoDelete = async () => {
    if (!window.confirm('Are you sure you want to delete the ecosystem logo?')) return;
    
    try {
      await axios.delete(`/api/ecosystems/${ecosystemId}/logo`);
      setSaveStatus('success');
      setSaveMessage('Logo deleted successfully');
      // Refresh ecosystem data
      await refreshEcosystem();
    } catch (error: any) {
      console.error('Error deleting logo:', error);
      setSaveStatus('error');
      setSaveMessage(error.response?.data?.detail || 'Failed to delete logo');
    }
  };

  const handleCancelLogoUpload = () => {
    setLogoFile(null);
    setLogoPreview(null);
  };

  // Cover photo upload handlers
  const handleCoverPhotoSelect = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (file) {
      setCoverPhotoFile(file);
      const reader = new FileReader();
      reader.onloadend = () => {
        setCoverPhotoPreview(reader.result as string);
      };
      reader.readAsDataURL(file);
    }
  };

  const handleCoverPhotoUpload = async () => {
    if (!coverPhotoFile) return;
    
    setCoverPhotoUploading(true);
    try {
      const formData = new FormData();
      formData.append('file', coverPhotoFile);
      
      const response = await axios.post(`/api/ecosystems/${ecosystemId}/cover-photo`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      });
      
      if (response.data.success) {
        setSaveStatus('success');
        setSaveMessage('Cover photo uploaded successfully');
        setCoverPhotoFile(null);
        setCoverPhotoPreview(null);
        // Refresh ecosystem data to get new cover photo URL
        await refreshEcosystem();
      }
    } catch (error: any) {
      console.error('Error uploading cover photo:', error);
      setSaveStatus('error');
      setSaveMessage(error.response?.data?.detail || 'Failed to upload cover photo');
    } finally {
      setCoverPhotoUploading(false);
    }
  };

  const handleCoverPhotoDelete = async () => {
    if (!window.confirm('Are you sure you want to delete the ecosystem cover photo?')) return;
    
    try {
      await axios.delete(`/api/ecosystems/${ecosystemId}/cover-photo`);
      setSaveStatus('success');
      setSaveMessage('Cover photo deleted successfully');
      // Refresh ecosystem data
      await refreshEcosystem();
    } catch (error: any) {
      console.error('Error deleting cover photo:', error);
      setSaveStatus('error');
      setSaveMessage(error.response?.data?.detail || 'Failed to delete cover photo');
    }
  };

  const handleCancelCoverPhotoUpload = () => {
    setCoverPhotoFile(null);
    setCoverPhotoPreview(null);
  };

  // AI generation handlers
  const handleGenerateLogo = async () => {
    if (!ecosystemId) return;
    
    const initialLogoUrl = ecosystemLogoUrl;
    console.log('[Logo] Initial URL:', initialLogoUrl);
    setLogoGenerating(true);
    setLogoError(null); // Clear previous errors
    setLogoExecutionId(null);
    
    try {
      const response = await axios.post(`/api/ecosystems/${ecosystemId}/generate-branding`, {
        image_type: 'logo'
      });
      
      if (response.data.success) {
        const executionId = response.data.execution_id;
        setLogoExecutionId(executionId);
        setSaveStatus('success');
        setSaveMessage(`Logo generation started! Checking progress...`);
        
        // Poll execution status instead of just polling for image URL
        let attempts = 0;
        const maxAttempts = 30; // 60 seconds total (2s * 30)
        const pollInterval = setInterval(async () => {
          attempts++;
          
          try {
            // First, check execution status if we have execution_id
            if (executionId) {
              const statusResponse = await axios.get(
                `/api/ecosystems/${ecosystemId}/generate-branding/${executionId}/status`
              );
              
              const status = statusResponse.data.status;
              
              if (status === 'failed') {
                clearInterval(pollInterval);
                setLogoGenerating(false);
                setSaveStatus('error');
                const errorMsg = statusResponse.data.error_message || 'Logo generation failed';
                setLogoError(errorMsg);
                setSaveMessage(`Generation failed: ${errorMsg}`);
                setSnackbar({
                  open: true,
                  message: `Logo generation failed: ${errorMsg}`,
                  severity: 'error'
                });
                return;
              }
              
              if (status === 'completed') {
                // Execution completed, now check if image URL changed
                const ecoResponse = await axios.get(`/api/admin/ecosystems/${ecosystemId}`);
                const newLogoUrl = ecoResponse.data.logo_url;
                
                if (newLogoUrl && newLogoUrl !== initialLogoUrl) {
                  clearInterval(pollInterval);
                  setLogoGenerating(false);
                  setSaveStatus('success');
                  setSaveMessage('Logo generated successfully!');
                  setSnackbar({
                    open: true,
                    message: 'Logo generated successfully!',
                    severity: 'success'
                  });
                  await refreshEcosystem();
                  return;
                }
              }
            } else {
              // Fallback: old behavior (poll for image URL change)
              const ecoResponse = await axios.get(`/api/admin/ecosystems/${ecosystemId}`);
              const newLogoUrl = ecoResponse.data.logo_url;
              
              if (newLogoUrl && newLogoUrl !== initialLogoUrl) {
                clearInterval(pollInterval);
                setLogoGenerating(false);
                setSaveStatus('success');
                setSaveMessage('Logo generated successfully!');
                setSnackbar({
                  open: true,
                  message: 'Logo generated successfully!',
                  severity: 'success'
                });
                await refreshEcosystem();
                return;
              }
            }
          } catch (error) {
            console.error('[Logo] Error polling:', error);
            // Don't stop polling on individual errors
          }
          
          // Timeout after max attempts
          if (attempts >= maxAttempts) {
            clearInterval(pollInterval);
            setLogoGenerating(false);
            setSaveStatus('warning');
            setSaveMessage('Logo generation is taking longer than expected. Please refresh the page to check status.');
            setSnackbar({
              open: true,
              message: 'Logo generation is taking longer than expected. Please refresh the page.',
              severity: 'warning'
            });
          }
        }, 2000);
      }
    } catch (error: any) {
      console.error('Error generating logo:', error);
      setSaveStatus('error');
      const errorMsg = error.response?.data?.detail || 'Failed to generate logo';
      setLogoError(errorMsg);
      setSaveMessage(errorMsg);
      setLogoGenerating(false);
      setSnackbar({
        open: true,
        message: errorMsg,
        severity: 'error'
      });
    }
  };

  // Image modal handler
  const handleImageClick = (imageUrl: string, title: string) => {
    setModalImageUrl(imageUrl);
    setModalImageTitle(title);
    setImageModalOpen(true);
  };

  const handleGenerateCoverPhoto = async () => {
    if (!ecosystemId) return;
    
    const initialCoverPhotoUrl = ecosystemCoverPhotoUrl;
    console.log('[CoverPhoto] Initial URL:', initialCoverPhotoUrl);
    setCoverPhotoGenerating(true);
    setCoverPhotoError(null); // Clear previous errors
    setCoverPhotoExecutionId(null);
    
    try {
      const response = await axios.post(`/api/ecosystems/${ecosystemId}/generate-branding`, {
        image_type: 'cover_photo'
      });
      
      if (response.data.success) {
        const executionId = response.data.execution_id;
        setCoverPhotoExecutionId(executionId);
        setSaveStatus('success');
        setSaveMessage(`Cover photo generation started! Checking progress...`);
        
        // Poll execution status instead of just polling for image URL
        let attempts = 0;
        const maxAttempts = 30; // 60 seconds total (2s * 30)
        const pollInterval = setInterval(async () => {
          attempts++;
          
          try {
            // First, check execution status if we have execution_id
            if (executionId) {
              const statusResponse = await axios.get(
                `/api/ecosystems/${ecosystemId}/generate-branding/${executionId}/status`
              );
              
              const status = statusResponse.data.status;
              
              if (status === 'failed') {
                clearInterval(pollInterval);
                setCoverPhotoGenerating(false);
                setSaveStatus('error');
                const errorMsg = statusResponse.data.error_message || 'Cover photo generation failed';
                setCoverPhotoError(errorMsg);
                setSaveMessage(`Generation failed: ${errorMsg}`);
                setSnackbar({
                  open: true,
                  message: `Cover photo generation failed: ${errorMsg}`,
                  severity: 'error'
                });
                return;
              }
              
              if (status === 'completed') {
                // Execution completed, now check if image URL changed
                const ecoResponse = await axios.get(`/api/admin/ecosystems/${ecosystemId}`);
                const newCoverPhotoUrl = ecoResponse.data.cover_photo_url;
                
                if (newCoverPhotoUrl && newCoverPhotoUrl !== initialCoverPhotoUrl) {
                  clearInterval(pollInterval);
                  setCoverPhotoGenerating(false);
                  setSaveStatus('success');
                  setSaveMessage('Cover photo generated successfully!');
                  setSnackbar({
                    open: true,
                    message: 'Cover photo generated successfully!',
                    severity: 'success'
                  });
                  await refreshEcosystem();
                  return;
                }
              }
            } else {
              // Fallback: old behavior (poll for image URL change)
              const ecoResponse = await axios.get(`/api/admin/ecosystems/${ecosystemId}`);
              const newCoverPhotoUrl = ecoResponse.data.cover_photo_url;
              
              if (newCoverPhotoUrl && newCoverPhotoUrl !== initialCoverPhotoUrl) {
                clearInterval(pollInterval);
                setCoverPhotoGenerating(false);
                setSaveStatus('success');
                setSaveMessage('Cover photo generated successfully!');
                setSnackbar({
                  open: true,
                  message: 'Cover photo generated successfully!',
                  severity: 'success'
                });
                await refreshEcosystem();
                return;
              }
            }
          } catch (error) {
            console.error('[CoverPhoto] Error polling:', error);
            // Don't stop polling on individual errors
          }
          
          // Timeout after max attempts
          if (attempts >= maxAttempts) {
            clearInterval(pollInterval);
            setCoverPhotoGenerating(false);
            setSaveStatus('warning');
            setSaveMessage('Cover photo generation is taking longer than expected. Please refresh the page to check status.');
            setSnackbar({
              open: true,
              message: 'Cover photo generation is taking longer than expected. Please refresh the page.',
              severity: 'warning'
            });
          }
        }, 2000);
      }
    } catch (error: any) {
      console.error('Error generating cover photo:', error);
      setSaveStatus('error');
      const errorMsg = error.response?.data?.detail || 'Failed to generate cover photo';
      setCoverPhotoError(errorMsg);
      setSaveMessage(errorMsg);
      setCoverPhotoGenerating(false);
      setSnackbar({
        open: true,
        message: errorMsg,
        severity: 'error'
      });
    }
  };

  // Section navigation for quick jumping
  const sections = [
    { id: 'basic-info', label: 'Basic Info' },
    { id: 'analytics', label: 'Analytics' },
    { id: 'behavior', label: 'Behavior' },
    { id: 'summarization', label: 'Summarization' },
    { id: 'memory', label: 'Memory' },
    { id: 'vector', label: 'Vector' },
    { id: 'prompts', label: 'Prompts' },
    { id: 'tools', label: 'Tools' },
    { id: 'ui', label: 'UI' },
    { id: 'content-views', label: 'Content' },
    { id: 'agent-checkin', label: 'Check-In' },
  ];

  return (
    <Box>
      <DiscoveryPageHeader
        title="Ecosystem Settings"
        description={
          isAdminEcosystem(ecosystemId)
            ? 'Configure system-wide settings and defaults for all ecosystems.'
            : `Configure settings specific to this ecosystem. System defaults are inherited from the admin ecosystem (ID ${ADMIN_ECOSYSTEM_ID}).`
        }
        size="sm"
        marginBottom={3}
        // Settings shell owns the page-level h1 ("Settings"); this tab body
        // is a section under it, so the header renders as h2 to avoid a
        // duplicate-h1 a11y violation. See DiscoveryPageHeader's
        // titleComponent prop for the contract.
        titleComponent="h2"
      />

      {/* Quick Navigation */}
      <Box
        sx={{
          mb: 3,
          p: 1.5,
          bgcolor: 'action.hover',
          borderRadius: 1,
          display: 'flex',
          flexWrap: 'wrap',
          gap: 1,
          alignItems: 'center',
        }}
      >
        <Typography variant="caption" sx={{ fontWeight: 600, color: 'text.secondary', mr: 1 }}>
          Jump to:
        </Typography>
        {sections.map((section) => (
          <GameChip
            key={section.id}
            label={section.label}
            size="small"
            variant="outlined"
            onClick={() => document.getElementById(section.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })}
            sx={{ cursor: 'pointer' }}
          />
        ))}
      </Box>

      {/* Save Controls */}
      <AuthenticatedSectionCard
        title="Save Controls"
        description="Persist ecosystem-level configuration changes to the current workspace."
        actions={
          <Button
            variant="contained"
            startIcon={<SaveIcon />}
            onClick={handleSave}
            disabled={saveStatus === 'saving'}
          >
            {saveStatus === 'saving' ? 'Saving...' : 'Save Ecosystem Settings'}
          </Button>
        }
        sx={{ mb: 3 }}
      />
      
      {/* Basic Information */}
      <AuthenticatedSectionCard
        id="basic-info"
        title="Basic Information"
        description="Workspace identity, branding, media, and visual theming."
        sx={{ mb: 3 }}
      >
        <Grid container spacing={2}>
          <Grid item xs={12} md={6}>
            <TextField
              label="Ecosystem Name"
              value={localFormData.name}
              onChange={(e) => handleLocalFieldChange('name', e.target.value)}
              fullWidth
              placeholder="Enter ecosystem name"
            />
          </Grid>
          <Grid item xs={12} md={6}>
            <TextField
              label="Contact Email"
              type="email"
              value={localFormData.contact_email}
              onChange={(e) => handleLocalFieldChange('contact_email', e.target.value)}
              fullWidth
              placeholder="contact@ecosystem.com"
            />
          </Grid>
          <Grid item xs={12}>
            <TextField
              label="Description"
              value={localFormData.description}
              onChange={(e) => handleLocalFieldChange('description', e.target.value)}
              fullWidth
              multiline
              rows={3}
              placeholder="Describe your ecosystem's purpose and focus..."
            />
          </Grid>

          {/* Cover Photo and Logo */}
          <Grid item xs={12}>
            <Typography variant="subtitle2" gutterBottom sx={{ mt: 2, display: 'flex', alignItems: 'center', gap: 1 }}>
              <ImageIcon />
              Branding
            </Typography>
            <Typography variant="caption" color="text.secondary">
              Upload images to your ecosystem's configured storage provider
            </Typography>
          </Grid>

          {/* Brand Palette */}
          <Grid item xs={12}>
            <Paper sx={{ p: 2, border: '1px solid', borderColor: 'divider' }}>
              <Typography variant="subtitle2" gutterBottom>
                Brand Palette
              </Typography>
              <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 2 }}>
                Defines the primary and secondary colors used to theme ecosystem pages.
              </Typography>

              <Grid container spacing={2}>
                <Grid item xs={12} md={6}>
                  <Box sx={{ display: 'flex', gap: 2, alignItems: 'center' }}>
                    <TextField
                      label="Primary (hex)"
                      value={brandPrimary}
                      onChange={(e) => setBrandPaletteField('primary', e.target.value)}
                      placeholder="#1a73e8"
                      fullWidth
                      inputProps={{ spellCheck: false }}
                    />
                    <TextField
                      aria-label="Primary color picker"
                      type="color"
                      value={brandPrimary || '#000000'}
                      onChange={(e) => setBrandPaletteField('primary', e.target.value)}
                      sx={{ width: 72, minWidth: 72 }}
                    />
                  </Box>
                </Grid>

                <Grid item xs={12} md={6}>
                  <Box sx={{ display: 'flex', gap: 2, alignItems: 'center' }}>
                    <TextField
                      label="Secondary (hex)"
                      value={brandSecondary}
                      onChange={(e) => setBrandPaletteField('secondary', e.target.value)}
                      placeholder="#673ab7"
                      fullWidth
                      inputProps={{ spellCheck: false }}
                    />
                    <TextField
                      aria-label="Secondary color picker"
                      type="color"
                      value={brandSecondary || '#000000'}
                      onChange={(e) => setBrandPaletteField('secondary', e.target.value)}
                      sx={{ width: 72, minWidth: 72 }}
                    />
                  </Box>
                </Grid>
              </Grid>
            </Paper>
          </Grid>

          {/* Theme Preset */}
          <Grid item xs={12}>
            <Paper sx={{ p: 2, border: '1px solid', borderColor: 'divider' }}>
              <Typography variant="subtitle2" gutterBottom>
                Ecosystem Theming
              </Typography>
              <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 2 }}>
                Toggle ecosystem-specific visual theming (brand palette + theme preset overrides).
              </Typography>

              <FormControlLabel
                control={
                  <Switch
                    checked={Boolean(form?.settings?.theming?.enabled)}
                    onChange={(e) => {
                      updateNestedField(['settings', 'theming'], {
                        ...(form.settings?.theming || {}),
                        enabled: e.target.checked,
                      })
                    }}
                  />
                }
                label={
                  <Box>
                    <Typography variant="body2">Enable ecosystem-specific theming</Typography>
                    <Typography variant="caption" color="text.secondary">
                      Off = use stable platform defaults from cascading config. On = apply this ecosystem&apos;s brand palette and theme preset.
                    </Typography>
                  </Box>
                }
                sx={{ mb: 2 }}
              />

              <Typography variant="subtitle2" gutterBottom>
                Theme Preset
              </Typography>
              <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 2 }}>
                Select a visual theme for ecosystem pages. Presets define colors, effects, and styling.
              </Typography>

              <FormControl fullWidth size="small">
                <InputLabel id="theme-preset-label">Preset</InputLabel>
                <Select
                  labelId="theme-preset-label"
                  value={(form?.settings?.theme?.preset as string) || ''}
                  label="Preset"
                  onChange={(e) => {
                    const newPreset = e.target.value || undefined
                    updateNestedField(['settings', 'theme'], {
                      ...(form.settings?.theme || {}),
                      preset: newPreset,
                    })
                  }}
                >
                  <MenuItem value="">
                    <em>Default (Neon Cyber)</em>
                  </MenuItem>
                  <MenuItem value="neon">Neon Cyber - Cyberpunk with cyan accents</MenuItem>
                  <MenuItem value="cozy">Cozy Warm - Warm amber tones, softer aesthetic</MenuItem>
                </Select>
              </FormControl>

              <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 1 }}>
                Brand palette colors (above) will override the preset's primary/secondary colors.
              </Typography>
            </Paper>
          </Grid>

          {/* View Page mode (page-as-data — DYNAMIC_PAGES.md) */}
          <Grid item xs={12}>
            <Paper sx={{ p: 2, border: '1px solid', borderColor: 'divider' }}>
              <Typography variant="subtitle2" gutterBottom>
                View Page
              </Typography>
              <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 2 }}>
                What this ecosystem&apos;s page serves when visited or linked within the app: the
                standard tabbed view, or its own custom landing composition.
              </Typography>

              <FormControl fullWidth size="small">
                <InputLabel id="view-mode-label">View mode</InputLabel>
                <Select
                  labelId="view-mode-label"
                  value={(form?.settings?.view_mode as string) || 'standard'}
                  label="View mode"
                  onChange={(e) => {
                    updateNestedField(['settings', 'view_mode'], e.target.value || 'standard')
                  }}
                >
                  <MenuItem value="standard">
                    Standard — tabbed ecosystem view (agents, content, jobs…)
                  </MenuItem>
                  <MenuItem value="landing">
                    Landing — this ecosystem&apos;s custom landing page
                  </MenuItem>
                </Select>
              </FormControl>

              <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 1 }}>
                &ldquo;Landing&rdquo; requires a saved landing composition; otherwise the standard
                view is shown.
              </Typography>
            </Paper>
          </Grid>

          {/* Cover Photo Upload */}
          <Grid item xs={12} md={6}>
            <Paper sx={{ p: 2, border: '1px solid', borderColor: 'divider' }}>
              <Typography variant="subtitle2" gutterBottom>
                Cover Photo
              </Typography>
              <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 2 }}>
                Banner image for ecosystem cards (recommended: 800x200px, max 20MB)
              </Typography>

              {/* Error Alert */}
              {coverPhotoError && (
                <Alert 
                  severity="error" 
                  sx={{ mb: 2 }}
                  onClose={() => setCoverPhotoError(null)}
                >
                  <Typography variant="body2" component="div">
                    <strong>Generation Failed</strong>
                    <br />
                    {coverPhotoError}
                  </Typography>
                  {coverPhotoExecutionId && (
                    <Typography variant="caption" display="block" sx={{ mt: 1 }}>
                      Execution ID: {coverPhotoExecutionId}
                    </Typography>
                  )}
                </Alert>
              )}
              
              {/* Preview */}
              {(coverPhotoPreview || ecosystemCoverPhotoUrl) && (
                <ResponsiveImage
                  src={coverPhotoPreview || ecosystemCoverPhotoUrl}
                  alt="Cover Photo"
                  defaultSize="large"
                  srcSetSizes={['medium', 'large', 'xl']}
                  sizes="100vw"
                  boxProps={{
                    sx: { 
                      width: '100%', 
                      height: 120, 
                      objectFit: 'cover', 
                      borderRadius: 1,
                      border: '1px solid',
                      borderColor: 'divider',
                      mb: 2,
                      cursor: 'pointer',
                      transition: 'transform 0.2s, box-shadow 0.2s',
                      '&:hover': {
                        transform: 'scale(1.02)',
                        boxShadow: 3
                      }
                    },
                    onClick: () => handleImageClick(coverPhotoPreview || ecosystemCoverPhotoUrl || '', 'Cover Photo'),
                  }}
                  onError={(e: any) => {
                    e.currentTarget.style.display = 'none';
                  }}
                />
              )}
              
              {/* Upload Controls */}
              <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                {coverPhotoFile ? (
                  <>
                    <Button
                      variant="contained"
                      size="small"
                      onClick={handleCoverPhotoUpload}
                      disabled={coverPhotoUploading}
                      startIcon={<UploadIcon />}
                    >
                      {coverPhotoUploading ? 'Uploading...' : 'Upload'}
                    </Button>
                    <Button
                      variant="outlined"
                      size="small"
                      onClick={handleCancelCoverPhotoUpload}
                      disabled={coverPhotoUploading}
                      startIcon={<CancelIcon />}
                    >
                      Cancel
                    </Button>
                  </>
                ) : (
                  <>
                    <Button
                      variant="outlined"
                      size="small"
                      component="label"
                      startIcon={<ImageIcon />}
                    >
                      Choose Image
                      <input
                        type="file"
                        hidden
                        accept="image/*"
                        onChange={handleCoverPhotoSelect}
                      />
                    </Button>
                    {localFormData.cover_photo_url && (
                      <IconButton
                        size="small"
                        color="error"
                        onClick={handleCoverPhotoDelete}
                        title="Delete cover photo"
                      >
                        <DeleteIcon />
                      </IconButton>
                    )}
                    <GameTooltip title={
                      !imageGenerationAvailable 
                        ? "Configure an image generation model in Models settings first" 
                        : "Generate cover photo using AI based on ecosystem description"
                    }>
                      <span> {/* Wrapper span needed for disabled button tooltip */}
                        <Button
                          variant="contained"
                          size="small"
                          color={coverPhotoError ? "error" : "secondary"}
                          onClick={handleGenerateCoverPhoto}
                          disabled={coverPhotoGenerating || !imageGenerationAvailable}
                          startIcon={<AutoAwesomeIcon />}
                        >
                          {coverPhotoGenerating ? 'Generating...' : coverPhotoError ? 'Retry Generation' : 'AI Generate'}
                        </Button>
                      </span>
                    </GameTooltip>
                    <GameTooltip title="Edit the AI prompt used for cover photo generation">
                      <IconButton
                        size="small"
                        onClick={() => setPromptEditorType('cover_photo')}
                        sx={{ ml: 0.5 }}
                      >
                        <EditIcon fontSize="small" />
                      </IconButton>
                    </GameTooltip>
                  </>
                )}
              </Box>
            </Paper>
          </Grid>
          
          {/* Logo Upload */}
          <Grid item xs={12} md={6}>
            <Paper sx={{ p: 2, border: '1px solid', borderColor: 'divider' }}>
              <Typography variant="subtitle2" gutterBottom>
                Logo
              </Typography>
              <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 2 }}>
                Square logo for ecosystem identification (recommended: 200x200px, max 10MB)
              </Typography>
              
              {/* Error Alert */}
              {logoError && (
                <Alert 
                  severity="error" 
                  sx={{ mb: 2 }}
                  onClose={() => setLogoError(null)}
                >
                  <Typography variant="body2" component="div">
                    <strong>Generation Failed</strong>
                    <br />
                    {logoError}
                  </Typography>
                  {logoExecutionId && (
                    <Typography variant="caption" display="block" sx={{ mt: 1 }}>
                      Execution ID: {logoExecutionId}
                    </Typography>
                  )}
                </Alert>
              )}
              
              {/* Preview */}
              {(logoPreview || ecosystemLogoUrl) && (
                <ResponsiveImage
                  src={logoPreview || ecosystemLogoUrl}
                  alt="Logo"
                  defaultSize="small"
                  srcSetSizes={['thumb', 'small', 'medium', 'large']}
                  sizes="120px"
                  boxProps={{
                    sx: { 
                      width: 120, 
                      height: 120, 
                      objectFit: 'cover', 
                      borderRadius: 1,
                      border: '1px solid',
                      borderColor: 'divider',
                      mb: 2,
                      display: 'block',
                      mx: 'auto',
                      cursor: 'pointer',
                      transition: 'transform 0.2s, box-shadow 0.2s',
                      '&:hover': {
                        transform: 'scale(1.05)',
                        boxShadow: 3
                      }
                    },
                    onClick: () => handleImageClick(logoPreview || ecosystemLogoUrl || '', 'Logo'),
                  }}
                  onError={(e: any) => {
                    e.currentTarget.style.display = 'none';
                  }}
                />
              )}
              
              {/* Upload Controls */}
              <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', justifyContent: 'center' }}>
                {logoFile ? (
                  <>
                    <Button
                      variant="contained"
                      size="small"
                      onClick={handleLogoUpload}
                      disabled={logoUploading}
                      startIcon={<UploadIcon />}
                    >
                      {logoUploading ? 'Uploading...' : 'Upload'}
                    </Button>
                    <Button
                      variant="outlined"
                      size="small"
                      onClick={handleCancelLogoUpload}
                      disabled={logoUploading}
                      startIcon={<CancelIcon />}
                    >
                      Cancel
                    </Button>
                  </>
                ) : (
                  <>
                    <Button
                      variant="outlined"
                      size="small"
                      component="label"
                      startIcon={<ImageIcon />}
                    >
                      Choose Image
                      <input
                        type="file"
                        hidden
                        accept="image/*"
                        onChange={handleLogoSelect}
                      />
                    </Button>
                    {localFormData.logo_url && (
                      <IconButton
                        size="small"
                        color="error"
                        onClick={handleLogoDelete}
                        title="Delete logo"
                      >
                        <DeleteIcon />
                      </IconButton>
                    )}
                    <GameTooltip title={
                      !imageGenerationAvailable 
                        ? "Configure an image generation model in Models settings first" 
                        : "Generate logo using AI based on ecosystem description"
                    }>
                      <span> {/* Wrapper span needed for disabled button tooltip */}
                        <Button
                          variant="contained"
                          size="small"
                          color={logoError ? "error" : "secondary"}
                          onClick={handleGenerateLogo}
                          disabled={logoGenerating || !imageGenerationAvailable}
                          startIcon={<AutoAwesomeIcon />}
                        >
                          {logoGenerating ? 'Generating...' : logoError ? 'Retry Generation' : 'AI Generate'}
                        </Button>
                      </span>
                    </GameTooltip>
                    <GameTooltip title="Edit the AI prompt used for logo generation">
                      <IconButton
                        size="small"
                        onClick={() => setPromptEditorType('logo')}
                        sx={{ ml: 0.5 }}
                      >
                        <EditIcon fontSize="small" />
                      </IconButton>
                    </GameTooltip>
                  </>
                )}
              </Box>
            </Paper>
          </Grid>
        </Grid>
      </AuthenticatedSectionCard>
      
      {/* Analytics & Tracking */}
      <AuthenticatedSectionCard
        id="analytics"
        title="Analytics & Tracking"
        description={
          isAdminEcosystem(ecosystemId)
            ? 'Configure external analytics tracking for this ecosystem. The admin ecosystem GA ID is used for system-wide platform tracking.'
            : 'Configure external analytics tracking for this ecosystem.'
        }
        sx={{ mb: 3 }}
      >
        <Grid container spacing={2}>
          <Grid item xs={12} md={6}>
            <TextField
              label="Google Analytics 4 Measurement ID"
              value={localFormData.ga_measurement_id}
              onChange={(e) => handleLocalFieldChange('ga_measurement_id', e.target.value)}
              fullWidth
              placeholder="G-XXXXXXXXXX"
              helperText={
                isAdminEcosystem(ecosystemId)
                  ? "System-wide GA4 tracking. All page views across the platform will be sent here."
                  : "Ecosystem-specific GA4 tracking. Page views within this ecosystem will be sent to both this ID and the system-wide ID."
              }
              InputProps={{
                startAdornment: localFormData.ga_measurement_id ? undefined : (
                  <Typography variant="caption" color="text.secondary" sx={{ mr: 1 }}>
                    GA4:
                  </Typography>
                ),
              }}
            />
          </Grid>
        </Grid>
        {!isAdminEcosystem(ecosystemId) && (
          <Alert severity="info" sx={{ mt: 2 }}>
            <Typography variant="body2">
              <strong>Dual-tagging enabled:</strong> Analytics events will be sent to both this ecosystem's GA property
              and the platform-wide GA property (configured in the admin ecosystem). This allows you to track both
              ecosystem-specific and platform-wide metrics.
            </Typography>
          </Alert>
        )}
      </AuthenticatedSectionCard>

      {/* Default Behavior */}
      <AuthenticatedSectionCard
        id="behavior"
        title="Default Behavior"
        description="Configure default agent behavior for this ecosystem."
        sx={{ mb: 3 }}
      >
        <Grid container spacing={2}>
          <Grid item xs={12} md={6}>
            {renderInheritanceIndicator('memory_window')}
            <TextField
              label="Conversation Memory Window"
              type="number"
              value={form.settings?.agents?.memory_window || 20}
              onChange={(e) => debouncedNestedUpdate(['settings', 'agents', 'memory_window'], parseInt(e.target.value))}
              fullWidth
              inputProps={{ min: 5, max: 100 }}
              helperText="Number of recent messages agents remember (default: 20)"
            />
            {ecosystemId !== 1 && (
              <Button
                size="small"
                startIcon={<RefreshIcon />}
                onClick={() => handleResetToDefault('memory_window')}
                sx={{ mt: 1 }}
              >
                Reset to System Default
              </Button>
            )}
          </Grid>
        </Grid>
      </AuthenticatedSectionCard>

      <Box sx={{ mb: 3 }}>
        <SeoOverridesPanel
          subjectType="ecosystem"
          subjectId={Number(ecosystemId)}
          title="SEO Overrides (Public /discover)"
        />
      </Box>

      {/* Conversation Summarization Cadence (Background) */}
      <AuthenticatedSectionCard
        id="summarization"
        title="Conversation Summarization"
        description="Configure background summarization scheduling for active conversations."
        sx={{ mb: 3 }}
      >
        <Grid container spacing={2}>
          <Grid item xs={12} md={6}>
            <FormControlLabel
              control={
                <Switch
                  checked={summarizationEnabled}
                  onChange={(e) =>
                    debouncedNestedUpdate(['settings', 'summarization', 'enabled'], e.target.checked)
                  }
                />
              }
              label="Enable scheduled conversation summarization"
            />
          </Grid>
          <Grid item xs={12} md={6}>
            <TextField
              label="Max conversations per run"
              type="number"
              value={Number(summarizationSettings?.max_conversations_per_run || 200)}
              onChange={(e) =>
                debouncedNestedUpdate(
                  ['settings', 'summarization', 'max_conversations_per_run'],
                  Math.max(1, parseInt(e.target.value || '0', 10) || 200)
                )
              }
              fullWidth
              helperText="Safety cap for each scheduler run"
            />
          </Grid>
          <Grid item xs={12} md={6}>
            <TextField
              label="Time ramp minutes (comma-separated)"
              value={String((summarizationSettings?.cadence?.time_ramp_minutes || [15, 60, 360, 1440]).join(','))}
              onChange={(e) => {
                const raw = e.target.value
                const parsed = raw
                  .split(',')
                  .map((s: string) => parseInt(s.trim(), 10))
                  .filter((n: number) => Number.isFinite(n) && n > 0)
                debouncedNestedUpdate(['settings', 'summarization', 'cadence', 'time_ramp_minutes'], parsed.length ? parsed : [15, 60, 360, 1440])
              }}
              fullWidth
              helperText="Hybrid cadence uses the next value as the interval cap as a conversation stays active without new user messages."
            />
          </Grid>
          <Grid item xs={12} md={6}>
            <TextField
              label="Message milestones (comma-separated)"
              value={String((summarizationSettings?.cadence?.message_milestones || [2, 5, 10, 20]).join(','))}
              onChange={(e) => {
                const raw = e.target.value
                const parsed = raw
                  .split(',')
                  .map((s: string) => parseInt(s.trim(), 10))
                  .filter((n: number) => Number.isFinite(n) && n > 0)
                debouncedNestedUpdate(['settings', 'summarization', 'cadence', 'message_milestones'], parsed.length ? parsed : [2, 5, 10, 20])
              }}
              fullWidth
              helperText="Summarization can run when the conversation crosses the next milestone since the last summary."
            />
          </Grid>
        </Grid>
      </AuthenticatedSectionCard>

      {/* Memory Extraction Mode */}
      <AuthenticatedSectionCard
        id="memory"
        title="Memory Extraction"
        description="Configure how agent memories are extracted from conversations."
        sx={{ mb: 3 }}
      >
        <Grid container spacing={2}>
          <Grid item xs={12} md={6}>
            <FormControl fullWidth>
              <InputLabel>Extraction Mode</InputLabel>
              <Select
                value={memoryExtractionMode}
                label="Extraction Mode"
                onChange={(e) =>
                  debouncedNestedUpdate(['settings', 'memory', 'extraction_mode'], e.target.value)
                }
              >
                <MenuItem value="batch">Batch (every 15 minutes)</MenuItem>
                <MenuItem value="immediate">Immediate (async after threshold)</MenuItem>
              </Select>
            </FormControl>
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
              <strong>Batch:</strong> Memories are extracted by a scheduled job every 15 minutes.
              Lower resource usage, slight delay before memories are available.
              <br />
              <strong>Immediate:</strong> An async task extracts memories as soon as the message threshold
              is reached. Faster memory availability, higher resource usage.
            </Typography>
          </Grid>
          <Grid item xs={12} md={6}>
            <TextField
              label="Message Threshold"
              type="number"
              value={memoryExtractionThreshold}
              onChange={(e) =>
                debouncedNestedUpdate(
                  ['settings', 'memory', 'extraction_threshold'],
                  Math.max(1, parseInt(e.target.value || '3', 10))
                )
              }
              fullWidth
              inputProps={{ min: 1, max: 50 }}
              helperText="Minimum messages since last extraction before triggering memory extraction"
            />
          </Grid>
        </Grid>
      </AuthenticatedSectionCard>

      {/* Vector Processing Defaults */}
      <AuthenticatedSectionCard
        id="vector"
        title="Vector Processing Defaults"
        description="Configure default settings for document processing and vector storage."
        sx={{ mb: 3 }}
      >
        <Grid container spacing={2}>
          <Grid item xs={12} md={4}>
            {renderInheritanceIndicator('default_chunk_size')}
            <TextField
              label="Default Chunk Size"
              type="number"
              value={localFormData.default_chunk_size}
              onChange={(e) => {
                const v = parseInt(e.target.value)
                handleLocalFieldChange('default_chunk_size', v)
                // Centralized config (used by vector pipeline)
                debouncedNestedUpdate(['settings', 'chunking_config', 'default_chunk_size'], v)
              }}
              fullWidth
              inputProps={{ min: 100, max: 10000 }}
              helperText="Target chunk size (tokens). Used for fixed-size chunking and smart strategy heuristics."
            />
            {ecosystemId !== 1 && (
              <Button
                size="small"
                startIcon={<RefreshIcon />}
                onClick={() => handleResetToDefault('default_chunk_size')}
                sx={{ mt: 1 }}
              >
                Reset to System Default
              </Button>
            )}
          </Grid>
          <Grid item xs={12} md={4}>
            {renderInheritanceIndicator('default_chunk_overlap')}
            <TextField
              label="Default Chunk Overlap"
              type="number"
              value={localFormData.default_chunk_overlap}
              onChange={(e) => {
                const v = parseInt(e.target.value)
                handleLocalFieldChange('default_chunk_overlap', v)
                // Centralized config (used by vector pipeline)
                debouncedNestedUpdate(['settings', 'chunking_config', 'default_chunk_overlap'], v)
              }}
              fullWidth
              inputProps={{ min: 0, max: 5000 }}
              helperText="Token overlap between chunks (fixed-size) and smart heuristics."
            />
            {ecosystemId !== 1 && (
              <Button
                size="small"
                startIcon={<RefreshIcon />}
                onClick={() => handleResetToDefault('default_chunk_overlap')}
                sx={{ mt: 1 }}
              >
                Reset to System Default
              </Button>
            )}
          </Grid>
          <Grid item xs={12} md={4}>
            {renderInheritanceIndicator('chunking_strategy')}
            <FormControl fullWidth>
              <InputLabel>Default Chunking Strategy</InputLabel>
              <Select
                value={(form.settings?.chunking_strategy) || 'smart'}
                onChange={(e) => debouncedNestedUpdate(['settings', 'chunking_strategy'], e.target.value)}
              >
                <MenuItem value="smart">Smart (Auto-select)</MenuItem>
                <MenuItem value="fixed_size">Fixed Size</MenuItem>
                <MenuItem value="semantic">Semantic</MenuItem>
                <MenuItem value="paragraph">Paragraph</MenuItem>
                <MenuItem value="code_aware">Code Aware</MenuItem>
                <MenuItem value="table_aware">Table Aware</MenuItem>
              </Select>
            </FormControl>
            <Typography variant="caption" color="text.secondary">
              Strategy for document chunking
            </Typography>
            {ecosystemId !== 1 && (
              <Button
                size="small"
                startIcon={<RefreshIcon />}
                onClick={() => handleResetToDefault('chunking_strategy')}
                sx={{ mt: 1 }}
              >
                Reset to System Default
              </Button>
            )}
          </Grid>
        </Grid>
        
        {/* Chunking Strategy Configuration */}
        <AuthenticatedSectionCard
          title="Chunking Strategy Configuration"
          description="Configure parameters for strategy-specific chunking behavior."
          sx={{ mb: 3 }}
        >
          
          {/* Code-aware strategy settings */}
          {form.settings?.chunking_strategy === 'code_aware' && (
            <Grid container spacing={2}>
              <Grid item xs={12} md={6}>
                <FormControlLabel
                  control={
                    <Switch
                      checked={form.settings?.chunking_config?.strategies?.code_aware?.preserve_functions ?? true}
                      onChange={(e) => debouncedNestedUpdate(['settings', 'chunking_config', 'strategies', 'code_aware', 'preserve_functions'], e.target.checked)}
                    />
                  }
                  label="Preserve Function Boundaries"
                />
              </Grid>
              <Grid item xs={12} md={6}>
                <FormControlLabel
                  control={
                    <Switch
                      checked={form.settings?.chunking_config?.strategies?.code_aware?.preserve_classes ?? true}
                      onChange={(e) => debouncedNestedUpdate(['settings', 'chunking_config', 'strategies', 'code_aware', 'preserve_classes'], e.target.checked)}
                    />
                  }
                  label="Preserve Class Boundaries"
                />
              </Grid>
            </Grid>
          )}
          
          {/* Table-aware strategy settings */}
          {form.settings?.chunking_strategy === 'table_aware' && (
            <Grid container spacing={2}>
              <Grid item xs={12} md={6}>
                <FormControlLabel
                  control={
                    <Switch
                      checked={form.settings?.chunking_config?.strategies?.table_aware?.preserve_table_structure ?? true}
                      onChange={(e) => debouncedNestedUpdate(['settings', 'chunking_config', 'strategies', 'table_aware', 'preserve_table_structure'], e.target.checked)}
                    />
                  }
                  label="Preserve Table Structure"
                />
              </Grid>
            </Grid>
          )}
        </AuthenticatedSectionCard>
      </AuthenticatedSectionCard>
      
      {/* Ecosystem Prompts */}
      <AuthenticatedSectionCard
        id="prompts"
        title="Ecosystem Prompts"
        description="Configure prompts specific to this ecosystem."
        sx={{ mb: 3 }}
      >
        <Grid container spacing={2}>
          <Grid item xs={12}>
            {renderInheritanceIndicator('ecosystem_prompt')}
            <TextField
              label="Ecosystem Prompt"
              value={localFormData.ecosystem_prompt}
              onChange={(e) => handleLocalFieldChange('ecosystem_prompt', e.target.value)}
              fullWidth
              multiline
              rows={6}
              placeholder="Enter the default prompt that will be prepended to all agent interactions in this ecosystem..."
            />
            <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
              This prompt is prepended to all agent interactions in this ecosystem.
            </Typography>
            {ecosystemId !== 1 && (
              <Button
                size="small"
                startIcon={<RefreshIcon />}
                onClick={() => handleResetToDefault('ecosystem_prompt')}
                sx={{ mt: 1 }}
              >
                Reset to System Default
              </Button>
            )}
          </Grid>
        </Grid>
      </AuthenticatedSectionCard>

      {/* MCP Tool Policy */}
      <AuthenticatedSectionCard
        id="tools"
        title="Tool Policy (MCP)"
        description="Control which MCP tools agents can access in this ecosystem."
        sx={{ mb: 3 }}
      >
        
        <Alert severity="info" sx={{ mb: 2 }}>
          <Typography variant="body2" sx={{ mb: 1 }}>
            <strong>Use Case:</strong> Control which MCP tools agents can access in this ecosystem.
          </Typography>
          <Typography variant="caption" component="div" sx={{ pl: 2 }}>
            • <strong>Security</strong>: Always exclude sensitive tools<br />
            • <strong>Compliance</strong>: Always include required audit/reporting tools<br />
            • <strong>Consistency</strong>: Ensure baseline tools exist across agents
          </Typography>
        </Alert>
        
        <Grid container spacing={2}>
          {/* Always Include Tools */}
          <Grid item xs={12} md={6}>
            <Box display="flex" justifyContent="space-between" alignItems="center" mb={1}>
              <Typography variant="subtitle2" sx={{ fontWeight: 'bold', color: 'success.main' }}>
                Default Tools (Always Include)
              </Typography>
              <Button
                size="small"
                startIcon={<EditIcon />}
                onClick={() => setIncludeToolsModalOpen(true)}
                variant="outlined"
                color="success"
              >
                Select Tools
              </Button>
            </Box>
            <Typography variant="caption" display="block" sx={{ mb: 1, opacity: 0.7 }}>
              These MCP tools will be added to all agents in this ecosystem (in addition to jobs and agent-specific tools).
            </Typography>
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, minHeight: 40 }}>
              {(form.settings?.dynamic_tools?.always_include || []).length === 0 ? (
                <Typography variant="body2" color="text.secondary" sx={{ fontStyle: 'italic' }}>
                  No default tools configured
                </Typography>
              ) : (
                (form.settings?.dynamic_tools?.always_include || []).map((tool: string) => (
                  <GameChip
                    key={tool}
                    label={tool}
                    onDelete={() => {
                      const always_include = form.settings?.dynamic_tools?.always_include || []
                      debouncedNestedUpdate(
                        ['settings', 'dynamic_tools', 'always_include'],
                        always_include.filter((t: string) => t !== tool)
                      )
                    }}
                    color="success"
                    size="small"
                  />
                ))
              )}
            </Box>
          </Grid>

          {/* Always Exclude Tools */}
          <Grid item xs={12} md={6}>
            <Box display="flex" justifyContent="space-between" alignItems="center" mb={1}>
              <Typography variant="subtitle2" sx={{ fontWeight: 'bold', color: 'error.main' }}>
                Restricted Tools (Always Exclude)
              </Typography>
              <Button
                size="small"
                startIcon={<EditIcon />}
                onClick={() => setExcludeToolsModalOpen(true)}
                variant="outlined"
                color="error"
              >
                Select Tools
              </Button>
            </Box>
            <Typography variant="caption" display="block" sx={{ mb: 1, opacity: 0.7 }}>
              These MCP tools will be removed from all agents in this ecosystem (even if granted by jobs).
            </Typography>
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, minHeight: 40 }}>
              {(form.settings?.dynamic_tools?.always_exclude || []).length === 0 ? (
                <Typography variant="body2" color="text.secondary" sx={{ fontStyle: 'italic' }}>
                  No restricted tools configured
                </Typography>
              ) : (
                (form.settings?.dynamic_tools?.always_exclude || []).map((tool: string) => (
                  <GameChip
                    key={tool}
                    label={tool}
                    onDelete={() => {
                      const always_exclude = form.settings?.dynamic_tools?.always_exclude || []
                      debouncedNestedUpdate(
                        ['settings', 'dynamic_tools', 'always_exclude'],
                        always_exclude.filter((t: string) => t !== tool)
                      )
                    }}
                    color="error"
                    size="small"
                  />
                ))
              )}
            </Box>
          </Grid>

          {/* Max Tools Per Agent */}
          <Grid item xs={12} md={6}>
            <TextField
              fullWidth
              label="Default Max Tools Per Agent"
              type="number"
              value={form.settings?.dynamic_tools?.max_tools_per_agent || ''}
              onChange={(e) => {
                const value = parseInt(e.target.value) || undefined
                debouncedNestedUpdate(['settings', 'dynamic_tools', 'max_tools_per_agent'], value)
              }}
              helperText="Maximum number of tools available to agents (0 = unlimited)"
              InputProps={{ inputProps: { min: 0 } }}
              size="small"
            />
          </Grid>

          {/* NOTE: dynamic_tools.mode is legacy/experimental and is not used by the main MCP-first LangGraph chat runtime. */}

          {/* Enable Fallback to All Tools */}
          <Grid item xs={12}>
            <FormControlLabel
              control={
                <Switch
                  checked={form.settings?.dynamic_tools?.fallback_to_all || false}
                  onChange={(e) => debouncedNestedUpdate(['settings', 'dynamic_tools', 'fallback_to_all'], e.target.checked)}
                />
              }
              label={
                <Box>
                  <Typography variant="body2">Fallback to All Tools</Typography>
                  <Typography variant="caption" sx={{ opacity: 0.7 }}>
                    If no tools match the task context, provide all configured tools instead of none
                  </Typography>
                </Box>
              }
            />
          </Grid>
        </Grid>
      </AuthenticatedSectionCard>

      {/* Semantic Tool Selection */}
      <AuthenticatedSectionCard
        title="Semantic Tool Selection"
        description="AI-powered tool selection using vector similarity search for agents with large tool sets."
        sx={{ mb: 3 }}
      >
        
        <Alert severity="info" sx={{ mb: 2 }}>
          <strong>What is Semantic Tool Selection?</strong><br />
          Instead of providing all enabled tools to the agent, semantic selection uses AI to analyze the task 
          and select only the most relevant tools based on vector similarity. This reduces token usage, improves 
          performance, and helps agents with 100+ available tools make better decisions.
        </Alert>
        
        <Grid container spacing={2}>
          {/* Enable Semantic Tool Selection */}
          <Grid item xs={12}>
            <FormControlLabel
              control={
                <Switch
                  checked={form.settings?.semantic_tool_selection?.enabled || false}
                  onChange={(e) => debouncedNestedUpdate(['settings', 'semantic_tool_selection', 'enabled'], e.target.checked)}
                />
              }
              label={
                <Box>
                  <Typography variant="body2" fontWeight="bold">Enable Semantic Tool Selection</Typography>
                  <Typography variant="caption" sx={{ opacity: 0.7 }}>
                    Allow agents to use AI-powered tool selection based on vector similarity
                  </Typography>
                </Box>
              }
            />
          </Grid>

          {/* Tool Count Threshold */}
          {form.settings?.semantic_tool_selection?.enabled && (
            <>
              <Grid item xs={12} md={6}>
                <TextField
                  fullWidth
                  label="Tool Count Threshold"
                  type="number"
                  value={form.settings?.semantic_tool_selection?.threshold || 50}
                  onChange={(e) => {
                    const value = parseInt(e.target.value) || 50
                    debouncedNestedUpdate(['settings', 'semantic_tool_selection', 'threshold'], value)
                  }}
                  helperText="Switch to semantic selection when agent has more than this many tools"
                  InputProps={{ inputProps: { min: 10, max: 1000 } }}
                  size="small"
                />
              </Grid>

              {/* Max Retrieved Tools */}
              <Grid item xs={12} md={6}>
                <TextField
                  fullWidth
                  label="Default Max Retrieved Tools"
                  type="number"
                  value={form.settings?.semantic_tool_selection?.max_retrieved || 15}
                  onChange={(e) => {
                    const value = parseInt(e.target.value) || 15
                    debouncedNestedUpdate(['settings', 'semantic_tool_selection', 'max_retrieved'], value)
                  }}
                  helperText="Maximum number of tools to select via semantic search"
                  InputProps={{ inputProps: { min: 1, max: 50 } }}
                  size="small"
                />
              </Grid>

              {/* Similarity Threshold */}
              <Grid item xs={12} md={6}>
                <TextField
                  fullWidth
                  label="Similarity Threshold"
                  type="number"
                  value={form.settings?.semantic_tool_selection?.similarity_threshold || 0.7}
                  onChange={(e) => {
                    const value = parseFloat(e.target.value) || 0.7
                    debouncedNestedUpdate(['settings', 'semantic_tool_selection', 'similarity_threshold'], value)
                  }}
                  helperText="Minimum similarity score (0.0-1.0) for tool selection"
                  InputProps={{ 
                    inputProps: { 
                      min: 0, 
                      max: 1, 
                      step: 0.05 
                    } 
                  }}
                  size="small"
                />
              </Grid>

              {/* Fallback on Error */}
              <Grid item xs={12} md={6}>
                <FormControlLabel
                  control={
                    <Switch
                      checked={form.settings?.semantic_tool_selection?.fallback_on_error !== false}
                      onChange={(e) => debouncedNestedUpdate(['settings', 'semantic_tool_selection', 'fallback_on_error'], e.target.checked)}
                    />
                  }
                  label={
                    <Box>
                      <Typography variant="body2">Fallback on Error</Typography>
                      <Typography variant="caption" sx={{ opacity: 0.7 }}>
                        If semantic selection fails, use standard tool selection instead
                      </Typography>
                    </Box>
                  }
                />
              </Grid>

              {/* Help Text */}
              <Grid item xs={12}>
                <Box sx={{ p: 2, bgcolor: 'action.hover', borderRadius: 1 }}>
                  <Typography variant="caption" sx={{ display: 'block', mb: 1 }}>
                    <strong>Requirements:</strong>
                  </Typography>
                  <Typography variant="caption" component="div" sx={{ pl: 2 }}>
                    • Embedding model configured in Model Configuration tab<br />
                    • PostgreSQL with pgvector extension (already configured)<br />
                    • Tool descriptions embedded (happens automatically via background task)
                  </Typography>
                  <Typography variant="caption" sx={{ display: 'block', mt: 1, mb: 1 }}>
                    <strong>How it works:</strong>
                  </Typography>
                  <Typography variant="caption" component="div" sx={{ pl: 2 }}>
                    1. Agent's task is embedded using the ecosystem's embedding model<br />
                    2. Vector search finds tools with similar descriptions<br />
                    3. Only the top N most relevant tools are provided to the agent<br />
                    4. Reduces tokens and improves focus for complex agents
                  </Typography>
                </Box>
              </Grid>
            </>
          )}
        </Grid>
      </AuthenticatedSectionCard>

      {/* UI Settings */}
      <AuthenticatedSectionCard
        id="ui"
        title="UI Settings"
        description="Configure user interface settings for this ecosystem."
        sx={{ mb: 3 }}
      >
        <Grid container spacing={2}>
          <Grid item xs={12}>
            {renderInheritanceIndicator('ui.chat.typing_indicator.style')}
            <TypingIndicatorSelector
              value={(form.settings?.ui?.chat?.typing_indicator?.style as TypingIndicatorStyle) || 'dots_bubble'}
              onChange={(value) => debouncedNestedUpdate(['settings', 'ui', 'chat', 'typing_indicator', 'style'], value)}
              label="Chat Typing Indicator Style"
              showPreview={true}
              agentName="Assistant"
            />
            <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
              Choose the visual style for the typing indicator shown while the agent is responding.
            </Typography>
            {ecosystemId !== 1 && (
              <Button
                size="small"
                startIcon={<RefreshIcon />}
                onClick={() => handleResetToDefault('ui.chat.typing_indicator.style')}
                sx={{ mt: 1 }}
              >
                Reset to System Default
              </Button>
            )}
          </Grid>
        </Grid>
      </AuthenticatedSectionCard>

      {/* Content Views */}
      <AuthenticatedSectionCard
        id="content-views"
        title="Content Views"
        description="Configure the default view styles for content in the app and on public discovery pages."
        sx={{ mb: 3 }}
      >

        <Grid container spacing={2}>
          <Grid item xs={12} md={6}>
            <FormControl fullWidth size="small">
              <InputLabel>Public Directory View</InputLabel>
              <Select
                label="Public Directory View"
                value={
                  form.settings?.content_views?.public?.directory?.style ||
                  (ecosystemContentViews as any)?.public?.directory?.style ||
                  'file'
                }
                onChange={(e) =>
                  debouncedNestedUpdate(['settings', 'content_views', 'public', 'directory', 'style'], e.target.value)
                }
              >
                <MenuItem value="file">Card List View</MenuItem>
                <MenuItem value="newsletter">Newsletter Layout</MenuItem>
                <MenuItem value="magazine">Magazine Layout</MenuItem>
              </Select>
            </FormControl>
          </Grid>

          <Grid item xs={12} md={6}>
            <FormControl fullWidth size="small">
              <InputLabel>Public Ecosystem Content Tab</InputLabel>
              <Select
                label="Public Ecosystem Content Tab"
                value={
                  form.settings?.content_views?.public?.ecosystem_tab?.style ||
                  (ecosystemContentViews as any)?.public?.ecosystem_tab?.style ||
                  'magazine'
                }
                onChange={(e) =>
                  debouncedNestedUpdate(['settings', 'content_views', 'public', 'ecosystem_tab', 'style'], e.target.value)
                }
              >
                <MenuItem value="file">Card List View</MenuItem>
                <MenuItem value="newsletter">Newsletter Layout</MenuItem>
                <MenuItem value="magazine">Magazine Layout</MenuItem>
              </Select>
            </FormControl>
          </Grid>

          <Grid item xs={12} md={6}>
            <FormControl fullWidth size="small">
              <InputLabel>Public Category Page</InputLabel>
              <Select
                label="Public Category Page"
                value={
                  form.settings?.content_views?.public?.category_page?.style ||
                  (ecosystemContentViews as any)?.public?.category_page?.style ||
                  'magazine'
                }
                onChange={(e) =>
                  debouncedNestedUpdate(['settings', 'content_views', 'public', 'category_page', 'style'], e.target.value)
                }
              >
                <MenuItem value="file">Card List View</MenuItem>
                <MenuItem value="newsletter">Newsletter Layout</MenuItem>
                <MenuItem value="magazine">Magazine Layout</MenuItem>
              </Select>
            </FormControl>
          </Grid>

          <Grid item xs={12} md={6}>
            <FormControl fullWidth size="small">
              <InputLabel>Public Reader View</InputLabel>
              <Select
                label="Public Reader View"
                value={
                  form.settings?.content_views?.public?.reader?.style ||
                  (ecosystemContentViews as any)?.public?.reader?.style ||
                  'file'
                }
                onChange={(e) =>
                  debouncedNestedUpdate(['settings', 'content_views', 'public', 'reader', 'style'], e.target.value)
                }
              >
                <MenuItem value="file">Card List View</MenuItem>
                <MenuItem value="newsletter">Newsletter Layout</MenuItem>
                <MenuItem value="magazine">Magazine Layout</MenuItem>
              </Select>
            </FormControl>
          </Grid>

          <Grid item xs={12} md={6}>
            <FormControl fullWidth size="small">
              <InputLabel>App Content Management</InputLabel>
              <Select
                label="App Content Management"
                value={
                  form.settings?.content_views?.app?.content_management?.style ||
                  (ecosystemContentViews as any)?.app?.content_management?.style ||
                  'file'
                }
                onChange={(e) =>
                  debouncedNestedUpdate(['settings', 'content_views', 'app', 'content_management', 'style'], e.target.value)
                }
              >
                <MenuItem value="file">Card List View</MenuItem>
                <MenuItem value="newsletter">Newsletter Layout</MenuItem>
                <MenuItem value="magazine">Magazine Layout</MenuItem>
              </Select>
            </FormControl>
          </Grid>
        </Grid>
      </AuthenticatedSectionCard>

      {/* Agent Check-In Configuration */}
      <AuthenticatedSectionCard
        id="agent-checkin"
        title="Agent Check-In Configuration"
        description="Configure automatic check-in behavior for agents in this ecosystem."
        sx={{ mb: 3 }}
      >
        <AgentCheckinConfigSection ecosystemId={ecosystemId} isSystemLevel={ecosystemId === 1} />
      </AuthenticatedSectionCard>

      {/* Trigger Scheduled Agent Ops (Ecosystem) */}
      <AuthenticatedSectionCard
        title="Trigger Scheduled Agent Work"
        description="Queue existing agent check-ins and autonomy moments immediately for all agents in this ecosystem."
        sx={{ mb: 3 }}
      >
        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
          <Button
            variant="contained"
            onClick={() => triggerEcosystemAgentOps('agent_check_in')}
            disabled={agentOpsTriggering !== 'none'}
            startIcon={agentOpsTriggering === 'checkin' ? <CircularProgress size={16} /> : <RefreshIcon />}
          >
            Run check-ins now
          </Button>
          <Button
            variant="contained"
            onClick={() => triggerEcosystemAgentOps('agent_autonomy_moment')}
            disabled={agentOpsTriggering !== 'none'}
            startIcon={agentOpsTriggering === 'autonomy' ? <CircularProgress size={16} /> : <AutoAwesomeIcon />}
          >
            Run autonomy moments now
          </Button>
        </Box>
      </AuthenticatedSectionCard>

      {/* Save Status Snackbar */}
      <Snackbar
        open={saveStatus !== 'idle'}
        autoHideDuration={6000}
        onClose={handleCloseSnackbar}
      >
        <Alert
          onClose={handleCloseSnackbar}
          severity={saveStatus === 'success' ? 'success' : 'error'}
          sx={{ width: '100%' }}
        >
          {saveMessage}
        </Alert>
      </Snackbar>

      {/* Branding Prompt Editor */}
      <BrandingPromptEditor
        open={promptEditorType !== null}
        onClose={() => setPromptEditorType(null)}
        imageType={promptEditorType || 'logo'}
        ecosystemId={ecosystemId}
        ecosystemName={ecosystemName || ''}
        ecosystemDescription={ecosystemDescription || ''}
        onSave={() => {
          setSnackbar({
            open: true,
            message: 'Prompt template saved successfully',
            severity: 'success'
          });
        }}
      />

      {/* Tool Selector Modals (MCP) */}
      <MCPToolSelectorModal
        open={includeToolsModalOpen}
        onClose={() => setIncludeToolsModalOpen(false)}
        selectedTools={form.settings?.dynamic_tools?.always_include || []}
        onSelectionChange={(tools) => {
          debouncedNestedUpdate(['settings', 'dynamic_tools', 'always_include'], tools);
        }}
        title="Select Default Tools (Always Include)"
        description="Choose MCP tools that will be available to all agents in this ecosystem by default."
      />

      <MCPToolSelectorModal
        open={excludeToolsModalOpen}
        onClose={() => setExcludeToolsModalOpen(false)}
        selectedTools={form.settings?.dynamic_tools?.always_exclude || []}
        onSelectionChange={(tools) => {
          debouncedNestedUpdate(['settings', 'dynamic_tools', 'always_exclude'], tools);
        }}
        title="Select Restricted Tools (Always Exclude)"
        description="Choose MCP tools that will be restricted from all agents in this ecosystem."
      />

      {/* Image Modal */}
      <ImageModal
        open={imageModalOpen}
        onClose={() => setImageModalOpen(false)}
        imageUrl={modalImageUrl}
        title={modalImageTitle}
      />

      {/* Generation Status Snackbar */}
      <Snackbar
        open={snackbar.open}
        autoHideDuration={6000}
        onClose={() => setSnackbar({ ...snackbar, open: false })}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
      >
        <Alert 
          onClose={() => setSnackbar({ ...snackbar, open: false })} 
          severity={snackbar.severity}
          sx={{ width: '100%' }}
        >
          {snackbar.message}
        </Alert>
      </Snackbar>

      {/* Ecosystem Default Tools Section */}
      <Box sx={{ mt: 4 }}>
        <EcosystemDefaultToolsTab />
      </Box>
    </Box>
  );
} 