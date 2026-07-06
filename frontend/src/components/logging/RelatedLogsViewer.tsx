import React, { useEffect, useState } from 'react'
import ConversationIcon from '@mui/icons-material/Chat'
import CloseIcon from '@mui/icons-material/Close'
import ErrorIcon from '@mui/icons-material/Error'
import RefreshIcon from '@mui/icons-material/Refresh'
import TraceIcon from '@mui/icons-material/Timeline'
import {
  Alert,
  Badge,
  Box,
  CircularProgress,
  Divider,
  IconButton,
  List,
  ListItem,
  ListItemText,
  Paper,
  Tab,
  Tabs,
  Typography
} from '@mui/material'
import { getRelatedLogs } from '../../api'
import { NavigableLink } from './NavigableLink'
import { GameChip, GameTooltip } from '../game'
/**
 * RelatedLogsViewer
 * 
 * Component for viewing logs related to a specific context (user, agent, conversation, trace).
 * Groups logs by trace, conversation, and error type for easy navigation.
 */

interface RelatedLogsQuery {
  user_id?: number;
  agent_id?: number;
  conversation_id?: number;
  trace_id?: string;
  error_type?: string;
  operation_name?: string;
  logger?: string;
  category?: string;
  time_window_hours?: number;
  limit?: number;
}

interface SpanData {
  span_id: string;
  trace_id: string;
  operation_name: string;
  start_time: string;
  duration_ms: number | null;
  success: boolean;
  error_type: string | null;
  error_message: string | null;
  conversation_id: number | null;
  agent_id: number | null;
  user_id: number | null;
}

interface RelatedLogsResponse {
  query: RelatedLogsQuery;
  related_logs: SpanData[];
  total_count: number;
  grouped_by_trace: Record<string, SpanData[]>;
  grouped_by_conversation: Record<string, SpanData[]>;
  grouped_by_error_type: Record<string, SpanData[]>;
}

interface RelatedLogsViewerProps {
  query: RelatedLogsQuery;
  onClose?: () => void;
}

type GroupingMode = 'trace' | 'conversation' | 'error';

