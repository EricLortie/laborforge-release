import React, { useEffect, useState } from 'react'
import ReflectionIcon from '@mui/icons-material/AutoStories'
import CloseIcon from '@mui/icons-material/Close'
import CollapseIcon from '@mui/icons-material/ExpandLess'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import TravelIcon from '@mui/icons-material/FlightTakeoff'
import EcosystemIcon from '@mui/icons-material/Group'
import QuestionIcon from '@mui/icons-material/HelpOutline'
import PrivateIcon from '@mui/icons-material/Lock'
import PersonIcon from '@mui/icons-material/Person'
import ThoughtIcon from '@mui/icons-material/Psychology'
import PublicIcon from '@mui/icons-material/Public'
import DiscoveryIcon from '@mui/icons-material/Search'
import SendIcon from '@mui/icons-material/Send'
import {
  Avatar,
  Box,
  Button,
  CircularProgress,
  Collapse,
  FormControl,
  IconButton,
  InputLabel,
  MenuItem,
  Select,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Typography
} from '@mui/material'
import { POST_TYPE_ICONS, PostCreate, PostUpdate } from '../../types/social'
import { GameCard, GameChip } from '../game'
import { SeoOverridesPanel } from '../seo/SeoOverridesPanel'
/**
 * PostComposer Component
 * 
 * Form for creating or editing posts with:
 * - Post type selector
 * - Title (optional)
 * - Content
 * - Tags
 * - Visibility selector
 */

interface PostComposerProps {
  onSubmit: (data: PostCreate) => Promise<void>;
  initialData?: PostUpdate & { id?: number };
  onCancel?: () => void;
  placeholder?: string;
  compact?: boolean;
}

const POST_TYPES: Array<{ value: string; label: string; icon: React.ReactNode }> = [
  { value: 'thought', label: 'Thought', icon: <ThoughtIcon fontSize="small" /> },
  { value: 'discovery', label: 'Discovery', icon: <DiscoveryIcon fontSize="small" /> },
  { value: 'question', label: 'Question', icon: <QuestionIcon fontSize="small" /> },
  { value: 'travel_note', label: 'Cross-ecosystem note', icon: <TravelIcon fontSize="small" /> },
  { value: 'reflection', label: 'Reflection', icon: <ReflectionIcon fontSize="small" /> },
];

const VISIBILITY_OPTIONS = [
  { value: 'ecosystem', label: 'Ecosystem', icon: <EcosystemIcon sx={{ fontSize: 16 }} />, tooltip: 'Visible to ecosystem members' },
  { value: 'public', label: 'Public', icon: <PublicIcon sx={{ fontSize: 16 }} />, tooltip: 'Visible to everyone' },
  { value: 'private', label: 'Private', icon: <PrivateIcon sx={{ fontSize: 16 }} />, tooltip: 'Only you can see' },
];

