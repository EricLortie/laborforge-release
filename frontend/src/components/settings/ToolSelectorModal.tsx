import React, { useEffect, useMemo, useState } from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import SearchIcon from '@mui/icons-material/Search'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Checkbox,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  Grid,
  InputAdornment,
  Tab,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import { fetchToolCategories, getToolCategoriesSync, isToolImplementedSync } from '../../constants/tools'
import type { ToolKey } from '../../constants/tools'
import { GameChip, GameDialog } from '../game'

interface ToolSelectorModalProps {
  open: boolean;
  onClose: () => void;
  selectedTools: string[];
  onSelectionChange: (tools: string[]) => void;
  title: string;
  description?: string;
  mode?: 'include' | 'exclude';
}

interface ToolInfo {
  key: ToolKey;
  label: string;
  description?: string;
  category: string;
  implemented: boolean;
}

export default function ToolSelectorModal({
  open,
  onClose,
  selectedTools,
  onSelectionChange,
  title,
  description,
  mode = 'include'
}: ToolSelectorModalProps) {
  const [searchTerm, setSearchTerm] = useState('');
  const [allTools, setAllTools] = useState<ToolInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedCategory, setSelectedCategory] = useState<string>('all');
  const [localSelection, setLocalSelection] = useState<string[]>(selectedTools);

  // Load tools
  useEffect(() => {
    const loadTools = async () => {
      try {
        setLoading(true);
        await fetchToolCategories();
        const categories = getToolCategoriesSync();
        
        const tools: ToolInfo[] = [];
        categories.forEach(category => {
          category.options.forEach(option => {
            tools.push({
              key: option.key,
              label: option.label,
              description: option.description,
              category: category.label,
              implemented: isToolImplementedSync(option.key)
            });
          });
        });
        
        setAllTools(tools);
      } catch (error) {
        console.error('Error loading tools:', error);
      } finally {
        setLoading(false);
      }
    };
    
    if (open) {
      loadTools();
    }
  }, [open]);

  // Reset local selection when dialog opens
  useEffect(() => {
    if (open) {
      setLocalSelection(selectedTools);
    }
  }, [open, selectedTools]);

  // Get unique categories
  const categories = useMemo(() => {
    const cats = new Set(allTools.map(tool => tool.category));
    return ['all', ...Array.from(cats)];
  }, [allTools]);

  // Filter tools
  const filteredTools = useMemo(() => {
    return allTools.filter(tool => {
      const matchesSearch = !searchTerm || 
        tool.label.toLowerCase().includes(searchTerm.toLowerCase()) ||
        tool.description?.toLowerCase().includes(searchTerm.toLowerCase()) ||
        tool.key.toLowerCase().includes(searchTerm.toLowerCase());
      
      const matchesCategory = selectedCategory === 'all' || tool.category === selectedCategory;
      
      return matchesSearch && matchesCategory;
    });
  }, [allTools, searchTerm, selectedCategory]);

  // Count selected tools
  const selectedCount = localSelection.length;

  // Handle tool toggle
  const handleToggle = (toolKey: string) => {
    setLocalSelection(prev => {
      if (prev.includes(toolKey)) {
        return prev.filter(k => k !== toolKey);
      } else {
        return [...prev, toolKey];
      }
    });
  };

  // Handle select all filtered
  const handleSelectAllFiltered = () => {
    const filteredKeys = filteredTools.map(t => t.key);
    setLocalSelection(prev => {
      const newSelection = new Set([...prev, ...filteredKeys]);
      return Array.from(newSelection);
    });
  };

  // Handle deselect all filtered
  const handleDeselectAllFiltered = () => {
    const filteredKeys = new Set(filteredTools.map(t => t.key));
    setLocalSelection(prev => prev.filter(k => !filteredKeys.has(k as ToolKey)));
  };

  // Handle save
  const handleSave = () => {
    onSelectionChange(localSelection);
    onClose();
  };

  // Handle cancel
  const handleCancel = () => {
    setLocalSelection(selectedTools);
    onClose();
  };

  return (
    <GameDialog compat 
      open={open} 
      onClose={handleCancel}
      maxWidth="lg"
      fullWidth
      PaperProps={{
        sx: { height: '80vh' }
      }}
    >
      <DialogTitle>
        <Box display="flex" justifyContent="space-between" alignItems="center">
          <Box>
            <Typography component="h3" variant="h6">{title}</Typography>
            {description && (
              <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                {description}
              </Typography>
            )}
          </Box>
          <GameChip 
            label={`${selectedCount} selected`} 
            color={mode === 'include' ? 'success' : 'error'}
            size="small"
          />
        </Box>
      </DialogTitle>
      
      <DialogContent dividers>
        {/* Search and Filters */}
        <Box sx={{ mb: 2 }}>
          <TextField
            fullWidth
            placeholder="Search tools by name, ID, or description..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            InputProps={{
              startAdornment: (
                <InputAdornment position="start">
                  <SearchIcon />
                </InputAdornment>
              ),
            }}
            size="small"
            sx={{ mb: 2 }}
          />
          
          {/* Category Tabs */}
          <Box sx={{ borderBottom: 1, borderColor: 'divider', mb: 2 }}>
            <Tabs 
              value={selectedCategory} 
              onChange={(e, val) => setSelectedCategory(val)}
              variant="scrollable"
              scrollButtons="auto"
            >
              {categories.map(cat => (
                <Tab 
                  key={cat} 
                  label={cat === 'all' ? 'All Tools' : cat} 
                  value={cat}
                />
              ))}
            </Tabs>
          </Box>

          {/* Bulk Actions */}
          <Box display="flex" gap={1} alignItems="center">
            <Button 
              size="small" 
              onClick={handleSelectAllFiltered}
              disabled={loading}
            >
              Select All Filtered ({filteredTools.length})
            </Button>
            <Button 
              size="small" 
              onClick={handleDeselectAllFiltered}
              disabled={loading}
            >
              Deselect All Filtered
            </Button>
          </Box>
        </Box>

        {/* Tools Grid */}
        {loading ? (
          <Box display="flex" justifyContent="center" alignItems="center" minHeight={200}>
            <Typography color="text.secondary">Loading tools...</Typography>
          </Box>
        ) : filteredTools.length === 0 ? (
          <Alert severity="info">
            No tools match your search criteria. Try adjusting your filters.
          </Alert>
        ) : (
          <Grid container spacing={2}>
            {filteredTools.map(tool => (
              <Grid item xs={12} sm={6} md={4} key={tool.key}>
                <Card 
                  variant="outlined"
                  sx={{ 
                    height: '100%',
                    cursor: 'pointer',
                    bgcolor: localSelection.includes(tool.key) 
                      ? (mode === 'include' ? 'success.50' : 'error.50')
                      : 'background.paper',
                    border: localSelection.includes(tool.key) 
                      ? 2 
                      : 1,
                    borderColor: localSelection.includes(tool.key)
                      ? (mode === 'include' ? 'success.main' : 'error.main')
                      : 'divider',
                    transition: 'all 0.2s',
                    '&:hover': {
                      borderColor: mode === 'include' ? 'success.main' : 'error.main',
                      boxShadow: 2
                    }
                  }}
                  onClick={() => handleToggle(tool.key)}
                >
                  <CardContent>
                    <Box display="flex" justifyContent="space-between" alignItems="start" mb={1}>
                      <Box flex={1}>
                        <Typography variant="subtitle2" fontWeight="bold">
                          {tool.label}
                        </Typography>
                      </Box>
                      <Checkbox 
                        checked={localSelection.includes(tool.key)}
                        onChange={() => handleToggle(tool.key)}
                        onClick={(e) => e.stopPropagation()}
                        color={mode === 'include' ? 'success' : 'error'}
                        size="small"
                      />
                    </Box>

                    <Typography 
                      variant="caption" 
                      sx={{ 
                        fontFamily: 'monospace',
                        display: 'block',
                        mb: 1,
                        opacity: 0.7
                      }}
                    >
                      {tool.key}
                    </Typography>

                    {tool.description && (
                      <Typography variant="body2" color="text.secondary" sx={{ mb: 1, fontSize: '0.8rem' }}>
                        {tool.description}
                      </Typography>
                    )}

                    <Box display="flex" gap={0.5} flexWrap="wrap" mt={1}>
                      <GameChip 
                        label={tool.category} 
                        size="small" 
                        variant="outlined"
                        sx={{ fontSize: '0.7rem' }}
                      />
                      {tool.implemented ? (
                        <GameChip 
                          label="Implemented" 
                          size="small" 
                          color="success"
                          icon={<CheckCircleIcon />}
                          sx={{ fontSize: '0.7rem' }}
                        />
                      ) : (
                        <GameChip 
                          label="Not Implemented" 
                          size="small" 
                          color="warning"
                          icon={<WarningIcon />}
                          sx={{ fontSize: '0.7rem' }}
                        />
                      )}
                    </Box>
                  </CardContent>
                </Card>
              </Grid>
            ))}
          </Grid>
        )}
      </DialogContent>

      <DialogActions>
        <Box display="flex" justifyContent="space-between" width="100%" px={2}>
          <Typography variant="body2" color="text.secondary">
            {selectedCount} tool{selectedCount !== 1 ? 's' : ''} selected
          </Typography>
          <Box display="flex" gap={1}>
            <Button onClick={handleCancel}>
              Cancel
            </Button>
            <Button 
              onClick={handleSave} 
              variant="contained"
              color={mode === 'include' ? 'success' : 'error'}
            >
              Apply Selection
            </Button>
          </Box>
        </Box>
      </DialogActions>
    </GameDialog>
  );
}

