import React, { useMemo, useState } from 'react'
import FilterIcon from '@mui/icons-material/FilterList'
import SearchIcon from '@mui/icons-material/Search'
import ListIcon from '@mui/icons-material/ViewList'
import GridIcon from '@mui/icons-material/ViewModule'
import {
  Alert,
  Box,
  Grid,
  InputAdornment,
  Skeleton,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Typography,
  alpha
} from '@mui/material'
import { useWorkflowTemplates } from '../../../hooks/useWorkflowsAPI'
import type { TemplateListItem } from '../../../types/workflows'
import { TemplateCard } from './TemplateCard'
import { UseTemplateDialog } from './UseTemplateDialog'
import { GameChip } from '../../game'
/**
 * Template Gallery Component
 *
 * Displays available workflow templates with filtering and search.
 */

interface TemplateGalleryProps {
  onTemplateInstantiated?: (workflowId: number) => void;
}

export function TemplateGallery({ onTemplateInstantiated }: TemplateGalleryProps) {
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedCategory, setSelectedCategory] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<'grid' | 'list'>('grid');
  const [selectedTemplate, setSelectedTemplate] = useState<TemplateListItem | null>(null);
  const [useDialogOpen, setUseDialogOpen] = useState(false);

  const { data, isLoading, error } = useWorkflowTemplates(selectedCategory || undefined);

  // Filter templates by search query
  const filteredTemplates = useMemo(() => {
    if (!data?.templates) return [];
    if (!searchQuery.trim()) return data.templates;

    const query = searchQuery.toLowerCase();
    return data.templates.filter(
      (t) =>
        t.name.toLowerCase().includes(query) ||
        t.description?.toLowerCase().includes(query) ||
        t.template_description?.toLowerCase().includes(query) ||
        t.template_category?.toLowerCase().includes(query)
    );
  }, [data?.templates, searchQuery]);

  const handleUseTemplate = (template: TemplateListItem) => {
    setSelectedTemplate(template);
    setUseDialogOpen(true);
  };

  const handleTemplateInstantiated = (workflowId: number) => {
    setUseDialogOpen(false);
    setSelectedTemplate(null);
    onTemplateInstantiated?.(workflowId);
  };

  if (error) {
    return (
      <Alert severity="error" sx={{ m: 2 }}>
        Failed to load templates: {(error as Error).message}
      </Alert>
    );
  }

  return (
    <Box sx={{ p: 2 }}>
      {/* Header & Controls */}
      <Box sx={{ mb: 3 }}>
        <Typography variant="h5" sx={{ mb: 2, fontWeight: 600 }}>
          Workflow Templates
        </Typography>

        <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap', alignItems: 'center' }}>
          {/* Search */}
          <TextField
            size="small"
            placeholder="Search templates..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            InputProps={{
              startAdornment: (
                <InputAdornment position="start">
                  <SearchIcon fontSize="small" />
                </InputAdornment>
              ),
            }}
            sx={{ minWidth: 250 }}
          />

          {/* Category filter */}
          <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap', flex: 1 }}>
            <GameChip
              label="All"
              size="small"
              variant={selectedCategory === null ? 'filled' : 'outlined'}
              onClick={() => setSelectedCategory(null)}
              color={selectedCategory === null ? 'primary' : 'default'}
            />
            {data?.categories?.map((category) => (
              <GameChip
                key={category}
                label={category}
                size="small"
                variant={selectedCategory === category ? 'filled' : 'outlined'}
                onClick={() => setSelectedCategory(category)}
                color={selectedCategory === category ? 'primary' : 'default'}
                sx={{ textTransform: 'capitalize' }}
              />
            ))}
          </Box>

          {/* View mode toggle */}
          <ToggleButtonGroup
            size="small"
            value={viewMode}
            exclusive
            onChange={(_, v) => v && setViewMode(v)}
          >
            <ToggleButton value="grid">
              <GridIcon fontSize="small" />
            </ToggleButton>
            <ToggleButton value="list">
              <ListIcon fontSize="small" />
            </ToggleButton>
          </ToggleButtonGroup>
        </Box>
      </Box>

      {/* Results count */}
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        {isLoading
          ? 'Loading templates...'
          : `${filteredTemplates.length} template${filteredTemplates.length !== 1 ? 's' : ''} available`}
      </Typography>

      {/* Template Grid/List */}
      {isLoading ? (
        <Grid container spacing={2}>
          {[...Array(6)].map((_, i) => (
            <Grid item xs={12} sm={6} md={4} key={i}>
              <Skeleton variant="rectangular" height={180} sx={{ borderRadius: 1 }} />
            </Grid>
          ))}
        </Grid>
      ) : filteredTemplates.length === 0 ? (
        <Box
          sx={{
            textAlign: 'center',
            py: 8,
            color: 'text.secondary',
          }}
        >
          <FilterIcon sx={{ fontSize: 48, mb: 2, opacity: 0.5 }} />
          <Typography variant="h6">No templates found</Typography>
          <Typography variant="body2">
            {searchQuery
              ? 'Try adjusting your search or filters'
              : 'No templates available in this category'}
          </Typography>
        </Box>
      ) : (
        <Grid container spacing={2}>
          {filteredTemplates.map((template) => (
            <Grid
              item
              xs={12}
              sm={viewMode === 'grid' ? 6 : 12}
              md={viewMode === 'grid' ? 4 : 12}
              key={template.id}
            >
              <TemplateCard template={template} onUse={handleUseTemplate} />
            </Grid>
          ))}
        </Grid>
      )}

      {/* Use Template Dialog */}
      <UseTemplateDialog
        open={useDialogOpen}
        template={selectedTemplate}
        onClose={() => setUseDialogOpen(false)}
        onSuccess={handleTemplateInstantiated}
      />
    </Box>
  );
}

export default TemplateGallery;