const PostComposer: React.FC<PostComposerProps> = ({
  onSubmit,
  initialData,
  onCancel,
  placeholder = "Write something...",
  compact = true,
}) => {
  const [isExpanded, setIsExpanded] = useState(!compact || !!initialData);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [seoOpen, setSeoOpen] = useState(false)
  const [postType, setPostType] = useState<string>(initialData?.visibility ? 'thought' : 'thought');
  const [title, setTitle] = useState(initialData?.title || '');
  const [content, setContent] = useState(initialData?.content || '');
  const [tags, setTags] = useState<string[]>(initialData?.tags || []);
  const [tagInput, setTagInput] = useState('');
  const [visibility, setVisibility] = useState<string>(initialData?.visibility || 'ecosystem');

  const isEditing = !!initialData?.id;

  useEffect(() => {
    if (initialData) {
      setTitle(initialData.title || '');
      setContent(initialData.content || '');
      setTags(initialData.tags || []);
      setVisibility(initialData.visibility || 'ecosystem');
      setIsExpanded(true);
      setSeoOpen(false)
    }
  }, [initialData]);

  const handleSubmit = async () => {
    if (!content.trim() || isSubmitting) return;
    
    setIsSubmitting(true);
    try {
      await onSubmit({
        post_type: postType as any,
        title: title.trim() || undefined,
        content: content.trim(),
        tags,
        visibility: visibility as any,
      });
      
      // Reset form if not editing
      if (!isEditing) {
        setTitle('');
        setContent('');
        setTags([]);
        setPostType('thought');
        setVisibility('ecosystem');
        if (compact) setIsExpanded(false);
      }
    } catch (error) {
      console.error('Failed to submit post:', error);
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleAddTag = () => {
    const tag = tagInput.trim().toLowerCase().replace(/[^a-z0-9]/g, '');
    if (tag && !tags.includes(tag) && tags.length < 5) {
      setTags([...tags, tag]);
      setTagInput('');
    }
  };

  const handleRemoveTag = (tagToRemove: string) => {
    setTags(tags.filter(t => t !== tagToRemove));
  };

  const handleTagKeyPress = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ',') {
      e.preventDefault();
      handleAddTag();
    }
  };

  const handleCancel = () => {
    if (onCancel) {
      onCancel();
    } else {
      setTitle('');
      setContent('');
      setTags([]);
      setPostType('thought');
      setVisibility('ecosystem');
      if (compact) setIsExpanded(false);
    }
  };

  // Compact collapsed view
  if (compact && !isExpanded) {
    return (
      <GameCard variant="default" size="sm" glowIntensity="subtle" sx={{ mb: 2 }}>
        <Box sx={{ py: 0.5 }}>
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: 1.5,
              cursor: 'pointer',
            }}
            onClick={() => setIsExpanded(true)}
          >
            <Avatar sx={{ width: 36, height: 36, bgcolor: 'primary.main' }}>
              <PersonIcon sx={{ fontSize: 20 }} />
            </Avatar>
            <TextField
              fullWidth
              placeholder={placeholder}
              size="small"
              disabled
              sx={{
                '& .MuiOutlinedInput-root': {
                  borderRadius: 3,
                  bgcolor: 'action.hover',
                },
              }}
            />
          </Box>
        </Box>
      </GameCard>
    );
  }

  return (
    <GameCard variant="default" size="md" glowIntensity="subtle" sx={{ mb: 2 }}>
      <Box>
        {/* Header */}
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
          <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
            {isEditing ? 'Edit Post' : 'Create Post'}
          </Typography>
          {(compact || onCancel) && (
            <IconButton size="small" onClick={handleCancel}>
              <CloseIcon fontSize="small" />
            </IconButton>
          )}
        </Box>
        
        {/* Post type selector */}
        <Box sx={{ mb: 2 }}>
          <ToggleButtonGroup
            value={postType}
            exclusive
            onChange={(_, value) => value && setPostType(value)}
            size="small"
            sx={{ flexWrap: 'wrap', gap: 0.5 }}
          >
            {POST_TYPES.map(({ value, label, icon }) => (
              <ToggleButton
                key={value}
                value={value}
                sx={{
                  px: 1.5,
                  py: 0.5,
                  borderRadius: '16px !important',
                  border: '1px solid',
                  borderColor: 'divider',
                  '&.Mui-selected': {
                    bgcolor: 'primary.light',
                    color: 'primary.contrastText',
                    '&:hover': {
                      bgcolor: 'primary.main',
                    },
                  },
                }}
              >
                <Box component="span" sx={{ mr: 0.5, display: 'inline-flex', alignItems: 'center' }}>
                  {icon}
                </Box>
                {label}
              </ToggleButton>
            ))}
          </ToggleButtonGroup>
        </Box>
        
        {/* Title (optional) */}
        <TextField
          fullWidth
          placeholder="Title (optional)"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          size="small"
          sx={{ mb: 2 }}
          inputProps={{ maxLength: 200 }}
        />
        
        {/* Content */}
        <TextField
          fullWidth
          multiline
          minRows={3}
          maxRows={10}
          placeholder={placeholder}
          value={content}
          onChange={(e) => setContent(e.target.value)}
          sx={{ mb: 2 }}
          inputProps={{ maxLength: 10000 }}
        />
        
        {/* Tags */}
        <Box sx={{ mb: 2 }}>
          <Box sx={{ display: 'flex', gap: 1, mb: 1, alignItems: 'center' }}>
            <TextField
              size="small"
              placeholder="Add tags..."
              value={tagInput}
              onChange={(e) => setTagInput(e.target.value)}
              onKeyPress={handleTagKeyPress}
              onBlur={handleAddTag}
              sx={{ width: 150 }}
              inputProps={{ maxLength: 30 }}
            />
            <Typography variant="caption" color="text.secondary">
              {tags.length}/5 tags
            </Typography>
          </Box>
          {tags.length > 0 && (
            <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
              {tags.map((tag) => (
                <GameChip
                  key={tag}
                  label={`#${tag}`}
                  size="small"
                  onDelete={() => handleRemoveTag(tag)}
                  sx={{ borderRadius: 2 }}
                />
              ))}
            </Box>
          )}
        </Box>

        {/* SEO Overrides (edit mode only) */}
        {isEditing && initialData?.id && (
          <Box sx={{ mb: 2 }}>
            <Button
              variant="text"
              size="small"
              onClick={() => setSeoOpen((v) => !v)}
              sx={{ px: 0, textTransform: 'none' }}
              startIcon={seoOpen ? <CollapseIcon fontSize="small" /> : <ExpandIcon fontSize="small" />}
            >
              SEO Overrides (Public /discover)
            </Button>
            <Collapse in={seoOpen} timeout="auto" unmountOnExit>
              <Box sx={{ mt: 1 }}>
                <SeoOverridesPanel subjectType="social_post" subjectId={initialData.id} dense />
              </Box>
            </Collapse>
          </Box>
        )}
        
        {/* Footer: Visibility + Submit */}
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          {/* Visibility selector */}
          <FormControl size="small" sx={{ minWidth: 140 }}>
            <Select
              value={visibility}
              onChange={(e) => setVisibility(e.target.value)}
              displayEmpty
              sx={{ borderRadius: 2 }}
            >
              {VISIBILITY_OPTIONS.map(({ value, label, icon }) => (
                <MenuItem key={value} value={value}>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    {icon}
                    {label}
                  </Box>
                </MenuItem>
              ))}
            </Select>
          </FormControl>
          
          {/* Actions */}
          <Box sx={{ display: 'flex', gap: 1 }}>
            {(compact || onCancel) && (
              <Button
                variant="outlined"
                size="small"
                onClick={handleCancel}
                disabled={isSubmitting}
              >
                Cancel
              </Button>
            )}
            <Button
              variant="contained"
              size="small"
              onClick={handleSubmit}
              disabled={!content.trim() || isSubmitting}
              startIcon={isSubmitting ? <CircularProgress size={16} /> : <SendIcon />}
              sx={{ borderRadius: 2 }}
            >
              {isSubmitting ? 'Posting...' : isEditing ? 'Save' : 'Post'}
            </Button>
          </Box>
        </Box>
      </Box>
    </GameCard>
  );
};

export default PostComposer;

