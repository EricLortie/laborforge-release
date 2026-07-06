import React, { useState } from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import CapabilityIcon from '@mui/icons-material/Extension'
import InfoIcon from '@mui/icons-material/Info'
import EcosystemIcon from '@mui/icons-material/Language'
import SearchIcon from '@mui/icons-material/Search'
import AgentIcon from '@mui/icons-material/SmartToy'
import {
  Avatar,
  Box,
  Card,
  CardContent,
  Collapse,
  Divider,
  IconButton,
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  Typography
} from '@mui/material'
import { GameChip, GameTooltip } from '../game'
/**
 * AgentDiscoveryToolCard Component
 *
 * Enhanced display for agent/skill discovery tool calls.
 * Shows agent discovery context, search results, and collaboration details
 * in a user-friendly format.
 *
 * Works with both A2A skills and legacy ADP agents.
 */

interface AgentDiscoveryToolCallDetails {
  tool_name: string;
  tool_input: string | Record<string, any>;
  tool_output: string;
  status: string;
}

interface AgentDiscoveryToolCardProps {
  toolCall: AgentDiscoveryToolCallDetails;
}

export const AgentDiscoveryToolCard: React.FC<AgentDiscoveryToolCardProps> = ({ toolCall }) => {
  const [expanded, setExpanded] = useState(true);

  // Parse tool input
  const parseInput = (): Record<string, any> => {
    if (typeof toolCall.tool_input === 'string') {
      try {
        return JSON.parse(toolCall.tool_input);
      } catch {
        return { query: toolCall.tool_input };
      }
    }
    return toolCall.tool_input || {};
  };

  // Parse tool output (agent/skill list)
  const parseOutput = (): any[] => {
    try {
      const parsed = JSON.parse(toolCall.tool_output);
      // Handle various response formats
      if (Array.isArray(parsed)) return parsed;
      if (parsed.agents && Array.isArray(parsed.agents)) return parsed.agents;
      if (parsed.skills && Array.isArray(parsed.skills)) return parsed.skills;
      if (parsed.results && Array.isArray(parsed.results)) return parsed.results;
      return [];
    } catch {
      return [];
    }
  };

  const input = parseInput();
  const agents = parseOutput();
  const query = input.query || input.search_query || input.search || '';

  // Determine tool-specific icon
  const getToolIcon = () => {
    if (toolCall.tool_name.includes('search')) {
      return <SearchIcon />;
    } else if (toolCall.tool_name.includes('list')) {
      return <AgentIcon />;
    } else if (toolCall.tool_name.includes('details') || toolCall.tool_name.includes('skill')) {
      return <InfoIcon />;
    }
    return <AgentIcon />;
  };

  // Determine tool-specific title
  const getToolTitle = () => {
    if (toolCall.tool_name.includes('search')) {
      return `Searched for agents: "${query}"`;
    } else if (toolCall.tool_name.includes('list_ecosystem') || toolCall.tool_name.includes('skills')) {
      return 'Listed available agents';
    } else if (toolCall.tool_name.includes('details') || toolCall.tool_name.includes('skill')) {
      return `Got details for: ${input.agent_slug || input.slug || input.skill_id || ''}`;
    }
    return 'Agent Discovery';
  };

  return (
    <Card
      elevation={2}
      sx={{
        mt: 2,
        borderLeft: 4,
        borderColor: 'var(--game-info)',
        backgroundColor: 'var(--game-info-glow)',
        background: 'var(--game-surface-medium)',
      }}
    >
      <CardContent sx={{ pb: expanded ? 2 : 1, '&:last-child': { pb: expanded ? 2 : 1 } }}>
        {/* Header */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: expanded ? 2 : 0 }}>
          <Avatar
            sx={{
              bgcolor: 'var(--game-info)',
              width: 32,
              height: 32,
            }}
          >
            {getToolIcon()}
          </Avatar>
          <Box sx={{ flexGrow: 1 }}>
            <Typography variant="subtitle2" fontWeight={600}>
              {getToolTitle()}
            </Typography>
            <Typography variant="caption" color="text.secondary">
              Agent Discovery (A2A) {agents.length} {agents.length === 1 ? 'result' : 'results'}
            </Typography>
          </Box>
          <GameChip
            label={toolCall.status}
            size="small"
            color={toolCall.status === 'completed' ? 'success' : 'default'}
            icon={toolCall.status === 'completed' ? <CheckCircleIcon /> : undefined}
          />
          <IconButton size="small" onClick={() => setExpanded(!expanded)}>
            {expanded ? <ExpandLessIcon /> : <ExpandMoreIcon />}
          </IconButton>
        </Box>

        {/* Expanded Content */}
        <Collapse in={expanded}>
          {agents.length > 0 ? (
            <List dense sx={{ pt: 1 }}>
              {agents.map((agent: any, index: number) => (
                <React.Fragment key={agent.id || index}>
                  {index > 0 && <Divider variant="inset" component="li" />}
                  <ListItem
                    sx={{
                      borderRadius: 1,
                      mb: 0.5,
                      '&:hover': {
                        bgcolor: 'var(--game-surface-light)',
                      },
                    }}
                  >
                    <ListItemIcon sx={{ minWidth: 40 }}>
                      <Avatar
                        sx={{
                          width: 32,
                          height: 32,
                          bgcolor: 'var(--game-primary)',
                          fontSize: '0.875rem',
                        }}
                      >
                        {agent.name?.[0]?.toUpperCase() || agent.slug?.[0]?.toUpperCase() || agent.id?.[0]?.toUpperCase() || '?'}
                      </Avatar>
                    </ListItemIcon>
                    <ListItemText
                      primary={
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                          <Typography variant="body2" fontWeight={600}>
                            @{agent.slug || agent.id}
                          </Typography>
                          {agent.name && agent.name !== agent.slug && (
                            <Typography variant="caption" color="text.secondary">
                              ({agent.name})
                            </Typography>
                          )}
                          {(agent.ecosystem_slug || agent.ecosystem) && (
                            <GameChip
                              icon={<EcosystemIcon />}
                              label={agent.ecosystem_slug || agent.ecosystem}
                              size="small"
                              sx={{ height: 18, fontSize: '0.65rem' }}
                            />
                          )}
                        </Box>
                      }
                      secondary={
                        <Box>
                          {agent.description && (
                            <Typography
                              variant="caption"
                              color="text.secondary"
                              sx={{
                                display: '-webkit-box',
                                WebkitLineClamp: 2,
                                WebkitBoxOrient: 'vertical',
                                overflow: 'hidden',
                              }}
                            >
                              {agent.description}
                            </Typography>
                          )}
                          {(agent.capabilities || agent.tags) && (agent.capabilities?.length > 0 || agent.tags?.length > 0) && (
                            <Box sx={{ display: 'flex', gap: 0.5, mt: 0.5, flexWrap: 'wrap' }}>
                              <CapabilityIcon sx={{ fontSize: 14, color: 'text.secondary', mr: 0.5 }} />
                              {(agent.capabilities || agent.tags || []).slice(0, 3).map((cap: string) => (
                                <GameChip
                                  key={cap}
                                  label={cap}
                                  size="small"
                                  variant="outlined"
                                  sx={{
                                    height: 18,
                                    fontSize: '0.65rem',
                                    '& .MuiChip-label': { px: 0.75 },
                                  }}
                                />
                              ))}
                              {(agent.capabilities || agent.tags || []).length > 3 && (
                                <GameChip
                                  label={`+${(agent.capabilities || agent.tags).length - 3}`}
                                  size="small"
                                  variant="outlined"
                                  sx={{
                                    height: 18,
                                    fontSize: '0.65rem',
                                    '& .MuiChip-label': { px: 0.75 },
                                  }}
                                />
                              )}
                            </Box>
                          )}
                        </Box>
                      }
                    />
                  </ListItem>
                </React.Fragment>
              ))}
            </List>
          ) : (
            <Box sx={{ p: 2, textAlign: 'center' }}>
              <Typography variant="body2" color="text.secondary">
                {query ? `No agents found matching "${query}"` : 'No agents found'}
              </Typography>
            </Box>
          )}

          {/* Query Context (if relevant) */}
          {query && (
            <Box
              sx={{
                mt: 2,
                p: 1.5,
                bgcolor: 'var(--game-surface-dark)',
                borderRadius: 1,
              }}
            >
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.5 }}>
                Search Query:
              </Typography>
              <Typography variant="body2" fontFamily="monospace">
                {query}
              </Typography>
              {input.limit && (
                <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.5 }}>
                  Limit: {input.limit} results
                </Typography>
              )}
            </Box>
          )}
        </Collapse>
      </CardContent>
    </Card>
  );
};

// Backward compatibility alias
export const ADPToolCard = AgentDiscoveryToolCard;

export default AgentDiscoveryToolCard;
