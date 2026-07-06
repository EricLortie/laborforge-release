import React from 'react'
import EcosystemIcon from '@mui/icons-material/Business'
import ConversationIcon from '@mui/icons-material/Chat'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import FactsIcon from '@mui/icons-material/FactCheck'
import GoalsIcon from '@mui/icons-material/Flag'
import ContextIcon from '@mui/icons-material/Lightbulb'
import MessageIcon from '@mui/icons-material/Message'
import UserIcon from '@mui/icons-material/Person'
import PreferencesIcon from '@mui/icons-material/Psychology'
import AgentIcon from '@mui/icons-material/SmartToy'
import ImportanceIcon from '@mui/icons-material/TrendingUp'
import ViewIcon from '@mui/icons-material/Visibility'
import {
  Box,
  Card,
  CardActions,
  CardContent as MuiCardContent,
  Divider,
  Typography
} from '@mui/material'
import { GameTooltip } from './game'
import type { AgentMemory } from '../api'
import {
  CardButton,
  CardButtonLayout,
  CardDescription,
  CardHeader,
  CardMetricRow,
  CardSection,
  CardTextField
} from './card'

export interface MemoryCardProps {
  memory: AgentMemory;
  onView: () => void;
  onEdit?: () => void;
  onDelete: () => void;
  onViewConversation?: () => void;
  canEdit?: boolean;
  canDelete?: boolean;
}

