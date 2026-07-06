import React from 'react'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Divider,
  FormControl,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Stack,
  Tab,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getSeoMetadata, type SeoPageType, upsertSeoOverride } from '../../api'


export interface SeoOverridesPanelProps {
  subjectType: string
  subjectId: number
  title?: string
  dense?: boolean
}

type OverrideDraft = {
  override_title: string
  override_description: string
  override_image_url: string
  override_type: SeoPageType | ''
  override_canonical_path: string
}

const PAGE_TYPE_OPTIONS: Array<{ value: SeoPageType; label: string }> = [
  { value: 'website', label: 'Website' },
  { value: 'article', label: 'Article' },
  { value: 'profile', label: 'Profile' },
]

function clampSx(lines: number) {
  return {
    overflow: 'hidden',
    textOverflow: 'ellipsis',
    display: '-webkit-box',
    WebkitLineClamp: lines,
    WebkitBoxOrient: 'vertical',
  } as const
}

function normalizeHost(urlOrPath: string | null | undefined): string {
  const v = (urlOrPath || '').trim()
  if (!v) return 'laborforge.localhost'
  try {
    if (v.startsWith('/')) return 'laborforge.localhost'
    const u = new URL(v)
    return u.host || 'laborforge.localhost'
  } catch {
    return 'laborforge.localhost'
  }
}

function SharePreview({
  variant,
  title,
  description,
  imageUrl,
  canonicalUrlOrPath,
  twitterCard,
}: {
  variant: 'twitter' | 'opengraph'
  title: string
  description: string
  imageUrl?: string | null
  canonicalUrlOrPath?: string | null
  twitterCard?: string
}) {
  const host = normalizeHost(canonicalUrlOrPath || '')
  const hasImage = !!(imageUrl || '').trim()
  const isTwitterSummary = (twitterCard || '').toLowerCase() === 'summary'

  const header = variant === 'twitter' ? 'Twitter Card Preview' : 'OpenGraph Preview'

  // Basic, deterministic styling approximation (not pixel-perfect).
  return (
    <Box>
      <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1 }}>
        {header}
      </Typography>

      <Box
        sx={{
          border: '1px solid',
          borderColor: 'divider',
          borderRadius: 2,
          overflow: 'hidden',
          bgcolor: 'background.paper',
          maxWidth: 560,
        }}
      >
        {/* Image */}
        {hasImage ? (
          <Box
            sx={{
              width: '100%',
              ...(variant === 'twitter' && isTwitterSummary
                ? { height: 140 }
                : { height: { xs: 180, sm: 220 } }),
              bgcolor: 'grey.900',
              backgroundImage: `url(${imageUrl})`,
              backgroundSize: 'cover',
              backgroundPosition: 'center',
            }}
          />
        ) : (
          <Box
            sx={{
              width: '100%',
              height: variant === 'twitter' && isTwitterSummary ? 140 : { xs: 180, sm: 220 },
              bgcolor: 'action.hover',
            }}
          />
        )}

        {/* Body */}
        <Box sx={{ p: 1.5 }}>
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.5 }}>
            {host}
          </Typography>
          <Typography variant="subtitle2" sx={{ fontWeight: 800, ...clampSx(2) }}>
            {title || 'LaborForge'}
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.25, ...clampSx(2) }}>
            {description || 'LaborForge'}
          </Typography>
        </Box>
      </Box>
    </Box>
  )
}

