import React, { useMemo, useState } from 'react'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import SearchIcon from '@mui/icons-material/Search'
import {
  AccordionDetails,
  AccordionSummary,
  Box,
  InputAdornment,
  Paper,
  Popover,
  TextField,
  Typography,
  alpha
} from '@mui/material'
import {
  CATEGORY_COLORS,
  CATEGORY_ICONS,
  NODE_TYPES,
  getCategoriesWithCounts,
} from '../../constants/nodeTypes'
import { useNodeTypeCatalog } from '../../hooks/useWorkflowsAPI'
import type { NodeCategory, NodeTypeMetadata } from '../../types/workflows'
import { CollapsibleSidebar, useSidebarContext } from '../layout/CollapsibleSidebar'
import { GameAccordion, GameChip, GameTooltip } from '../game'
/**
 * Node Palette Component
 * 
 * Collapsible sidebar displaying all available workflow node types
 * organized by category with drag-and-drop support.
 * 
 * Features:
 * - Categorized node library
 * - Drag-and-drop to canvas
 * - Search and filter
 * - Collapsible categories
 * - Collapsible sidebar (320px ↔ 64px)
 * - Icon-only mode when collapsed
 * - Node descriptions
 */

interface NodePaletteProps {
  onNodeDragStart: (event: React.DragEvent, nodeType: NodeTypeMetadata) => void;
}

/**
 * Individual node item in the palette
 */