export const RelatedLogsViewer: React.FC<RelatedLogsViewerProps> = ({
  query,
  onClose,
}) => {
  const [data, setData] = useState<RelatedLogsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [groupingMode, setGroupingMode] = useState<GroupingMode>('trace');
  
  const fetchRelatedLogs = async () => {
    try {
      setLoading(true);
      const response = await getRelatedLogs({
        ...query,
        time_window_hours: query.time_window_hours || 24,
        limit: query.limit || 50,
      });
      setData(response.data);
    } catch (err: any) {
      setError(err.response?.data?.detail || err.message || 'Failed to load related logs');
    } finally {
      setLoading(false);
    }
  };
  
  useEffect(() => {
    fetchRelatedLogs();
  }, [JSON.stringify(query)]);
  
  const formatDuration = (ms: number | null): string => {
    if (ms === null) return 'N/A';
    if (ms < 1000) return `${ms.toFixed(0)}ms`;
    return `${(ms / 1000).toFixed(2)}s`;
  };
  
  const formatTimestamp = (timestamp: string) => {
    const date = new Date(timestamp);
    return date.toLocaleString();
  };
  
  const renderGroupedLogs = () => {
    if (!data) return null;
    
    let groups: Record<string, SpanData[]> = {};
    let groupLabel = '';
    
    switch (groupingMode) {
      case 'trace':
        groups = data.grouped_by_trace;
        groupLabel = 'Trace';
        break;
      case 'conversation':
        groups = data.grouped_by_conversation;
        groupLabel = 'Conversation';
        break;
      case 'error':
        groups = data.grouped_by_error_type;
        groupLabel = 'Error Type';
        break;
    }
    
    if (Object.keys(groups).length === 0) {
      return (
        <Alert severity="info" sx={{ m: 2 }}>
          No logs found for this grouping
        </Alert>
      );
    }
    
    return (
      <Box>
        {Object.entries(groups).map(([groupKey, logs]) => (
          <Paper key={groupKey} sx={{ mb: 2, p: 2 }}>
            {/* Group Header */}
            <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                {groupingMode === 'trace' && <TraceIcon color="primary" />}
                {groupingMode === 'conversation' && <ConversationIcon color="primary" />}
                {groupingMode === 'error' && <ErrorIcon color="error" />}
                
                <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
                  {groupLabel}: {groupKey}
                </Typography>
                
                <GameChip label={`${logs.length} logs`} size="small" />
              </Box>
              
              {groupingMode === 'trace' && (
                <NavigableLink type="trace" id={groupKey} label="View Trace" />
              )}
              {groupingMode === 'conversation' && (
                <NavigableLink type="conversation" id={groupKey} label="View Conversation" />
              )}
            </Box>
            
            <Divider sx={{ mb: 1 }} />
            
            {/* Logs List */}
            <List dense>
              {logs.map((log) => (
                <ListItem
                  key={log.span_id}
                  sx={{
                    bgcolor: log.success ? 'transparent' : 'error.light',
                    borderRadius: 1,
                    mb: 0.5,
                    '&:hover': {
                      bgcolor: log.success ? 'action.hover' : 'error.main',
                    },
                  }}
                >
                  <ListItemText
                    primary={
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                        <Typography variant="body2" sx={{ fontWeight: 500 }}>
                          {log.operation_name}
                        </Typography>
                        {!log.success && (
                          <GameChip
                            label={log.error_type || 'Error'}
                            size="small"
                            color="error"
                            sx={{ height: 20 }}
                          />
                        )}
                        {log.duration_ms && (
                          <GameChip
                            label={formatDuration(log.duration_ms)}
                            size="small"
                            variant="outlined"
                            sx={{ height: 20 }}
                          />
                        )}
                      </Box>
                    }
                    secondary={
                      <Box sx={{ mt: 0.5 }}>
                        <Typography variant="caption" color="textSecondary">
                          {formatTimestamp(log.start_time)}
                        </Typography>
                        {log.error_message && (
                          <Typography variant="caption" color="error" sx={{ display: 'block', mt: 0.5 }}>
                            {log.error_message}
                          </Typography>
                        )}
                      </Box>
                    }
                  />
                </ListItem>
              ))}
            </List>
          </Paper>
        ))}
      </Box>
    );
  };
  
  if (loading) {
    return (
      <Paper sx={{ p: 2 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
          <CircularProgress size={24} />
          <Typography>Loading related logs...</Typography>
        </Box>
      </Paper>
    );
  }
  
  if (error) {
    return (
      <Alert severity="error" onClose={onClose}>
        {error}
      </Alert>
    );
  }
  
  if (!data || data.total_count === 0) {
    return (
      <Alert severity="info" onClose={onClose}>
        No related logs found
      </Alert>
    );
  }
  
  return (
    <Box>
      {/* Header */}
      <Paper sx={{ p: 2, mb: 2 }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
          <Typography variant="h6">
            Related Logs ({data.total_count})
          </Typography>
          
          <Box sx={{ display: 'flex', gap: 1 }}>
            <GameTooltip title="Refresh">
              <IconButton size="small" onClick={fetchRelatedLogs}>
                <RefreshIcon />
              </IconButton>
            </GameTooltip>
            {onClose && (
              <IconButton size="small" onClick={onClose}>
                <CloseIcon />
              </IconButton>
            )}
          </Box>
        </Box>
        
        {/* Query Summary */}
        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mb: 2 }}>
          {query.user_id && <GameChip label={`User: ${query.user_id}`} size="small" />}
          {query.agent_id && <GameChip label={`Agent: ${query.agent_id}`} size="small" />}
          {query.conversation_id && <GameChip label={`Conversation: ${query.conversation_id}`} size="small" />}
          {query.error_type && <GameChip label={`Error: ${query.error_type}`} size="small" color="error" />}
          {query.operation_name && <GameChip label={`Operation: ${query.operation_name}`} size="small" />}
          {query.logger && <GameChip label={`Logger: ${query.logger.split('.').pop()}`} size="small" color="info" />}
          {query.category && <GameChip label={`Category: ${query.category}`} size="small" variant="outlined" />}
        </Box>
        
        {/* Grouping Tabs */}
        <Tabs value={groupingMode} onChange={(_, value) => setGroupingMode(value)}>
          <Tab
            value="trace"
            label={
              <Badge badgeContent={Object.keys(data.grouped_by_trace).length} color="primary">
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, px: 1 }}>
                  <TraceIcon fontSize="small" />
                  <span>By Trace</span>
                </Box>
              </Badge>
            }
          />
          <Tab
            value="conversation"
            label={
              <Badge badgeContent={Object.keys(data.grouped_by_conversation).length} color="primary">
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, px: 1 }}>
                  <ConversationIcon fontSize="small" />
                  <span>By Conversation</span>
                </Box>
              </Badge>
            }
          />
          <Tab
            value="error"
            label={
              <Badge badgeContent={Object.keys(data.grouped_by_error_type).length} color="error">
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, px: 1 }}>
                  <ErrorIcon fontSize="small" />
                  <span>By Error Type</span>
                </Box>
              </Badge>
            }
          />
        </Tabs>
      </Paper>
      
      {/* Grouped Logs */}
      {renderGroupedLogs()}
    </Box>
  );
};

export default RelatedLogsViewer;

