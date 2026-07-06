import React, { useMemo, useState } from 'react'
import CheckIcon from '@mui/icons-material/Check'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import SearchIcon from '@mui/icons-material/Search'
import {
  Box,
  Collapse,
  IconButton,
  InputAdornment,
  Paper,
  TextField,
  Typography,
  alpha
} from '@mui/material'
import { GameChip, GameTooltip } from '../../game'
/**
 * State Inspector Component
 * 
 * Interactive JSON viewer for workflow state with:
 * - Collapsible tree view
 * - Syntax highlighting
 * - Search and filter
 * - Copy to clipboard
 * 
 * Gold standard state debugging.
 */

interface StateInspectorProps {
  state: Record<string, any>;
  title?: string;
}

/**
 * JSON Tree Node Component
 */
interface TreeNodeProps {
  name: string;
  value: any;
  level: number;
  searchQuery: string;
}

const TreeNode: React.FC<TreeNodeProps> = ({ name, value, level, searchQuery }) => {
  const [expanded, setExpanded] = useState(level < 2); // Auto-expand first 2 levels

  const isObject = value !== null && typeof value === 'object' && !Array.isArray(value);
  const isArray = Array.isArray(value);
  const isExpandable = isObject || isArray;

  // Highlight search matches
  const nameMatches = searchQuery && name.toLowerCase().includes(searchQuery.toLowerCase());
  const valueMatches = searchQuery && 
    !isExpandable && 
    String(value).toLowerCase().includes(searchQuery.toLowerCase());

  // Get value type
  const getValueType = (val: any): string => {
    if (val === null) return 'null';
    if (Array.isArray(val)) return 'array';
    return typeof val;
  };

  const valueType = getValueType(value);

  // Get value color
  const getValueColor = (type: string): string => {
    switch (type) {
      case 'string': return '#4caf50';
      case 'number': return '#2196f3';
      case 'boolean': return '#ff9800';
      case 'null': return '#9e9e9e';
      default: return 'text.primary';
    }
  };

  // Format value display
  const formatValue = (val: any): string => {
    if (val === null) return 'null';
    if (val === undefined) return 'undefined';
    if (typeof val === 'string') return `"${val}"`;
    if (typeof val === 'boolean') return val ? 'true' : 'false';
    if (typeof val === 'number') return String(val);
    if (Array.isArray(val)) return `Array(${val.length})`;
    if (typeof val === 'object') return `Object(${Object.keys(val).length})`;
    return String(val);
  };

  const paddingLeft = level * 20;

  return (
    <Box>
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          pl: `${paddingLeft}px`,
          py: 0.5,
          cursor: isExpandable ? 'pointer' : 'default',
          bgcolor: nameMatches || valueMatches ? alpha('#2196f3', 0.1) : 'transparent',
          '&:hover': {
            bgcolor: alpha('#000', 0.05),
          },
        }}
        onClick={() => isExpandable && setExpanded(!expanded)}
      >
        {/* Expand/Collapse Icon */}
        {isExpandable && (
          <Box sx={{ mr: 0.5, display: 'flex', alignItems: 'center' }}>
            {expanded ? (
              <ExpandMoreIcon fontSize="small" />
            ) : (
              <ExpandLessIcon fontSize="small" sx={{ transform: 'rotate(-90deg)' }} />
            )}
          </Box>
        )}

        {/* Property Name */}
        <Typography
          variant="body2"
          component="span"
          sx={{
            fontFamily: 'monospace',
            fontWeight: nameMatches ? 'bold' : 'medium',
            color: nameMatches ? 'primary.main' : 'text.primary',
          }}
        >
          {name}:
        </Typography>

        {/* Value or Type */}
        <Typography
          variant="body2"
          component="span"
          sx={{
            ml: 1,
            fontFamily: 'monospace',
            color: getValueColor(valueType),
            fontWeight: valueMatches ? 'bold' : 'normal',
          }}
        >
          {formatValue(value)}
        </Typography>

        {/* Type Badge */}
        {isExpandable && (
          <GameChip
            label={valueType}
            size="small"
            sx={{
              ml: 1,
              height: 16,
              fontSize: '0.65rem',
              bgcolor: alpha('#2196f3', 0.1),
              color: '#2196f3',
            }}
          />
        )}
      </Box>

      {/* Children */}
      {isExpandable && (
        <Collapse in={expanded} timeout="auto">
          <Box>
            {isArray ? (
              // Array items
              (value as any[]).map((item, index) => (
                <TreeNode
                  key={index}
                  name={`[${index}]`}
                  value={item}
                  level={level + 1}
                  searchQuery={searchQuery}
                />
              ))
            ) : (
              // Object properties
              Object.entries(value as object).map(([key, val]) => (
                <TreeNode
                  key={key}
                  name={key}
                  value={val}
                  level={level + 1}
                  searchQuery={searchQuery}
                />
              ))
            )}
          </Box>
        </Collapse>
      )}
    </Box>
  );
};

/**
 * State Inspector Component
 */
export const StateInspector: React.FC<StateInspectorProps> = ({ state, title = 'Workflow State' }) => {
  const [searchQuery, setSearchQuery] = useState('');
  const [copied, setCopied] = useState(false);

  // Handle copy to clipboard
  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(state, null, 2));
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch (err) {
      console.error('Failed to copy:', err);
    }
  };

  // Count total properties
  const propertyCount = useMemo(() => {
    const count = (obj: any): number => {
      if (obj === null || typeof obj !== 'object') return 0;
      
      let total = Object.keys(obj).length;
      Object.values(obj).forEach((val) => {
        if (val !== null && typeof val === 'object') {
          total += count(val);
        }
      });
      
      return total;
    };
    
    return count(state);
  }, [state]);

  return (
    <Box>
      {/* Header */}
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <Typography variant="h6" fontWeight="bold">
            {title}
          </Typography>
          <GameChip
            label={`${propertyCount} properties`}
            size="small"
            sx={{
              height: 20,
              fontSize: '0.7rem',
            }}
          />
        </Box>

        {/* Copy Button */}
        <GameTooltip title={copied ? 'Copied!' : 'Copy JSON'}>
          <IconButton size="small" onClick={handleCopy}>
            {copied ? (
              <CheckIcon fontSize="small" color="success" />
            ) : (
              <ContentCopyIcon fontSize="small" />
            )}
          </IconButton>
        </GameTooltip>
      </Box>

      {/* Search */}
      <TextField
        fullWidth
        size="small"
        placeholder="Search state..."
        value={searchQuery}
        onChange={(e) => setSearchQuery(e.target.value)}
        InputProps={{
          startAdornment: (
            <InputAdornment position="start">
              <SearchIcon fontSize="small" />
            </InputAdornment>
          ),
        }}
        sx={{ mb: 2 }}
      />

      {/* State Tree */}
      <Paper
        variant="outlined"
        sx={{
          maxHeight: 400,
          overflow: 'auto',
          bgcolor: alpha('#000', 0.02),
          fontFamily: 'monospace',
        }}
      >
        {Object.keys(state).length === 0 ? (
          <Box sx={{ p: 3, textAlign: 'center' }}>
            <Typography variant="body2" color="text.secondary">
              No state data available
            </Typography>
          </Box>
        ) : (
          <Box sx={{ p: 1 }}>
            {Object.entries(state).map(([key, value]) => (
              <TreeNode
                key={key}
                name={key}
                value={value}
                level={0}
                searchQuery={searchQuery}
              />
            ))}
          </Box>
        )}
      </Paper>
    </Box>
  );
};

export default StateInspector;

