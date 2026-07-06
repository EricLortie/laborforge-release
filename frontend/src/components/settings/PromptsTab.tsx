import React, { useEffect, useState } from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CloseIcon from '@mui/icons-material/Close'
import EditIcon from '@mui/icons-material/Edit'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import InfoIcon from '@mui/icons-material/Info'
import RadioButtonUncheckedIcon from '@mui/icons-material/RadioButtonUnchecked'
import RefreshIcon from '@mui/icons-material/Refresh'
import SaveIcon from '@mui/icons-material/Save'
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
  Divider,
  IconButton,
  Paper,
  Tab,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import { useEcosystem } from '../EcosystemProvider'
import { useSession } from '../SessionManager'
import { GameAccordion, GameChip, GameDialog, GameTooltip } from '../game'

interface PromptTemplate {
  template_key: string;
  template_type: string;
  name: string;
  description?: string;
  content: string;
  variables?: string[];
  is_overridden: boolean;
  is_system_template: boolean;
}

interface TemplatesResponse {
  templates: PromptTemplate[];
  templates_by_type: Record<string, PromptTemplate[]>;
  type_metadata: Record<string, {
    name: string;
    description: string;
    icon: string;
    order: number;
  }>;
  count: number;
  ecosystem_id: number;
}

interface TemplateDetail {
  template_key: string;
  ecosystem_id: number;
  content: string;
  content_length: number;
  variables: string[];
  inheritance_chain: Array<{
    ecosystem_id: number;
    ecosystem_name?: string;
    content: string;
    is_active: boolean;
  }>;
  metadata?: PromptTemplate;
}