export default function MemoryCard({
  memory,
  onView,
  onEdit,
  onDelete,
  onViewConversation,
  canEdit = true,
  canDelete = true
}: MemoryCardProps) {
  const getCategoryIcon = () => {
    switch (memory.category) {
      case 'facts':
        return <FactsIcon sx={{ color: 'info.main' }} />;
      case 'preferences':
        return <PreferencesIcon sx={{ color: 'secondary.main' }} />;
      case 'goals':
        return <GoalsIcon sx={{ color: 'warning.main' }} />;
      case 'context':
        return <ContextIcon sx={{ color: 'success.main' }} />;
      default:
        return <ContextIcon sx={{ color: 'text.secondary' }} />;
    }
  };

  const getCategoryColor = (): "default" | "primary" | "secondary" | "error" | "info" | "success" | "warning" => {
    switch (memory.category) {
      case 'facts':
        return 'info';
      case 'preferences':
        return 'secondary';
      case 'goals':
        return 'warning';
      case 'context':
        return 'success';
      default:
        return 'default';
    }
  };

  const getImportanceColor = (): "default" | "primary" | "secondary" | "error" | "info" | "success" | "warning" => {
    if (memory.importance_score >= 0.8) return 'success';
    if (memory.importance_score >= 0.5) return 'warning';
    return 'error';
  };

  const getEntityIcon = () => {
    switch (memory.entity_type) {
      case 'user':
        return <UserIcon sx={{ fontSize: 16 }} />;
      case 'agent':
        return <AgentIcon sx={{ fontSize: 16 }} />;
      case 'ecosystem':
        return <EcosystemIcon sx={{ fontSize: 16 }} />;
      default:
        return null;
    }
  };

  const formatDate = (dateString: string) => {
    const date = new Date(dateString);
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24));

    if (diffDays === 0) return 'Today';
    if (diffDays === 1) return 'Yesterday';
    if (diffDays < 7) return `${diffDays} days ago`;
    if (diffDays < 30) return `${Math.floor(diffDays / 7)} weeks ago`;
    if (diffDays < 365) return `${Math.floor(diffDays / 30)} months ago`;
    return date.toLocaleDateString();
  };

  const isHighImportance = memory.importance_score >= 0.8;

  return (
    <Card 
      sx={{ 
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        border: isHighImportance ? 2 : 1,
        borderColor: isHighImportance ? 'success.main' : 'divider',
        '&:hover': {
          boxShadow: 3,
          transform: 'translateY(-2px)',
          transition: 'all 0.2s ease-in-out'
        }
      }}
    >
      <MuiCardContent sx={{ flexGrow: 1, pb: 1 }}>
        {/* Header with category and importance */}
        <CardHeader
          leadingIcon={getCategoryIcon()}
          leftBadges={[
            {
              label: memory.category,
              color: getCategoryColor(),
              variant: 'filled'
            }
          ]}
          rightBadges={[
            {
              label: memory.importance_score.toFixed(2),
              color: getImportanceColor(),
              variant: 'filled',
              icon: <ImportanceIcon sx={{ fontSize: 16 }} />
            }
          ]}
        />

        {/* Memory Content */}
        <CardSection mb={2}>
          <CardDescription lines={4}>
            {memory.content}
          </CardDescription>
        </CardSection>

        <Divider sx={{ my: 1 }} />

        {/* Entity Information */}
        <CardSection mb={2}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
            {getEntityIcon()}
            <CardTextField
              label={memory.entity_type === 'agent' ? 'Agent' : memory.entity_type === 'user' ? 'User' : 'Ecosystem'}
              value={memory.resource_refs?.agent?.displayName || memory.resource_refs?.user?.displayName || memory.resource_refs?.ecosystem?.displayName || memory.entity_name || `${memory.entity_type} (ID: ${memory.entity_id})`}
              sx={{ mb: 0 }}
            />
          </Box>
        </CardSection>

        {/* Source Information */}
        {(memory.source_conversation_id || memory.source_message_id) && (
          <CardSection mb={2}>
            <CardTextField
              label="Source"
              value={
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  {memory.source_conversation_id && (
                    <GameTooltip title="From conversation">
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                        <ConversationIcon sx={{ fontSize: 14 }} />
                        <Typography variant="caption" sx={{ fontFamily: 'monospace' }}>
                          Conv #{memory.source_conversation_id}
                        </Typography>
                      </Box>
                    </GameTooltip>
                  )}
                  {memory.source_message_id && (
                    <GameTooltip title="From message">
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                        <MessageIcon sx={{ fontSize: 14 }} />
                        <Typography variant="caption" sx={{ fontFamily: 'monospace' }}>
                          Msg #{memory.source_message_id}
                        </Typography>
                      </Box>
                    </GameTooltip>
                  )}
                </Box>
              }
            />
          </CardSection>
        )}

        {/* Access Stats and Date */}
        <CardMetricRow
          metrics={[
            {
              label: 'Accessed',
              value: memory.accessed_count.toString(),
              monospace: true
            },
            {
              label: 'Created',
              value: formatDate(memory.created_at),
              monospace: false
            },
            ...(memory.last_accessed_at ? [{
              label: 'Last Used',
              value: formatDate(memory.last_accessed_at),
              monospace: false
            }] : [])
          ]}
        />
      </MuiCardContent>

      <CardActions sx={{ pt: 0, px: 2, pb: 2 }}>
        <CardButtonLayout
          squareButtons={true}
          spacing={1}
          buttons={[
            // View - primary action
            {
              label: 'View',
              icon: <ViewIcon />,
              onClick: onView,
              variant: 'contained',
              color: 'primary'
            },
            // View Conversation (if source exists)
            ...(memory.source_conversation_id && onViewConversation ? [{
              label: 'Conversation',
              icon: <ConversationIcon />,
              onClick: onViewConversation,
              variant: 'outlined',
              color: 'info'
            } as CardButton] : []),
            // Edit (conditionally rendered)
            ...(canEdit && onEdit ? [{
              label: 'Edit',
              icon: <EditIcon />,
              onClick: onEdit,
              variant: 'outlined'
            } as CardButton] : []),
            // Delete (conditionally rendered)
            ...(canDelete ? [{
              label: 'Delete',
              icon: <DeleteIcon />,
              onClick: onDelete,
              variant: 'outlined',
              color: 'error'
            } as CardButton] : [])
          ]}
        />
      </CardActions>
    </Card>
  );
}