export function SeoOverridesPanel({ subjectType, subjectId, title, dense = false }: SeoOverridesPanelProps) {
  const queryClient = useQueryClient()

  const queryKey = React.useMemo(() => ['seo-metadata', subjectType, subjectId], [subjectType, subjectId])

  const { data, isLoading, isError, error } = useQuery({
    queryKey,
    queryFn: () => getSeoMetadata(subjectType, subjectId).then((r) => r.data),
    staleTime: 10_000,
  })

  const [draft, setDraft] = React.useState<OverrideDraft>({
    override_title: '',
    override_description: '',
    override_image_url: '',
    override_type: '',
    override_canonical_path: '',
  })

  const [previewTab, setPreviewTab] = React.useState<'twitter' | 'opengraph'>('twitter')

  React.useEffect(() => {
    const record = data?.record
    setDraft({
      override_title: record?.override_title || '',
      override_description: record?.override_description || '',
      override_image_url: record?.override_image_url || '',
      override_type: (record?.override_type as SeoPageType) || '',
      override_canonical_path: record?.override_canonical_path || '',
    })
  }, [data?.record])

  const mutation = useMutation({
    mutationFn: (payload: {
      override_title?: string | null
      override_description?: string | null
      override_image_url?: string | null
      override_type?: SeoPageType | null
      override_canonical_path?: string | null
    }) => upsertSeoOverride(subjectType, subjectId, payload).then((r) => r.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey })
    },
  })

  const handleSave = () => {
    mutation.mutate({
      override_title: draft.override_title.trim() ? draft.override_title.trim() : null,
      override_description: draft.override_description.trim() ? draft.override_description.trim() : null,
      override_image_url: draft.override_image_url.trim() ? draft.override_image_url.trim() : null,
      override_type: draft.override_type ? (draft.override_type as SeoPageType) : null,
      override_canonical_path: draft.override_canonical_path.trim() ? draft.override_canonical_path.trim() : null,
    })
  }

  const handleClear = () => {
    setDraft({
      override_title: '',
      override_description: '',
      override_image_url: '',
      override_type: '',
      override_canonical_path: '',
    })
    mutation.mutate({
      override_title: null,
      override_description: null,
      override_image_url: null,
      override_type: null,
      override_canonical_path: null,
    })
  }

  const effective = data?.effective

  return (
    <Paper variant="outlined" sx={{ p: dense ? 1.5 : 2 }}>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 2, mb: 1 }}>
        <Typography variant={dense ? 'subtitle2' : 'h6'} sx={{ fontWeight: 700 }}>
          {title || 'SEO Overrides'}
        </Typography>
        <Typography variant="caption" color="text.secondary">
          Applies to `/discover/*` OG/Twitter cards
        </Typography>
      </Box>

      {isLoading && (
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 2 }}>
          <CircularProgress size={22} />
        </Box>
      )}

      {isError && (
        <Alert severity="error">
          {(error as any)?.response?.data?.detail || (error as any)?.message || 'Failed to load SEO metadata'}
        </Alert>
      )}

      {!isLoading && !isError && effective && (
        <>
          <Typography variant="body2" sx={{ fontWeight: 800, mb: 1 }}>
            SEO Preview (share card)
          </Typography>

          <Tabs
            value={previewTab}
            onChange={(_, v) => setPreviewTab(v)}
            variant="scrollable"
            scrollButtons="auto"
            sx={{ mb: 1 }}
          >
            <Tab value="twitter" label="Twitter" />
            <Tab value="opengraph" label="OpenGraph" />
          </Tabs>

          {previewTab === 'twitter' ? (
            <SharePreview
              variant="twitter"
              title={effective.title}
              description={effective.description}
              imageUrl={effective.image_url}
              canonicalUrlOrPath={effective.canonical_url || effective.canonical_path}
              twitterCard={effective.twitter_card}
            />
          ) : (
            <SharePreview
              variant="opengraph"
              title={effective.title}
              description={effective.description}
              imageUrl={effective.image_url}
              canonicalUrlOrPath={effective.canonical_url || effective.canonical_path}
              twitterCard={effective.twitter_card}
            />
          )}

          <Stack spacing={0.5} sx={{ mt: 1.5 }}>
            <Typography variant="caption" color="text.secondary">
              Canonical: <span style={{ color: 'inherit' }}>{effective.canonical_url || effective.canonical_path}</span>
            </Typography>
            <Typography variant="caption" color="text.secondary">
              Type: <span style={{ color: 'inherit' }}>{effective.page_type}</span>
            </Typography>
            <Typography variant="caption" color="text.secondary">
              Twitter card: <span style={{ color: 'inherit' }}>{effective.twitter_card}</span>
            </Typography>
          </Stack>

          <Divider sx={{ my: 1.5 }} />

          <Typography variant="body2" sx={{ fontWeight: 700, mb: 1 }}>
            Override fields (admin)
          </Typography>

          <Stack spacing={1}>
            <TextField
              label="Override title"
              value={draft.override_title}
              onChange={(e) => setDraft((d) => ({ ...d, override_title: e.target.value }))}
              placeholder={effective.title}
              size={dense ? 'small' : 'medium'}
              inputProps={{ maxLength: 255 }}
              fullWidth
            />
            <TextField
              label="Override description"
              value={draft.override_description}
              onChange={(e) => setDraft((d) => ({ ...d, override_description: e.target.value }))}
              placeholder={effective.description}
              size={dense ? 'small' : 'medium'}
              inputProps={{ maxLength: 500 }}
              fullWidth
              multiline
              minRows={dense ? 2 : 3}
            />
            <TextField
              label="Override image URL"
              value={draft.override_image_url}
              onChange={(e) => setDraft((d) => ({ ...d, override_image_url: e.target.value }))}
              placeholder={effective.image_url || ''}
              size={dense ? 'small' : 'medium'}
              inputProps={{ maxLength: 1000 }}
              fullWidth
              helperText="Absolute URL (https://...) or public path (/...)"
            />
            <FormControl fullWidth size={dense ? 'small' : 'medium'}>
              <InputLabel id={`seo-override-type-${subjectType}-${subjectId}`}>Override type</InputLabel>
              <Select
                labelId={`seo-override-type-${subjectType}-${subjectId}`}
                value={draft.override_type}
                label="Override type"
                onChange={(e) => setDraft((d) => ({ ...d, override_type: e.target.value as any }))}
              >
                <MenuItem value="">
                  <em>Use generated/fallback ({effective.page_type})</em>
                </MenuItem>
                {PAGE_TYPE_OPTIONS.map((opt) => (
                  <MenuItem key={opt.value} value={opt.value}>
                    {opt.label}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
            <TextField
              label="Override canonical path"
              value={draft.override_canonical_path}
              onChange={(e) => setDraft((d) => ({ ...d, override_canonical_path: e.target.value }))}
              placeholder={effective.canonical_path}
              size={dense ? 'small' : 'medium'}
              inputProps={{ maxLength: 500 }}
              fullWidth
              helperText="Typically a /discover/... path"
            />
          </Stack>

          <Box sx={{ display: 'flex', gap: 1, mt: 2, flexWrap: 'wrap' }}>
            <Button
              variant="contained"
              onClick={handleSave}
              disabled={mutation.isPending}
              sx={{ minWidth: 140 }}
            >
              Save Overrides
            </Button>
            <Button variant="outlined" onClick={handleClear} disabled={mutation.isPending}>
              Clear Overrides
            </Button>
            {mutation.isError && (
              <Alert severity="error" sx={{ flex: 1 }}>
                {(mutation.error as any)?.response?.data?.detail ||
                  (mutation.error as any)?.message ||
                  'Failed to save overrides'}
              </Alert>
            )}
            {mutation.isSuccess && (
              <Alert severity="success" sx={{ flex: 1 }}>
                Saved
              </Alert>
            )}
          </Box>
        </>
      )}
    </Paper>
  )
}