export default function PromptsTab() {
  const { id: ecosystemId, slug } = useEcosystem();
  const { user } = useSession();
  const queryClient = useQueryClient();
  const [selectedType, setSelectedType] = useState<string | null>(null);
  const [selectedTemplate, setSelectedTemplate] = useState<string | null>(null);
  const [editDialogOpen, setEditDialogOpen] = useState(false);
  const [editContent, setEditContent] = useState('');
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [resetSuccess, setResetSuccess] = useState(false);

  // Fetch templates list
  const { data: templatesData, isLoading, error, refetch } = useQuery<TemplatesResponse>({
    queryKey: ['prompt-templates', ecosystemId],
    queryFn: async () => {
      const response = await api.get('/api/prompts/templates', {
        headers: { 'X-Ecosystem-ID': ecosystemId },
      });
      return response.data;
    },
  });

  // Fetch selected template detail
  const { data: templateDetail, isLoading: loadingDetail } = useQuery<TemplateDetail>({
    queryKey: ['prompt-template-detail', ecosystemId, selectedTemplate],
    queryFn: async () => {
      if (!selectedTemplate) return null;
      const response = await api.get(`/api/prompts/templates/${selectedTemplate}`, {
        headers: { 'X-Ecosystem-ID': ecosystemId },
      });
      return response.data;
    },
    enabled: !!selectedTemplate,
  });

  // Update template mutation
  const updateMutation = useMutation({
    mutationFn: async ({ templateKey, content }: { templateKey: string; content: string }) => {
      const response = await api.put(
        `/api/prompts/templates/${templateKey}`,
        { content },
        { headers: { 'X-Ecosystem-ID': ecosystemId } }
      );
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['prompt-templates', ecosystemId] });
      queryClient.invalidateQueries({ queryKey: ['prompt-template-detail', ecosystemId, selectedTemplate] });
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
      setEditDialogOpen(false);
    },
  });

  // Reset template mutation
  const resetMutation = useMutation({
    mutationFn: async (templateKey: string) => {
      const response = await api.delete(`/api/prompts/templates/${templateKey}`, {
        headers: { 'X-Ecosystem-ID': ecosystemId },
      });
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['prompt-templates', ecosystemId] });
      queryClient.invalidateQueries({ queryKey: ['prompt-template-detail', ecosystemId, selectedTemplate] });
      setResetSuccess(true);
      setTimeout(() => setResetSuccess(false), 3000);
    },
  });

  // Handle template selection
  const handleTemplateSelect = (templateKey: string) => {
    setSelectedTemplate(templateKey);
    if (templateDetail && templateKey === selectedTemplate) {
      setEditContent(templateDetail.content);
    }
  };

  // Handle edit dialog open
  const handleEditOpen = () => {
    if (templateDetail) {
      setEditContent(templateDetail.content);
      setEditDialogOpen(true);
    }
  };

  // Handle save
  const handleSave = () => {
    if (selectedTemplate) {
      updateMutation.mutate({
        templateKey: selectedTemplate,
        content: editContent,
      });
    }
  };

  // Handle reset
  const handleReset = () => {
    if (selectedTemplate && window.confirm('Reset this template to inherit from system defaults? This will delete your ecosystem-specific override.')) {
      resetMutation.mutate(selectedTemplate);
    }
  };

  // Update edit content when template detail loads
  useEffect(() => {
    if (templateDetail && !editDialogOpen) {
      setEditContent(templateDetail.content);
    }
  }, [templateDetail, editDialogOpen]);

  if (isLoading) {
    return (
      <Box display="flex" justifyContent="center" alignItems="center" minHeight={400}>
        <CircularProgress />
      </Box>
    );
  }

  if (error) {
    return (
      <Alert severity="error">
        Failed to load prompt templates. Please try again.
      </Alert>
    );
  }

  if (!templatesData) {
    return null;
  }

  // Get sorted types
  const sortedTypes = Object.keys(templatesData.templates_by_type).sort((a, b) => {
    const orderA = templatesData.type_metadata[a]?.order || 99;
    const orderB = templatesData.type_metadata[b]?.order || 99;
    return orderA - orderB;
  });

  const selectedTypeMetadata = selectedType ? templatesData.type_metadata[selectedType] : null;

  return (
    <Box>
      <Box mb={3}>
        <Typography variant="h4" gutterBottom>
          Prompt Templates
        </Typography>
        <Typography variant="body2" color="text.secondary">
          Configure system prompts that control agent behavior. Templates cascade from system defaults (ecosystem 1) to this ecosystem.
        </Typography>
      </Box>

      {saveSuccess && (
        <Alert severity="success" sx={{ mb: 2 }} onClose={() => setSaveSuccess(false)}>
          Template updated successfully!
        </Alert>
      )}

      {resetSuccess && (
        <Alert severity="success" sx={{ mb: 2 }} onClose={() => setResetSuccess(false)}>
          Template reset to inherit from system defaults.
        </Alert>
      )}

      <Box display="flex" gap={2} sx={{ height: 'calc(100vh - 280px)', minHeight: 600 }}>
        {/* Left panel: Template types and list */}
        <Paper 
          elevation={1}
          sx={{ 
            width: 350, 
            overflow: 'auto', 
            p: 2,
            display: 'flex',
            flexDirection: 'column',
            height: '100%'
          }}
        >
          <Typography component="h3" variant="h6" gutterBottom>
            Template Categories
          </Typography>
          <Divider sx={{ my: 2 }} />

          {sortedTypes.map((type) => {
            const metadata = templatesData.type_metadata[type];
            const templates = templatesData.templates_by_type[type] || [];
            return (
              <GameAccordion compat
                key={type}
                expanded={selectedType === type}
                onChange={(e, isExpanded) => setSelectedType(isExpanded ? type : null)}
              >
                <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                  <Box>
                    <Typography variant="subtitle1" fontWeight={600}>
                      {metadata?.name || type}
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      {templates.length} template{templates.length !== 1 ? 's' : ''}
                    </Typography>
                  </Box>
                </AccordionSummary>
                <AccordionDetails>
                  <Box display="flex" flexDirection="column" gap={1}>
                    {templates.map((template) => (
                      <Button
                        key={template.template_key}
                        variant={selectedTemplate === template.template_key ? 'contained' : 'outlined'}
                        size="small"
                        onClick={() => handleTemplateSelect(template.template_key)}
                        sx={{
                          justifyContent: 'flex-start',
                          textTransform: 'none',
                          mb: 0.5,
                        }}
                        startIcon={
                          template.is_overridden ? (
                            <CheckCircleIcon fontSize="small" color="primary" />
                          ) : (
                            <RadioButtonUncheckedIcon fontSize="small" />
                          )
                        }
                      >
                        <Box textAlign="left" flex={1}>
                          <Typography variant="body2" fontWeight={500}>
                            {template.name}
                          </Typography>
                          {template.description && (
                            <Typography variant="caption" color="text.secondary" display="block">
                              {template.description}
                            </Typography>
                          )}
                        </Box>
                      </Button>
                    ))}
                  </Box>
                </AccordionDetails>
              </GameAccordion>
            );
          })}
        </Paper>

        {/* Right panel: Template detail and editor */}
        <Paper 
          elevation={1}
          sx={{ 
            flex: 1, 
            overflow: 'hidden', 
            p: 3,
            display: 'flex',
            flexDirection: 'column',
            height: '100%'
          }}
        >
          {!selectedTemplate ? (
            <Box
              display="flex"
              flexDirection="column"
              alignItems="center"
              justifyContent="center"
              height="100%"
              color="text.secondary"
            >
              <InfoIcon sx={{ fontSize: 64, mb: 2, opacity: 0.5 }} />
              <Typography component="h3" variant="h6">Select a template to view and edit</Typography>
              <Typography variant="body2" mt={1}>
                Choose a template from the left panel to see its content and inheritance chain
              </Typography>
            </Box>
          ) : loadingDetail ? (
            <Box display="flex" justifyContent="center" alignItems="center" height="100%">
              <CircularProgress />
            </Box>
          ) : templateDetail ? (
            <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%', overflow: 'hidden' }}>
              {/* Fixed header section */}
              <Box sx={{ flexShrink: 0 }}>
                <Box display="flex" justifyContent="space-between" alignItems="flex-start" mb={2}>
                  <Box>
                    <Typography variant="h5" gutterBottom>
                      {templateDetail.metadata?.name || selectedTemplate}
                    </Typography>
                    {templateDetail.metadata?.description && (
                      <Typography variant="body2" color="text.secondary" mb={2}>
                        {templateDetail.metadata.description}
                      </Typography>
                    )}
                    <Box display="flex" gap={1} flexWrap="wrap" mb={2}>
                      <GameChip label={`Type: ${templateDetail.metadata?.template_type || 'unknown'}`} size="small" />
                      <GameChip
                        label={templateDetail.inheritance_chain[0]?.is_active ? 'Overridden' : 'Inherited'}
                        color={templateDetail.inheritance_chain[0]?.is_active ? 'primary' : 'default'}
                        size="small"
                      />
                      <GameChip label={`${templateDetail.content_length} chars`} size="small" />
                      {templateDetail.variables.length > 0 && (
                        <GameChip
                          label={`${templateDetail.variables.length} variable${templateDetail.variables.length !== 1 ? 's' : ''}`}
                          size="small"
                        />
                      )}
                    </Box>
                  </Box>
                  <Box display="flex" gap={1}>
                    {templateDetail.inheritance_chain[0]?.is_active && (
                      <Button
                        variant="outlined"
                        size="small"
                        onClick={handleReset}
                        disabled={resetMutation.isPending}
                        startIcon={<RefreshIcon />}
                      >
                        Reset to Inherit
                      </Button>
                    )}
                    <Button
                      variant="contained"
                      size="small"
                      onClick={handleEditOpen}
                      startIcon={<EditIcon />}
                    >
                      Edit
                    </Button>
                  </Box>
                </Box>

                <Divider sx={{ my: 2 }} />

              </Box>

              {/* Scrollable content section */}
              <Box sx={{ flex: 1, overflow: 'auto', minHeight: 0 }}>
                {/* Inheritance chain */}
                {templateDetail.inheritance_chain.length > 1 && (
                  <Box mb={3}>
                    <Typography variant="subtitle2" gutterBottom>
                      Inheritance Chain
                    </Typography>
                    {templateDetail.inheritance_chain.map((chain, idx) => (
                      <Paper
                        key={idx}
                        variant="outlined"
                        sx={{
                          p: 2,
                          mb: 1,
                          bgcolor: chain.is_active
                            ? 'var(--game-primary-glow)'
                            : 'var(--game-surface-medium)',
                          borderLeft: chain.is_active ? '3px solid' : '1px solid',
                          borderLeftColor: chain.is_active ? 'primary.main' : 'divider',
                          borderColor: 'divider',
                        }}
                      >
                        <Box display="flex" justifyContent="space-between" alignItems="center">
                          <Typography variant="body2" fontWeight={chain.is_active ? 600 : 400}>
                            {chain.ecosystem_name
                              ? `Ecosystem: ${chain.ecosystem_name} (ID: ${chain.ecosystem_id})`
                              : `Ecosystem ID: ${chain.ecosystem_id}`}
                          </Typography>
                          {chain.is_active && (
                            <GameChip label="Active" color="primary" size="small" />
                          )}
                        </Box>
                      </Paper>
                    ))}
                  </Box>
                )}

                {/* Template content */}
                <Box sx={{ display: 'flex', flexDirection: 'column', mb: 3 }}>
                  <Typography variant="subtitle2" gutterBottom>
                    Template Content
                  </Typography>
                  <Paper 
                    variant="outlined" 
                    sx={{ 
                      p: 2, 
                      minHeight: 300,
                      maxHeight: 600,
                      overflow: 'auto',
                      bgcolor: 'var(--game-surface-dark)',
                      borderColor: 'var(--game-border-subtle)',
                    }}
                  >
                    <Typography
                      component="pre"
                      variant="body2"
                      sx={{
                        whiteSpace: 'pre-wrap',
                        wordBreak: 'break-word',
                        fontFamily: 'monospace',
                        fontSize: '0.875rem',
                        m: 0,
                        color: 'text.primary',
                      }}
                    >
                      {templateDetail.content}
                    </Typography>
                  </Paper>
                </Box>

                {/* Variables */}
                {templateDetail.variables.length > 0 && (
                  <Box mt={3}>
                    <Typography variant="subtitle2" gutterBottom>
                      Available Variables
                    </Typography>
                    <Box display="flex" gap={1} flexWrap="wrap">
                      {templateDetail.variables.map((variable) => (
                        <GameChip
                          key={variable}
                          label={`{${variable}}`}
                          size="small"
                          variant="outlined"
                        />
                      ))}
                    </Box>
                    <Typography variant="caption" color="text.secondary" mt={1} display="block">
                      These variables will be substituted when the template is used
                    </Typography>
                  </Box>
                )}
              </Box>
            </Box>
          ) : null}
        </Paper>
      </Box>

      {/* Edit Dialog */}
      <GameDialog compat
        open={editDialogOpen}
        onClose={() => setEditDialogOpen(false)}
        maxWidth="md"
        fullWidth
      >
        <DialogTitle>
          <Box display="flex" justifyContent="space-between" alignItems="center">
            <Typography component="h3" variant="h6">
              Edit Template: {templateDetail?.metadata?.name || selectedTemplate}
            </Typography>
            <IconButton size="small" onClick={() => setEditDialogOpen(false)}>
              <CloseIcon />
            </IconButton>
          </Box>
        </DialogTitle>
        <DialogContent>
          <Alert severity="info" sx={{ mb: 2 }}>
            Editing this template will create an ecosystem-specific override. The system default will remain unchanged.
          </Alert>
          <TextField
            fullWidth
            multiline
            rows={15}
            value={editContent}
            onChange={(e) => setEditContent(e.target.value)}
            variant="outlined"
            sx={{
              '& .MuiInputBase-input': {
                fontFamily: 'monospace',
                fontSize: '0.875rem',
              },
              '& .MuiOutlinedInput-root': {
                bgcolor: 'var(--game-surface-dark)',
              },
            }}
          />
          {templateDetail && templateDetail.variables.length > 0 && (
            <Box mt={2}>
              <Typography variant="caption" color="text.secondary">
                Available variables: {templateDetail.variables.map((v) => `{${v}}`).join(', ')}
              </Typography>
            </Box>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setEditDialogOpen(false)}>Cancel</Button>
          <Button
            variant="contained"
            onClick={handleSave}
            disabled={updateMutation.isPending}
            startIcon={<SaveIcon />}
          >
            {updateMutation.isPending ? 'Saving...' : 'Save Override'}
          </Button>
        </DialogActions>
      </GameDialog>
    </Box>
  );
}