const NodePaletteItem: React.FC<{
  node: NodeTypeMetadata;
  onDragStart: (event: React.DragEvent, nodeType: NodeTypeMetadata) => void;
}> = ({ node, onDragStart }) => {
  const unavailable = node.available === false;

  return (
    <Paper
      draggable={!unavailable}
      onDragStart={(e) => {
        if (!unavailable) {
          onDragStart(e, node);
        }
      }}
      sx={{
        p: 1.5,
        mb: 1,
        cursor: unavailable ? 'not-allowed' : 'grab',
        opacity: unavailable ? 0.55 : 1,
        border: 1,
        borderColor: 'divider',
        borderLeft: 3,
        borderLeftColor: node.color,
        transition: 'all 0.2s ease-in-out',
        '&:hover': {
          bgcolor: alpha(node.color, 0.05),
          borderColor: node.color,
          transform: 'translateX(4px)',
          boxShadow: 2,
        },
        '&:active': {
          cursor: 'grabbing',
          transform: 'scale(0.98)',
        },
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1 }}>
        {/* Node Icon */}
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            width: 32,
            height: 32,
            borderRadius: 1,
            bgcolor: alpha(node.color, 0.1),
            fontSize: '1.2rem',
            flexShrink: 0,
          }}
        >
          {node.icon}
        </Box>
        
        {/* Node Info */}
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography 
            variant="body2" 
            fontWeight="medium"
            sx={{ 
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {node.label}
          </Typography>
          <Typography 
            variant="caption" 
            color="text.secondary"
            sx={{ 
              display: 'block',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {node.description}
          </Typography>
          {(node.restricted || unavailable) && (
            <Box sx={{ mt: 0.75, display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
              {node.restricted && (
                <GameChip size="small" label={node.required_role === 'superuser' ? 'System only' : 'Restricted'} />
              )}
              {unavailable && (
                <GameChip size="small" color="warning" label="Unavailable in this workspace" />
              )}
            </Box>
          )}
        </Box>
      </Box>
    </Paper>
  );
};

/**
 * Collapsed category icon (shown when sidebar is collapsed)
 */
const CollapsedCategoryIcon: React.FC<{
  category: NodeCategory;
  nodeCount: number;
  onClick: (event: React.MouseEvent<HTMLElement>) => void;
}> = ({ category, nodeCount, onClick }) => {
  const categoryColor = CATEGORY_COLORS[category];
  const categoryIcon = CATEGORY_ICONS[category];
  const categoryLabel = category.replace(/_/g, ' ').replace(/\b\w/g, (l) => l.toUpperCase());

  return (
    <GameTooltip title={`${categoryLabel} (${nodeCount} nodes)`} placement="right" arrow>
      <Box
        onClick={onClick}
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          width: 48,
          height: 48,
          mx: 'auto',
          mb: 1,
          borderRadius: 2,
          bgcolor: alpha(categoryColor, 0.1),
          border: 2,
          borderColor: categoryColor,
          cursor: 'pointer',
          transition: 'all 0.2s ease-in-out',
          position: 'relative',
          '&:hover': {
            bgcolor: alpha(categoryColor, 0.2),
            transform: 'scale(1.05)',
            boxShadow: 2,
          },
        }}
      >
        <Typography sx={{ fontSize: '1.5rem' }}>{categoryIcon}</Typography>
        {nodeCount > 0 && (
          <Box
            sx={{
              position: 'absolute',
              top: -4,
              right: -4,
              width: 20,
              height: 20,
              borderRadius: '50%',
              bgcolor: categoryColor,
              color: 'white',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: '0.7rem',
              fontWeight: 'bold',
            }}
          >
            {nodeCount > 9 ? '9+' : nodeCount}
          </Box>
        )}
      </Box>
    </GameTooltip>
  );
};

/**
 * Category section in the palette
 */
const NodeCategory: React.FC<{
  category: NodeCategory;
  nodes: NodeTypeMetadata[];
  expanded: boolean;
  onToggle: () => void;
  onNodeDragStart: (event: React.DragEvent, nodeType: NodeTypeMetadata) => void;
}> = ({ category, nodes, expanded, onToggle, onNodeDragStart }) => {
  const categoryColor = CATEGORY_COLORS[category];
  const categoryIcon = CATEGORY_ICONS[category];
  const categoryLabel = category.replace(/_/g, ' ').replace(/\b\w/g, (l) => l.toUpperCase());

  return (
    <GameAccordion compat 
      expanded={expanded} 
      onChange={onToggle}
      sx={{
        mb: 1,
        '&:before': {
          display: 'none',
        },
        boxShadow: 1,
      }}
    >
      <AccordionSummary
        expandIcon={<ExpandMoreIcon />}
        sx={{
          bgcolor: alpha(categoryColor, 0.05),
          borderLeft: 3,
          borderLeftColor: categoryColor,
          '&:hover': {
            bgcolor: alpha(categoryColor, 0.1),
          },
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, width: '100%' }}>
          <Typography sx={{ fontSize: '1.2rem' }}>{categoryIcon}</Typography>
          <Typography variant="subtitle2" fontWeight="bold" sx={{ flex: 1 }}>
            {categoryLabel}
          </Typography>
          <GameChip 
            label={nodes.length} 
            size="small"
            sx={{
              height: 20,
              bgcolor: alpha(categoryColor, 0.2),
              color: categoryColor,
              fontWeight: 'bold',
            }}
          />
        </Box>
      </AccordionSummary>
      <AccordionDetails sx={{ p: 2 }}>
        {nodes.map((node) => (
          <NodePaletteItem
            key={node.type}
            node={node}
            onDragStart={onNodeDragStart}
          />
        ))}
      </AccordionDetails>
    </GameAccordion>
  );
};

/**
 * Category popover for collapsed sidebar - shows draggable nodes
 */
const CategoryPopover: React.FC<{
  category: NodeCategory | null;
  nodes: NodeTypeMetadata[];
  anchorEl: HTMLElement | null;
  open: boolean;
  onClose: () => void;
  onNodeDragStart: (event: React.DragEvent, nodeType: NodeTypeMetadata) => void;
}> = ({ category, nodes, anchorEl, open, onClose, onNodeDragStart }) => {
  if (!category) return null;
  const categoryColor = CATEGORY_COLORS[category];
  const categoryIcon = CATEGORY_ICONS[category];
  const categoryLabel = category.replace(/_/g, ' ').replace(/\b\w/g, (l) => l.toUpperCase());

  return (
    <Popover
      open={open}
      anchorEl={anchorEl}
      onClose={onClose}
      anchorOrigin={{
        vertical: 'top',
        horizontal: 'right',
      }}
      transformOrigin={{
        vertical: 'top',
        horizontal: 'left',
      }}
      sx={{
        '& .MuiPopover-paper': {
          width: 280,
          maxHeight: 400,
          overflow: 'hidden',
          display: 'flex',
          flexDirection: 'column',
          ml: 1,
        },
      }}
    >
      {/* Popover Header */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          p: 1.5,
          borderBottom: 1,
          borderColor: 'divider',
          bgcolor: alpha(categoryColor, 0.05),
        }}
      >
        <Typography sx={{ fontSize: '1.2rem' }}>{categoryIcon}</Typography>
        <Typography variant="subtitle2" fontWeight="bold">
          {categoryLabel}
        </Typography>
        <GameChip
          label={nodes.length}
          size="small"
          sx={{
            height: 18,
            fontSize: '0.65rem',
            bgcolor: alpha(categoryColor, 0.2),
            color: categoryColor,
            fontWeight: 'bold',
            ml: 'auto',
          }}
        />
      </Box>

      {/* Draggable Nodes List */}
      <Box sx={{ flex: 1, overflow: 'auto', p: 1.5 }}>
        {nodes.map((node) => (
          <Paper
            key={node.type}
            draggable
            onDragStart={(e) => {
              onNodeDragStart(e, node);
              onClose(); // Close popover when drag starts
            }}
            sx={{
              p: 1,
              mb: 1,
              cursor: 'grab',
              border: 1,
              borderColor: 'divider',
              borderLeft: 3,
              borderLeftColor: node.color,
              transition: 'all 0.2s ease-in-out',
              '&:hover': {
                bgcolor: alpha(node.color, 0.05),
                borderColor: node.color,
                transform: 'translateX(2px)',
              },
              '&:active': {
                cursor: 'grabbing',
              },
              '&:last-child': {
                mb: 0,
              },
            }}
          >
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <Box
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  width: 24,
                  height: 24,
                  borderRadius: 0.5,
                  bgcolor: alpha(node.color, 0.1),
                  fontSize: '0.9rem',
                  flexShrink: 0,
                }}
              >
                {node.icon}
              </Box>
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography
                  variant="body2"
                  fontWeight="medium"
                  sx={{
                    fontSize: '0.8rem',
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {node.label}
                </Typography>
              </Box>
            </Box>
          </Paper>
        ))}
      </Box>
    </Popover>
  );
};

/**
 * Inner palette content (context-aware)
 */
const NodePaletteContent: React.FC<NodePaletteProps> = ({ onNodeDragStart }) => {
  const { collapsed } = useSidebarContext();
  const { data: nodeCatalog = [] } = useNodeTypeCatalog();
  const [searchQuery, setSearchQuery] = useState('');
  const [expandedCategories, setExpandedCategories] = useState<Set<NodeCategory>>(
    new Set(['triggers', 'agents']) // Default expanded
  );
  // Popover state for collapsed mode
  const [popoverAnchor, setPopoverAnchor] = useState<HTMLElement | null>(null);
  const [popoverCategory, setPopoverCategory] = useState<NodeCategory | null>(null);

  const mergedNodes = useMemo(() => {
    const catalogByType = new Map(nodeCatalog.map((entry) => [entry.type, entry]));
    return Object.values(NODE_TYPES).map((node) => ({
      ...node,
      ...catalogByType.get(node.type),
      icon: node.icon,
      color: node.color,
    }));
  }, [nodeCatalog]);

  // Get categories with counts
  const categories = useMemo(() => {
    const counts = new Map<NodeCategory, number>();
    mergedNodes.forEach((node) => {
      counts.set(node.category, (counts.get(node.category) || 0) + 1);
    });

    return getCategoriesWithCounts().map(({ category }) => ({
      category,
      count: counts.get(category) || 0,
    }));
  }, [mergedNodes]);

  // Filter nodes based on search query
  const filteredNodesByCategory = useMemo(() => {
    const query = searchQuery.toLowerCase().trim();
    
    if (!query) {
      // No search - return all nodes by category
      return categories.map(({ category }) => ({
        category,
        nodes: mergedNodes.filter((node) => node.category === category),
      }));
    }

    // Search across all nodes
    const matchingNodes = mergedNodes.filter((node) => {
      return (
        node.label.toLowerCase().includes(query) ||
        node.description.toLowerCase().includes(query) ||
        node.type.toLowerCase().includes(query) ||
        node.category.toLowerCase().includes(query)
      );
    });

    // Group matching nodes by category
    const nodesByCategory = new Map<NodeCategory, NodeTypeMetadata[]>();
    matchingNodes.forEach((node) => {
      const existing = nodesByCategory.get(node.category) || [];
      nodesByCategory.set(node.category, [...existing, node]);
    });

    return Array.from(nodesByCategory.entries()).map(([category, nodes]) => ({
      category,
      nodes,
    }));
  }, [searchQuery, categories, mergedNodes]);

  const nodesByCategory = useMemo(() => {
    return new Map(
      filteredNodesByCategory.map(({ category, nodes }) => [category, nodes])
    );
  }, [filteredNodesByCategory]);

  // Toggle category expansion
  const toggleCategory = (category: NodeCategory) => {
    setExpandedCategories((prev) => {
      const next = new Set(prev);
      if (next.has(category)) {
        next.delete(category);
      } else {
        next.add(category);
      }
      return next;
    });
  };

  // Auto-expand all categories when searching
  const effectiveExpandedCategories = searchQuery
    ? new Set(filteredNodesByCategory.map((item) => item.category))
    : expandedCategories;

  // Handle popover open
  const handleCategoryClick = (event: React.MouseEvent<HTMLElement>, category: NodeCategory) => {
    setPopoverAnchor(event.currentTarget);
    setPopoverCategory(category);
  };

  // Handle popover close
  const handlePopoverClose = () => {
    setPopoverAnchor(null);
    setPopoverCategory(null);
  };

  // When collapsed, show category icons only
  if (collapsed) {
    return (
      <>
        <Box sx={{ py: 2 }}>
          {categories.map(({ category, count }) => (
            <CollapsedCategoryIcon
              key={category}
              category={category}
              nodeCount={count}
              onClick={(e) => handleCategoryClick(e, category)}
            />
          ))}
        </Box>
        <CategoryPopover
          category={popoverCategory}
          nodes={popoverCategory ? nodesByCategory.get(popoverCategory) || [] : []}
          anchorEl={popoverAnchor}
          open={Boolean(popoverAnchor)}
          onClose={handlePopoverClose}
          onNodeDragStart={onNodeDragStart}
        />
      </>
    );
  }

  // When expanded, show full palette
  return (
    <>
      {/* Search */}
      <Box sx={{ p: 2, borderBottom: 1, borderColor: 'divider' }}>
        <TextField
          fullWidth
          size="small"
          placeholder="Search nodes..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          InputProps={{
            startAdornment: (
              <InputAdornment position="start">
                <SearchIcon fontSize="small" />
              </InputAdornment>
            ),
          }}
        />
      </Box>

      {/* Node Categories */}
      <Box
        sx={{
          flex: 1,
          overflow: 'auto',
          p: 2,
        }}
      >
        {filteredNodesByCategory.length === 0 ? (
          <Box sx={{ textAlign: 'center', py: 4 }}>
            <Typography variant="body2" color="text.secondary">
              No nodes found matching "{searchQuery}"
            </Typography>
          </Box>
        ) : (
          filteredNodesByCategory.map(({ category, nodes }) => (
            <NodeCategory
              key={category}
              category={category}
              nodes={nodes}
              expanded={effectiveExpandedCategories.has(category)}
              onToggle={() => toggleCategory(category)}
              onNodeDragStart={onNodeDragStart}
            />
          ))
        )}
      </Box>
    </>
  );
};

/**
 * Main Node Palette Component
 */
export const NodePalette: React.FC<NodePaletteProps> = ({ onNodeDragStart }) => {
  const categories = getCategoriesWithCounts();

  return (
    <CollapsibleSidebar
      width={320}
      collapsedWidth={64}
      defaultCollapsed={false}
      position="left"
      positioning="relative"
      persistState={true}
      storageKey="workflow-node-palette-collapsed"
      header={
        <Box sx={{ textAlign: 'center' }}>
          <Typography variant="h6" fontWeight="bold">
            Node Library
          </Typography>
          <Typography variant="caption" color="text.secondary">
            Drag nodes onto canvas
          </Typography>
        </Box>
      }
      footer={
        <Typography variant="caption" color="text.secondary" sx={{ textAlign: 'center', display: 'block' }}>
          {Object.keys(NODE_TYPES).length} nodes
        </Typography>
      }
    >
      <NodePaletteContent onNodeDragStart={onNodeDragStart} />
    </CollapsibleSidebar>
  );
};

export default NodePalette;

