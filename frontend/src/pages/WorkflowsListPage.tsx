import React, { useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import BugReportIcon from '@mui/icons-material/BugReport'
import CategoryIcon from '@mui/icons-material/Category'
import TemplateIcon from '@mui/icons-material/ContentCopy'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import ForkIcon from '@mui/icons-material/ForkRight'
import GroupsIcon from '@mui/icons-material/Groups'
import HistoryIcon from '@mui/icons-material/History'
import PrivateIcon from '@mui/icons-material/Lock'
import MoreVertIcon from '@mui/icons-material/MoreVert'
import PlayIcon from '@mui/icons-material/PlayArrow'
import PsychologyIcon from '@mui/icons-material/Psychology'
import PublicIcon from '@mui/icons-material/Public'
import PublishIcon from '@mui/icons-material/Publish'
import RefreshIcon from '@mui/icons-material/Refresh'
import SearchIcon from '@mui/icons-material/Search'
import ShareIcon from '@mui/icons-material/Share'
import {
  Alert,
  Box,
  Button,
  Card,
  CardActions,
  CardContent,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  Divider,
  Grid,
  IconButton,
  ListItemIcon,
  ListItemText,
  MenuItem,
  Paper,
  Tab,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { DiscoveryPageHeader } from '../components/common'
import { useEcosystem } from '../components/EcosystemProvider'
import { GameButton, GameChip, GameDialog, GameMenu, GameSearchFilterPanel, GameTooltip } from '../components/game'
import { useSession } from '../components/SessionManager'
import { PublishTemplateDialog, TemplateGallery } from '../components/workflows/templates'
import { VersionHistoryPanel } from '../components/workflows/versions'
import { useDeleteWorkflow, useShareWorkflow, useUnpublishTemplate, useWorkflows } from '../hooks/useWorkflowsAPI'
import type { LangGraphWorkflow } from '../types/workflows'
/**
 * Workflows List Page
 *
 * Displays all available workflows for the current ecosystem,
 * including both ecosystem-specific workflows and public system workflows.
 * Also provides access to workflow templates.
 *
 * Features:
 * - Grid/list view of workflows
 * - Templates gallery tab
 * - Create new workflow / Create from template
 * - Edit/delete/execute/publish/share actions
 * - Version history access
 * - Filter by status, type, public/private
 * - Search by name/description
 */

type TabValue = 'workflows' | 'templates';

export default function WorkflowsListPage() {
  const navigate = useNavigate();
  const { id: ecosystemId, slug: ecosystemSlug } = useEcosystem();
  const { user } = useSession();

  // Fetch workflows
  const { data: workflows = [], isLoading, error, refetch } = useWorkflows(ecosystemId);
  const deleteWorkflowMutation = useDeleteWorkflow(ecosystemId);

  // State
  const [activeTab, setActiveTab] = useState<TabValue>('workflows');
  const [searchQuery, setSearchQuery] = useState('');
  const [filterStatus, setFilterStatus] = useState<string>('all');
  const [filterType, setFilterType] = useState<string>('all');
  const [anchorEl, setAnchorEl] = useState<null | HTMLElement>(null);
  const [selectedWorkflow, setSelectedWorkflow] = useState<LangGraphWorkflow | null>(null);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [publishDialogOpen, setPublishDialogOpen] = useState(false);
  const [versionDrawerOpen, setVersionDrawerOpen] = useState(false);

  // Share mutation
  const shareMutation = useShareWorkflow(selectedWorkflow?.slug || '', ecosystemId);
  const unpublishMutation = useUnpublishTemplate(selectedWorkflow?.slug || '', ecosystemId);

  // Handlers
  const handleMenuOpen = (event: React.MouseEvent<HTMLElement>, workflow: LangGraphWorkflow) => {
    setAnchorEl(event.currentTarget);
    setSelectedWorkflow(workflow);
  };

  const handleMenuClose = () => {
    setAnchorEl(null);
  };

  const handleCreateWorkflow = () => {
    navigate(`/ecosystem/${ecosystemSlug}/workflows/new`);
  };

  const handleEditWorkflow = (workflow: LangGraphWorkflow) => {
    navigate(`/ecosystem/${ecosystemSlug}/workflows/${workflow.slug}`);
    handleMenuClose();
  };

  const handleExecuteWorkflow = (workflow: LangGraphWorkflow) => {
    navigate(`/ecosystem/${ecosystemSlug}/workflows/${workflow.slug}?execute=true`);
    handleMenuClose();
  };

  const handleDeleteClick = (workflow: LangGraphWorkflow) => {
    setSelectedWorkflow(workflow);
    setDeleteDialogOpen(true);
    handleMenuClose();
  };

  const handleDeleteConfirm = async () => {
    if (selectedWorkflow) {
      try {
        await deleteWorkflowMutation.mutateAsync(selectedWorkflow.slug);
        setDeleteDialogOpen(false);
        setSelectedWorkflow(null);
      } catch (error) {
        console.error('Failed to delete workflow:', error);
      }
    }
  };

  const handleDeleteCancel = () => {
    setDeleteDialogOpen(false);
    setSelectedWorkflow(null);
  };

  const handlePublishClick = () => {
    setPublishDialogOpen(true);
    handleMenuClose();
  };

  const handleUnpublishClick = async () => {
    if (selectedWorkflow) {
      try {
        await unpublishMutation.mutateAsync();
        refetch();
      } catch (error) {
        console.error('Failed to unpublish template:', error);
      }
    }
    handleMenuClose();
  };

  const handleShareToggle = async () => {
    if (selectedWorkflow) {
      try {
        await shareMutation.mutateAsync({ is_public: !selectedWorkflow.is_public });
        refetch();
      } catch (error) {
        console.error('Failed to toggle share:', error);
      }
    }
    handleMenuClose();
  };

  const handleVersionHistory = () => {
    setVersionDrawerOpen(true);
    handleMenuClose();
  };

  const handleForkWorkflow = () => {
    if (selectedWorkflow) {
      navigate(`/ecosystem/${ecosystemSlug}/workflows/new?fork=${selectedWorkflow.id}`);
    }
    handleMenuClose();
  };

  const handleTemplateInstantiated = (workflowId: number) => {
    setActiveTab('workflows');
    refetch();
    navigate(`/ecosystem/${ecosystemSlug}/workflows`);
  };

  // Filter workflows
  const filteredWorkflows = workflows.filter((workflow) => {
    // Search filter
    if (searchQuery) {
      const query = searchQuery.toLowerCase();
      const matchesSearch =
        workflow.name.toLowerCase().includes(query) ||
        workflow.description?.toLowerCase().includes(query) ||
        workflow.slug.toLowerCase().includes(query);
      if (!matchesSearch) return false;
    }

    // Status filter
    if (filterStatus !== 'all') {
      if (filterStatus === 'active' && !workflow.is_active) return false;
      if (filterStatus === 'inactive' && workflow.is_active) return false;
      if (filterStatus === 'template' && !workflow.is_template) return false;
    }

    // Type filter
    if (filterType !== 'all') {
      if (filterType === 'public' && !workflow.is_public) return false;
      if (filterType === 'private' && workflow.is_public) return false;
    }

    return true;
  });

  // Loading state
  if (isLoading && activeTab === 'workflows') {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '50vh' }}>
        <CircularProgress />
      </Box>
    );
  }

  // Error state
  if (error && activeTab === 'workflows') {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">
          Failed to load workflows: {error instanceof Error ? error.message : 'Unknown error'}
        </Alert>
      </Box>
    );
  }

  return (
    <Box sx={{ p: 3 }}>
      <DiscoveryPageHeader
        title="Workflow Builder"
        description="Design, publish, and execute multi-agent workflows with the standardized authenticated discovery-style shell."
        actions={
          <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap', justifyContent: 'flex-end' }}>
            <GameTooltip title="Refresh">
              <IconButton onClick={() => refetch()}>
                <RefreshIcon />
              </IconButton>
            </GameTooltip>
            {user?.is_superuser && (
              <GameButton
                variant="ghost"
                size="sm"
                startIcon={<BugReportIcon />}
                onClick={() => navigate(`/ecosystem/${ecosystemSlug}/workflows/prompt-debugger`)}
              >
                Prompt Debugger
              </GameButton>
            )}
            <GameButton variant="primary" size="sm" startIcon={<AddIcon />} onClick={handleCreateWorkflow}>
              Create Workflow
            </GameButton>
          </Box>
        }
      />

      {/* Tabs */}
      <Box sx={{ borderBottom: 1, borderColor: 'divider', mb: 3 }}>
        <Tabs value={activeTab} onChange={(_, v) => setActiveTab(v)}>
          <Tab value="workflows" label="My Workflows" />
          <Tab value="templates" label="Templates" icon={<TemplateIcon />} iconPosition="start" />
        </Tabs>
      </Box>

      {/* Tab Content */}
      {activeTab === 'workflows' ? (
        <>
          {/* Filters */}
          <GameSearchFilterPanel
            searchPlaceholder="Search workflows..."
            searchValue={searchQuery}
            onSearchChange={setSearchQuery}
            searchAriaLabel="Search workflows"
            filters={[
              {
                key: 'status',
                label: 'Status',
                value: filterStatus,
                options: [
                  { value: 'all', label: 'All' },
                  { value: 'active', label: 'Active' },
                  { value: 'inactive', label: 'Inactive' },
                  { value: 'template', label: 'Templates' },
                ],
                onChange: setFilterStatus,
                width: { xs: 12, sm: 6, md: 3 },
              },
              {
                key: 'visibility',
                label: 'Visibility',
                value: filterType,
                options: [
                  { value: 'all', label: 'All' },
                  { value: 'public', label: 'Public' },
                  { value: 'private', label: 'Private' },
                ],
                onChange: setFilterType,
                width: { xs: 12, sm: 6, md: 3 },
              },
            ]}
            sx={{ mb: 2 }}
          />

          <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
            {filteredWorkflows.length} workflow{filteredWorkflows.length !== 1 ? 's' : ''}
          </Typography>

          {/* Workflows Grid */}
          {filteredWorkflows.length === 0 ? (
            <Paper sx={{ p: 4, textAlign: 'center' }}>
              <Typography variant="h6" color="text.secondary" gutterBottom>
                {searchQuery || filterStatus !== 'all' || filterType !== 'all'
                  ? 'No workflows match your filters'
                  : 'No workflows yet'}
              </Typography>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                {searchQuery || filterStatus !== 'all' || filterType !== 'all'
                  ? 'Try adjusting your search or filters'
                  : 'Create your first workflow or start from a template'}
              </Typography>
              {!searchQuery && filterStatus === 'all' && filterType === 'all' && (
                <Box sx={{ display: 'flex', gap: 2, justifyContent: 'center' }}>
                  <Button variant="contained" startIcon={<AddIcon />} onClick={handleCreateWorkflow}>
                    Create Workflow
                  </Button>
                  <Button
                    variant="outlined"
                    startIcon={<TemplateIcon />}
                    onClick={() => setActiveTab('templates')}
                  >
                    Browse Templates
                  </Button>
                </Box>
              )}
            </Paper>
          ) : (
            <Grid container spacing={3}>
              {filteredWorkflows.map((workflow) => (
                <Grid item xs={12} sm={6} md={4} key={workflow.id}>
                  <Card
                    sx={{
                      height: '100%',
                      display: 'flex',
                      flexDirection: 'column',
                      borderLeft: workflow.is_template ? '4px solid' : undefined,
                      borderLeftColor: workflow.is_template ? 'secondary.main' : undefined,
                      '&:hover': { boxShadow: 4 },
                    }}
                  >
                    <CardContent sx={{ flexGrow: 1 }}>
                      {/* Header */}
                      <Box
                        sx={{
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'flex-start',
                          mb: 2,
                        }}
                      >
                        <Box sx={{ flexGrow: 1 }}>
                          <Typography variant="h6" component="div" gutterBottom>
                            {workflow.name}
                          </Typography>
                          <Typography variant="caption" color="text.secondary">
                            {workflow.slug}
                          </Typography>
                        </Box>
                        <IconButton size="small" onClick={(e) => handleMenuOpen(e, workflow)}>
                          <MoreVertIcon />
                        </IconButton>
                      </Box>

                      {/* Description */}
                      <Typography
                        variant="body2"
                        color="text.secondary"
                        sx={{
                          mb: 2,
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          display: '-webkit-box',
                          WebkitLineClamp: 3,
                          WebkitBoxOrient: 'vertical',
                        }}
                      >
                        {workflow.description || 'No description'}
                      </Typography>

                      {/* Chips */}
                      <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
                        <GameChip
                          size="small"
                          label={workflow.is_active ? 'Active' : 'Inactive'}
                          color={workflow.is_active ? 'success' : 'default'}
                        />
                        {workflow.is_template && (
                          <GameChip
                            size="small"
                            icon={<TemplateIcon />}
                            label={workflow.template_category || 'Template'}
                            color="secondary"
                            sx={{ textTransform: 'capitalize' }}
                          />
                        )}
                        {workflow.is_public && (
                          <GameChip size="small" icon={<PublicIcon />} label="Public" color="info" />
                        )}
                        {!workflow.is_public && !workflow.is_template && (
                          <GameChip size="small" icon={<PrivateIcon />} label="Private" />
                        )}
                        {workflow.schedule_cron && (
                          <GameChip size="small" label="Scheduled" color="primary" variant="outlined" />
                        )}
                        {workflow.workflow_category === 'multi_agent' && (
                          <GameChip
                            size="small"
                            icon={<GroupsIcon />}
                            label="Multi-Agent"
                            variant="outlined"
                          />
                        )}
                      </Box>

                      {/* Stats */}
                      <Box sx={{ mt: 2, display: 'flex', gap: 2 }}>
                        <Typography variant="caption" color="text.secondary">
                          Nodes: {workflow.reactflow_definition?.nodes?.length || 0}
                        </Typography>
                        <Typography variant="caption" color="text.secondary">
                          v{workflow.version || 1}
                        </Typography>
                        {workflow.execution_count > 0 && (
                          <Typography variant="caption" color="text.secondary">
                            {workflow.execution_count} runs
                          </Typography>
                        )}
                      </Box>
                    </CardContent>

                    <CardActions sx={{ justifyContent: 'space-between', px: 2, pb: 2 }}>
                      <Button
                        size="small"
                        startIcon={<PlayIcon />}
                        onClick={() => handleExecuteWorkflow(workflow)}
                      >
                        Execute
                      </Button>
                      <Button
                        size="small"
                        startIcon={<EditIcon />}
                        onClick={() => handleEditWorkflow(workflow)}
                      >
                        Edit
                      </Button>
                    </CardActions>
                  </Card>
                </Grid>
              ))}
            </Grid>
          )}
        </>
      ) : (
        /* Templates Tab */
        <TemplateGallery onTemplateInstantiated={handleTemplateInstantiated} />
      )}

      {/* Context Menu */}
      <GameMenu anchorEl={anchorEl} open={Boolean(anchorEl)} onClose={handleMenuClose}>
        <MenuItem onClick={() => selectedWorkflow && handleEditWorkflow(selectedWorkflow)}>
          <ListItemIcon>
            <EditIcon fontSize="small" />
          </ListItemIcon>
          <ListItemText>Edit</ListItemText>
        </MenuItem>
        <MenuItem onClick={() => selectedWorkflow && handleExecuteWorkflow(selectedWorkflow)}>
          <ListItemIcon>
            <PlayIcon fontSize="small" />
          </ListItemIcon>
          <ListItemText>Execute</ListItemText>
        </MenuItem>
        <Divider />
        <MenuItem onClick={handleVersionHistory}>
          <ListItemIcon>
            <HistoryIcon fontSize="small" />
          </ListItemIcon>
          <ListItemText>Version History</ListItemText>
        </MenuItem>
        <MenuItem onClick={handleForkWorkflow}>
          <ListItemIcon>
            <ForkIcon fontSize="small" />
          </ListItemIcon>
          <ListItemText>Fork Workflow</ListItemText>
        </MenuItem>
        <Divider />
        {selectedWorkflow?.is_template ? (
          <MenuItem onClick={handleUnpublishClick}>
            <ListItemIcon>
              <PublishIcon fontSize="small" />
            </ListItemIcon>
            <ListItemText>Unpublish Template</ListItemText>
          </MenuItem>
        ) : (
          <MenuItem onClick={handlePublishClick}>
            <ListItemIcon>
              <PublishIcon fontSize="small" />
            </ListItemIcon>
            <ListItemText>Publish as Template</ListItemText>
          </MenuItem>
        )}
        <MenuItem onClick={handleShareToggle}>
          <ListItemIcon>
            <ShareIcon fontSize="small" />
          </ListItemIcon>
          <ListItemText>{selectedWorkflow?.is_public ? 'Make Private' : 'Share Publicly'}</ListItemText>
        </MenuItem>
        <Divider />
        <MenuItem
          onClick={() => selectedWorkflow && handleDeleteClick(selectedWorkflow)}
          disabled={selectedWorkflow?.is_system}
          sx={{ color: 'error.main' }}
        >
          <ListItemIcon>
            <DeleteIcon fontSize="small" color="error" />
          </ListItemIcon>
          <ListItemText>Delete</ListItemText>
        </MenuItem>
      </GameMenu>

      {/* Delete Confirmation Dialog */}
      <GameDialog compat open={deleteDialogOpen} onClose={handleDeleteCancel}>
        <DialogTitle>Delete Workflow?</DialogTitle>
        <DialogContent>
          <DialogContentText>
            Are you sure you want to delete "{selectedWorkflow?.name}"? This action cannot be undone.
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={handleDeleteCancel}>Cancel</Button>
          <Button
            onClick={handleDeleteConfirm}
            color="error"
            variant="contained"
            disabled={deleteWorkflowMutation.isPending}
          >
            {deleteWorkflowMutation.isPending ? 'Deleting...' : 'Delete'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Publish Template Dialog */}
      <PublishTemplateDialog
        open={publishDialogOpen}
        workflow={selectedWorkflow}
        ecosystemId={ecosystemId}
        onClose={() => setPublishDialogOpen(false)}
        onSuccess={() => {
          setPublishDialogOpen(false);
          refetch();
        }}
      />

      {/* Version History Drawer */}
      <GameDialog compat
        open={versionDrawerOpen}
        onClose={() => setVersionDrawerOpen(false)}
        maxWidth="sm"
        fullWidth
        PaperProps={{ sx: { height: '80vh' } }}
      >
        <DialogTitle>Version History</DialogTitle>
        <DialogContent sx={{ p: 0 }}>
          {selectedWorkflow && (
            <VersionHistoryPanel
              workflowId={selectedWorkflow.id}
              currentVersion={selectedWorkflow.version}
              onVersionSelect={(v) => console.log('Selected version:', v)}
            />
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setVersionDrawerOpen(false)}>Close</Button>
        </DialogActions>
      </GameDialog>
    </Box>
  );
}
