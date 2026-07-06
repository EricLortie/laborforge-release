import React, { useEffect, useState } from 'react'
import Tool from '@mui/icons-material/Build'
import CheckCircle from '@mui/icons-material/CheckCircle'
import Error from '@mui/icons-material/Error'
import ExpandLess from '@mui/icons-material/ExpandLess'
import ExpandMore from '@mui/icons-material/ExpandMore'
import History from '@mui/icons-material/History'
import Refresh from '@mui/icons-material/Refresh'
import Schedule from '@mui/icons-material/Schedule'
import {
  Alert,
  Box,
  Card,
  CardContent,
  CircularProgress,
  Collapse,
  Divider,
  IconButton,
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  Typography
} from '@mui/material'

import { GameChip, GameTooltip } from './game'
interface ToolCallRecord {
  id: number;
  tool_name: string;
  tool_input: any;
  tool_output: string;
  status: string;
  timestamp: string;
  response_time_ms?: number;
  error_message?: string;
}

interface ToolCallHistoryProps {
  conversationId: string;
  messageId?: string;
  maxItems?: number;
}

const ToolCallHistory: React.FC<ToolCallHistoryProps> = ({ 
  conversationId, 
  messageId,
  maxItems = 10 
}) => {
  const [toolCalls, setToolCalls] = useState<ToolCallRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expandedItems, setExpandedItems] = useState<Set<number>>(new Set());

  useEffect(() => {
    fetchToolCallHistory();
  }, [conversationId, messageId]);

  const fetchToolCallHistory = async () => {
    try {
      setLoading(true);
      setError(null);
      
      const response = await fetch(`/api/analytics/conversations/${conversationId}/tool-calls?limit=${maxItems}`, {
        credentials: 'include',
      });
      if (!response.ok) {
        throw new Error(`Failed to fetch tool calls: ${response.statusText}`);
      }
      
      const data = await response.json();
      setToolCalls(data || []);
    } catch (err) {
      const errorMessage = err && typeof err === 'object' && 'message' in err 
        ? (err as Error).message 
        : 'Failed to fetch tool call history';
      setError(errorMessage);
    } finally {
      setLoading(false);
    }
  };

  const toggleExpanded = (itemId: number) => {
    const newExpanded = new Set(expandedItems);
    if (newExpanded.has(itemId)) {
      newExpanded.delete(itemId);
    } else {
      newExpanded.add(itemId);
    }
    setExpandedItems(newExpanded);
  };

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'completed':
        return 'success';
      case 'error':
        return 'error';
      case 'in_progress':
        return 'info';
      default:
        return 'default';
    }
  };

  const getStatusIcon = (status: string) => {
    switch (status) {
      case 'completed':
        return <CheckCircle />;
      case 'error':
        return <Error />;
      case 'in_progress':
        return <Schedule />;
      default:
        return <Tool />;
    }
  };

  const formatDuration = (ms: number) => {
    if (ms < 1000) return `${ms}ms`;
    return `${(ms / 1000).toFixed(1)}s`;
  };

  const formatTime = (timestamp: string) => {
    return new Date(timestamp).toLocaleTimeString();
  };

  if (loading) {
    return (
      <Box display="flex" justifyContent="center" alignItems="center" minHeight="100px">
        <CircularProgress size={24} />
      </Box>
    );
  }

  if (error) {
    return (
      <Alert severity="error" sx={{ mb: 2 }}>
        {error}
      </Alert>
    );
  }

  if (toolCalls.length === 0) {
    return (
      <Card>
        <CardContent>
          <Box display="flex" alignItems="center" justifyContent="center" minHeight="100px">
            <Box textAlign="center">
              <History color="disabled" sx={{ fontSize: 48, mb: 1 }} />
              <Typography color="textSecondary">
                No tool calls found
              </Typography>
            </Box>
          </Box>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardContent>
        <Box display="flex" alignItems="center" justifyContent="space-between" mb={2}>
          <Typography variant="h6">
            Tool Call History
          </Typography>
          <GameTooltip title="Refresh">
            <IconButton onClick={fetchToolCallHistory} size="small">
              <Refresh />
            </IconButton>
          </GameTooltip>
        </Box>
        
        <List>
          {toolCalls.map((call, index) => (
            <React.Fragment key={`${call.id}-${index}`}>
              <ListItem
                button
                onClick={() => toggleExpanded(call.id)}
                sx={{ 
                  borderRadius: 1,
                  mb: 1,
                  bgcolor: expandedItems.has(call.id) ? 'action.hover' : 'transparent'
                }}
              >
                <ListItemIcon>
                  {getStatusIcon(call.status)}
                </ListItemIcon>
                <ListItemText
                  primary={
                    <Box display="flex" alignItems="center" gap={1}>
                      <Typography variant="subtitle1">
                        {call.tool_name}
                      </Typography>
                      <GameChip 
                        label={call.status} 
                        size="small" 
                        color={getStatusColor(call.status)}
                      />
                    </Box>
                  }
                  secondary={
                    <Box display="flex" alignItems="center" gap={2}>
                      <Typography variant="body2" color="textSecondary">
                        {formatTime(call.timestamp)}
                      </Typography>
                      {call.response_time_ms && (
                        <Typography variant="body2" color="textSecondary">
                          {formatDuration(call.response_time_ms)}
                        </Typography>
                      )}
                    </Box>
                  }
                />
                {expandedItems.has(call.id) ? <ExpandLess /> : <ExpandMore />}
              </ListItem>
              
              <Collapse in={expandedItems.has(call.id)} timeout="auto" unmountOnExit>
                <Box sx={{ pl: 4, pr: 2, pb: 2 }}>
                  {call.tool_input && (
                    <Box mb={2}>
                      <Typography variant="subtitle2" gutterBottom>
                        Input:
                      </Typography>
                      <Box 
                        component="pre" 
                        sx={{ 
                          bgcolor: 'action.hover', 
                          p: 1, 
                          borderRadius: 1, 
                          fontSize: '0.875rem',
                          overflow: 'auto'
                        }}
                      >
                        {JSON.stringify(call.tool_input, null, 2)}
                      </Box>
                    </Box>
                  )}
                  
                  {call.tool_output && (
                    <Box mb={2}>
                      <Typography variant="subtitle2" gutterBottom>
                        Output:
                      </Typography>
                      <Box 
                        component="pre" 
                        sx={{ 
                          bgcolor: 'action.hover', 
                          p: 1, 
                          borderRadius: 1, 
                          fontSize: '0.875rem',
                          overflow: 'auto'
                        }}
                      >
                        {call.tool_output}
                      </Box>
                    </Box>
                  )}
                  
                  {call.error_message && (
                    <Box mb={2}>
                      <Typography variant="subtitle2" gutterBottom color="error">
                        Error:
                      </Typography>
                      <Alert severity="error" sx={{ fontSize: '0.875rem' }}>
                        {call.error_message}
                      </Alert>
                    </Box>
                  )}
                </Box>
              </Collapse>
              
              {index < toolCalls.length - 1 && <Divider />}
            </React.Fragment>
          ))}
        </List>
      </CardContent>
    </Card>
  );
};

export default ToolCallHistory;
