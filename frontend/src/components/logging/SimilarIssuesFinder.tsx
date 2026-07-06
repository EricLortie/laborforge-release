import React, { useEffect, useState } from 'react'
import AccessTimeIcon from '@mui/icons-material/AccessTime'
import CloseIcon from '@mui/icons-material/Close'
import ErrorIcon from '@mui/icons-material/Error'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import {
  Alert,
  Box,
  CircularProgress,
  Collapse,
  Divider,
  IconButton,
  LinearProgress,
  List,
  ListItem,
  ListItemText,
  Paper,
  Typography
} from '@mui/material'
import { getSimilarIssues } from '../../api'
import { NavigableLink, NavigableLinkGroup } from './NavigableLink'
import { GameChip, GameTooltip } from '../game'
/**
 * SimilarIssuesFinder
 * 
 * Component for finding and displaying similar issues to a given log entry.
 * Uses similarity scoring based on error type, operation, agent, and timing.
 */

interface SimilarIssue {
  log_id: string;
  timestamp: string;
  message: string;
  error_type: string | null;
  operation_name: string | null;
  similarity_score: number;
  similarity_reasons: string[];
  user_id: number | null;
  agent_id: number | null;
  conversation_id: number | null;
  trace_id: string | null;
}

interface SimilarIssuesFinderProps {
  logId: string;
  onClose?: () => void;
  timeWindowHours?: number;
  limit?: number;
}

export const SimilarIssuesFinder: React.FC<SimilarIssuesFinderProps> = ({
  logId,
  onClose,
  timeWindowHours = 168, // 7 days default
  limit = 10,
}) => {
  const [similarIssues, setSimilarIssues] = useState<SimilarIssue[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedIssues, setExpandedIssues] = useState<Set<string>>(new Set());
  
  useEffect(() => {
    const fetchSimilarIssues = async () => {
      try {
        setLoading(true);
        const response = await getSimilarIssues(logId, {
          limit,
          time_window_hours: timeWindowHours
        });
        setSimilarIssues(response.data);
      } catch (err: any) {
        setError(err.response?.data?.detail || err.message || 'Failed to load similar issues');
      } finally {
        setLoading(false);
      }
    };
    
    fetchSimilarIssues();
  }, [logId, timeWindowHours, limit]);
  
  const toggleIssue = (issueId: string) => {
    setExpandedIssues(prev => {
      const next = new Set(prev);
      if (next.has(issueId)) {
        next.delete(issueId);
      } else {
        next.add(issueId);
      }
      return next;
    });
  };
  
  const formatTimestamp = (timestamp: string) => {
    const date = new Date(timestamp);
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffMins = Math.floor(diffMs / 60000);
    const diffHours = Math.floor(diffMs / 3600000);
    const diffDays = Math.floor(diffMs / 86400000);
    
    if (diffMins < 60) return `${diffMins}m ago`;
    if (diffHours < 24) return `${diffHours}h ago`;
    if (diffDays < 7) return `${diffDays}d ago`;
    return date.toLocaleDateString();
  };
  
  const getSimilarityColor = (score: number): 'error' | 'warning' | 'success' => {
    if (score >= 0.7) return 'error'; // Very similar - likely same issue
    if (score >= 0.4) return 'warning'; // Moderately similar
    return 'success'; // Somewhat similar
  };
  
  if (loading) {
    return (
      <Paper sx={{ p: 2 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
          <CircularProgress size={24} />
          <Typography>Finding similar issues...</Typography>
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
  
  if (similarIssues.length === 0) {
    return (
      <Alert severity="info" onClose={onClose}>
        No similar issues found in the last {timeWindowHours} hours.
      </Alert>
    );
  }
  
  return (
    <Paper sx={{ p: 2 }}>
      {/* Header */}
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <TrendingUpIcon color="primary" />
          <Typography variant="h6">
            Similar Issues ({similarIssues.length})
          </Typography>
        </Box>
        {onClose && (
          <IconButton size="small" onClick={onClose}>
            <CloseIcon />
          </IconButton>
        )}
      </Box>
      
      <Typography variant="body2" color="textSecondary" sx={{ mb: 2 }}>
        Found {similarIssues.length} similar issue{similarIssues.length !== 1 ? 's' : ''} in the last{' '}
        {timeWindowHours < 24 ? `${timeWindowHours} hours` : `${Math.floor(timeWindowHours / 24)} days`}
      </Typography>
      
      <Divider sx={{ mb: 2 }} />
      
      {/* Similar Issues List */}
      <List sx={{ p: 0 }}>
        {similarIssues.map((issue, index) => (
          <React.Fragment key={issue.log_id}>
            <ListItem
              sx={{
                flexDirection: 'column',
                alignItems: 'stretch',
                p: 2,
                bgcolor: expandedIssues.has(issue.log_id) ? 'action.hover' : 'transparent',
                '&:hover': {
                  bgcolor: 'action.hover',
                },
                cursor: 'pointer',
                borderRadius: 1,
              }}
              onClick={() => toggleIssue(issue.log_id)}
            >
              {/* Issue Header */}
              <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 1 }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flex: 1 }}>
                  <ErrorIcon fontSize="small" color="error" />
                  <Typography variant="body2" sx={{ fontWeight: 500 }}>
                    {issue.error_type || issue.operation_name || (issue.message.length > 50 ? issue.message.substring(0, 50) + '...' : issue.message)}
                  </Typography>
                </Box>
                
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <GameTooltip title={`Similarity: ${(issue.similarity_score * 100).toFixed(0)}%`}>
                    <GameChip
                      label={`${(issue.similarity_score * 100).toFixed(0)}%`}
                      size="small"
                      color={getSimilarityColor(issue.similarity_score)}
                      sx={{ minWidth: 60 }}
                    />
                  </GameTooltip>
                  
                  <GameChip
                    icon={<AccessTimeIcon />}
                    label={formatTimestamp(issue.timestamp)}
                    size="small"
                    variant="outlined"
                  />
                  
                  <IconButton size="small">
                    {expandedIssues.has(issue.log_id) ? <ExpandLessIcon /> : <ExpandMoreIcon />}
                  </IconButton>
                </Box>
              </Box>
              
              {/* Similarity Score Bar */}
              <Box sx={{ mb: 1 }}>
                <LinearProgress
                  variant="determinate"
                  value={issue.similarity_score * 100}
                  color={getSimilarityColor(issue.similarity_score)}
                  sx={{ height: 6, borderRadius: 3 }}
                />
              </Box>
              
              {/* Message Preview */}
              <Typography
                variant="body2"
                color="textSecondary"
                sx={{
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  display: '-webkit-box',
                  WebkitLineClamp: expandedIssues.has(issue.log_id) ? 'unset' : 2,
                  WebkitBoxOrient: 'vertical',
                  fontSize: '0.85rem',
                }}
              >
                {issue.message}
              </Typography>
              
              {/* Expanded Details */}
              <Collapse in={expandedIssues.has(issue.log_id)}>
                <Box sx={{ mt: 2 }}>
                  {/* Similarity Reasons */}
                  <Typography variant="subtitle2" gutterBottom sx={{ fontSize: '0.85rem', fontWeight: 600 }}>
                    Why it's similar:
                  </Typography>
                  <Box sx={{ mb: 2 }}>
                    {issue.similarity_reasons.map((reason, idx) => (
                      <GameChip
                        key={idx}
                        label={reason}
                        size="small"
                        variant="outlined"
                        sx={{ mr: 0.5, mb: 0.5, fontSize: '0.75rem' }}
                      />
                    ))}
                  </Box>
                  
                  {/* Related Resources */}
                  <NavigableLinkGroup label="Related Resources">
                    {issue.trace_id && (
                      <NavigableLink type="trace" id={issue.trace_id} />
                    )}
                    {issue.agent_id && (
                      <NavigableLink type="agent" id={issue.agent_id} />
                    )}
                    {issue.conversation_id && (
                      <NavigableLink type="conversation" id={issue.conversation_id} />
                    )}
                    {issue.user_id && (
                      <NavigableLink type="user" id={issue.user_id} />
                    )}
                  </NavigableLinkGroup>
                </Box>
              </Collapse>
            </ListItem>
            
            {index < similarIssues.length - 1 && <Divider />}
          </React.Fragment>
        ))}
      </List>
    </Paper>
  );
};

export default SimilarIssuesFinder;

